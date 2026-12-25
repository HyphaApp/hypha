import operator
from functools import partialmethod, reduce
from typing import Any, Dict, Optional, Self

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser, AnonymousUser, Group
from django.contrib.contenttypes.fields import GenericRelation
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import (
    SearchQuery,
    SearchRank,
    SearchVector,
    SearchVectorField,
)
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, models, transaction
from django.db.models import (
    Avg,
    Count,
    Exists,
    F,
    FloatField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
)
from django.db.models.expressions import OrderBy, RawSQL
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.html import strip_tags
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from viewflow.fsm import State
from wagtail.contrib.forms.models import AbstractFormSubmission
from wagtail.fields import StreamField

from hypha.apply.activity.messaging import MESSAGES, messenger
from hypha.apply.categories.blocks import CategoryQuestionBlock
from hypha.apply.categories.models import MetaTerm, Option
from hypha.apply.determinations.models import Determination
from hypha.apply.flags.models import Flag
from hypha.apply.funds.services import (
    annotate_comments_count,
    annotate_review_recommendation_and_count,
)
from hypha.apply.review.options import AGREE
from hypha.apply.stream_forms.files import StreamFieldDataEncoder
from hypha.apply.stream_forms.models import BaseStreamForm
from hypha.apply.todo.options import SUBMISSION_DRAFT
from hypha.apply.todo.views import remove_tasks_for_user
from hypha.apply.users.roles import APPLICANT_GROUP_NAME
from hypha.apply.users.utils import (
    get_user_by_email,
    is_user_already_registered,
    strip_html_and_nerf_urls,
)

from ..blocks import NAMED_BLOCKS, ApplicationCustomFormFieldsBlock
from ..workflows import (
    PHASES,
    WORKFLOWS,
    accepted_statuses,
    active_statuses,
    dismissed_statuses,
    ext_or_higher_statuses,
    ext_review_statuses,
    get_review_active_statuses,
    review_statuses,
)
from ..workflows.constants import (
    COMMUNITY_REVIEW_PHASES,
    DETERMINATION_RESPONSE_PHASES,
    DRAFT_STATE,
    INITIAL_STATE,
    PHASES_MAPPING,
    STAGE_CHANGE_ACTIONS,
    UserPermissions,
)
from .mixins import AccessFormData
from .reviewer_role import ReviewerRole
from .utils import (
    LIMIT_TO_STAFF,
    WorkflowHelpers,
)


class JSONOrderable(models.QuerySet):
    json_field = ""

    def order_by(self, *field_names):
        if not self.json_field:
            raise ValueError(
                "json_field cannot be blank, please provide a field on which to perform the ordering"
            )

        def build_json_order_by(field):
            try:
                if field.replace("-", "") not in NAMED_BLOCKS:
                    return field
            except AttributeError:
                return field

            if field[0] == "-":
                descending = True
                field = field[1:]
            else:
                descending = False
            db_table = self.model._meta.db_table
            return OrderBy(
                RawSQL(f"LOWER({db_table}.{self.json_field}->>%s)", (field,)),
                descending=descending,
                nulls_last=True,
            )

        field_ordering = [build_json_order_by(field) for field in field_names]
        return super().order_by(*field_ordering)


class ApplicationSubmissionQueryset(JSONOrderable):
    json_field = "form_data"

    def active(self):
        return self.filter(status__in=active_statuses, is_archive=False)

    def search(self, term):
        query = SearchQuery(term, search_type="websearch")
        return self.filter(search_document=query).annotate(
            rank=SearchRank(F("search_document"), query)
        )

    def inactive(self):
        return self.exclude(Q(status__in=active_statuses) | Q(is_archive=True))

    def _exclude_agreed_by(self, user):
        """Leave out submissions where the user has agreed with a review.

        Agreeing replaces the user's own review. After disagreeing they are still
        expected to write one, see AssignedReviewersQuerySet.reviewed().
        """
        AssignedReviewers = self.model.assigned.field.model
        return self.exclude(
            Exists(
                AssignedReviewers.objects.filter(
                    submission=OuterRef("pk"),
                    reviewer=user,
                    opinions__opinion=AGREE,
                )
            )
        )

    def in_community_review(self, user):
        qs = self.filter(
            Q(status__in=COMMUNITY_REVIEW_PHASES),
            ~Q(user=user),
            ~Q(reviews__author__reviewer=user)
            | (Q(reviews__author__reviewer=user) & Q(reviews__is_draft=True)),
        )
        qs = qs.exclude(co_applicants__user=user)
        return qs._exclude_agreed_by(user).distinct()

    def in_review(self):
        return self.filter(status__in=review_statuses)

    def in_review_for(self, user, assigned=True):
        user_review_statuses = get_review_active_statuses(user)
        qs = self.prefetch_related("reviews__author__reviewer")
        qs = qs.filter(
            Q(status__in=user_review_statuses),
            ~Q(reviews__author__reviewer=user)
            | (Q(reviews__author__reviewer=user) & Q(reviews__is_draft=True)),
        )
        if assigned:
            qs = qs.filter(reviewers=user)
            qs = qs._exclude_agreed_by(user)
        # Applicants and co-applicants never review their own submission.
        qs = qs.exclude(user=user).exclude(co_applicants__user=user)
        return qs.distinct()

    def for_reviewer_settings(self, user, reviewer_settings):
        qs = self
        if reviewer_settings.submission == "reviewed":
            # Draft reviews also give access, so reviewers can finish them.
            qs = qs.filter(reviews__author__reviewer=user)
        if reviewer_settings.state == "ext_state_or_higher":
            qs = qs.filter(status__in=ext_or_higher_statuses)
        if reviewer_settings.state == "ext_state_only":
            qs = qs.filter(status__in=ext_review_statuses)
        if reviewer_settings.outcome == "accepted":
            qs = qs.filter(status__in=accepted_statuses)
        if reviewer_settings.outcome == "all_except_dismissed":
            qs = qs.exclude(status__in=dismissed_statuses)
        if reviewer_settings.assigned:
            qs = qs.filter(reviewers=user)
        return qs.distinct()

    def reviewed_by(self, user):
        return self.filter(reviews__author__reviewer=user, reviews__is_draft=False)

    def flagged_by(self, user):
        return self.filter(
            Exists(
                Flag.objects.filter(
                    submission=OuterRef("pk"), user=user, type=Flag.USER
                )
            )
        )

    def flagged_staff(self):
        return self.filter(
            Exists(Flag.objects.filter(submission=OuterRef("pk"), type=Flag.STAFF))
        )

    def awaiting_determination_for(self, user):
        return self.filter(status__in=DETERMINATION_RESPONSE_PHASES).filter(lead=user)

    def undetermined(self):
        determined_submissions = (
            Determination.objects.filter(submission__in=self)
            .final()
            .values("submission")
        )
        return self.exclude(pk__in=determined_submissions)

    def current(self):
        # Applications which have the current stage active (have not been progressed) or not archived yet.
        return self.exclude(Q(next__isnull=False) | Q(is_archive=True))

    def archived(self):
        return self.filter(is_archive=True)

    def include_archive(self):
        # Show all submissions( current submissions + archived submissions)
        return self.exclude(next__isnull=False)

    def current_accepted(self):
        # Applications which have the current stage active (have not been progressed)
        return self.filter(status__in=PHASES_MAPPING["accepted"]["statuses"]).current()

    def value(self):
        return self.annotate(
            value=Cast(
                KeyTextTransform("value", "form_data"), output_field=FloatField()
            )
        ).aggregate(
            Count("value"),
            Avg("value"),
            Sum("value"),
        )

    def exclude_draft(self):
        return self.exclude(status=DRAFT_STATE)

    def with_latest_update(self):
        activities = self.model.activities.rel.model
        latest_activity = activities.objects.filter(
            submission=OuterRef("id")
        ).select_related("user")
        return self.annotate(
            last_user_update=Subquery(latest_activity[:1].values("user__full_name")),
            last_update=Subquery(latest_activity.values("timestamp")[:1]),
        )

    def for_table(self, user):
        roles_for_review = self.model.assigned.field.model.objects.with_roles().filter(
            submission=OuterRef("id"), reviewer=user
        )
        projects = self.model.projects.field.model.objects.filter(
            submission=OuterRef("id")
        )

        qs = annotate_review_recommendation_and_count(self.with_latest_update(), user)
        qs = annotate_comments_count(qs, user)
        return (
            qs.annotate(
                role_icon=Subquery(roles_for_review[:1].values("role__icon")),
                has_project=Exists(projects),
            )
            .select_related(
                "page",
                "round",
                "lead",
                "user",
                "previous__page",
                "previous__round",
                "previous__lead",
            )
            .prefetch_related("screening_statuses")
            .defer(
                "search_document",
                # Only used to check if a previous stage exists, skip the large fields.
                "previous__form_data",
                "previous__form_fields",
                "previous__search_document",
            )
        )


def make_permission_check(users):
    def can_transition(instance, user):
        if UserPermissions.STAFF in users and user.is_apply_staff:
            return True
        if UserPermissions.ADMIN in users and user.is_superuser:
            return True
        if UserPermissions.LEAD in users and instance.lead == user:
            return True
        if UserPermissions.APPLICANT in users and instance.user == user:
            return True
        return False

    return can_transition


def wrap_method(func):
    def wrapped(*args, **kwargs):
        # Provides a new function that can be wrapped with the viewflow-fsm method
        # Without this using the same method for multiple transitions fails as
        # the fsm wrapping is overwritten
        return func(*args, **kwargs)

    return wrapped


def transition_id(target, phase):
    transition_prefix = "transition"
    return "__".join([transition_prefix, phase.stage.name.lower(), phase.name, target])


def get_all_possible_states():
    """The (status, label) choices for the status fields.

    The label is the untranslated source name: these choices end up in
    migrations, so they must not change with the active language. Nothing
    displays them — the status is shown to users through the phase, see
    `ApplicationSubmission.phase`.
    """
    all_states = set()
    for workflow in WORKFLOWS.values():
        for phase_name, data in workflow.items():
            all_states.add((phase_name, data.display_name_source))
    return sorted(all_states, key=lambda x: x[0])


class AddTransitions(models.base.ModelBase):
    def __new__(cls, name, bases, attrs, **kwargs):
        status_field = attrs.get("status_field")

        for workflow in WORKFLOWS.values():
            for phase_name, data in workflow.items():
                for transition_name, action in data.transitions.items():
                    method_name = transition_id(transition_name, data)
                    permission_name = method_name + "_permission"
                    permission_func = make_permission_check(action["permissions"])

                    # Get the method defined on the parent or default to a NOOP
                    method = action.get("method")

                    if method in attrs:
                        transition_m = attrs[method]
                    elif method and hasattr(cls, method):
                        transition_m = getattr(cls, method)
                    else:
                        # Create a bound noop method that updates status
                        def make_noop(target_state):
                            def noop_method(instance, *args, **kwargs):
                                return True

                            return noop_method

                        transition_m = make_noop(transition_name)

                    transition_state = wrap_method(transition_m)
                    # Provide a neat name for graph viz display
                    transition_state.__name__ = str(slugify(action["display"]))

                    conditions = [
                        attrs[condition] for condition in action.get("conditions", [])
                    ]

                    # Create the transition
                    transition_func = status_field.transition(
                        source=phase_name,
                        target=transition_name,
                        permission=permission_func,
                        conditions=conditions,
                        custom=action.get("custom", {}),
                    )

                    # Bind the transition method
                    attrs[method_name] = transition_func(transition_state)
                    attrs[permission_name] = permission_func

        def get_transition(self, transition):
            try:
                return getattr(self, transition_id(transition, self.phase))
            except (TypeError, AttributeError):
                return None

        attrs["get_transition"] = get_transition

        def get_actions_for_user(self, user):
            transitions = type(self).status_field.get_available_transitions(
                self, self.status, user
            )
            actions = [
                (
                    transition.target,
                    self.phase.transitions[transition.target]["display"],
                )
                for transition in transitions
                if self.get_transition(transition.target)
            ]
            yield from actions

        attrs["get_actions_for_user"] = get_actions_for_user

        def perform_transition(self, action, user, request=None, **kwargs):
            transition_method = self.get_transition(action)
            if not transition_method:
                raise PermissionDenied(f'Invalid "{action}" transition')

            if not transition_method.can_proceed():
                action = self.phase.transitions[action]
                raise PermissionDenied(f'You do not have permission to "{action}"')

            # Execute the transition
            transition_method(by=user, request=request, **kwargs)
            self.progress_stage_when_possible(user, request, **kwargs)

        attrs["perform_transition"] = perform_transition

        def progress_stage_when_possible(self, user, request, notify=None, **kwargs):
            # Check to see if we can progress to a new stage from the current status
            for stage_transition in STAGE_CHANGE_ACTIONS:
                try:
                    self.perform_transition(
                        stage_transition, user, request=request, notify=False, **kwargs
                    )
                except PermissionDenied:
                    pass

        attrs["progress_stage_when_possible"] = progress_stage_when_possible

        return super().__new__(cls, name, bases, attrs, **kwargs)


class ApplicationSubmissionMetaclass(AddTransitions):
    def __new__(cls, name, bases, attrs, **kwargs):
        cls = super().__new__(cls, name, bases, attrs, **kwargs)

        # We want to access the rendered display of the required fields.
        # Treat in similar way to django's get_FIELD_display
        for block_name in NAMED_BLOCKS:
            partial_method_name = f"_{block_name}_method"
            # We need to generate the partial method and the wrap it in property so
            # we can access the required fields like normal fields. e.g. self.title
            # Partial method requires __get__ to be called in order to bind it to the
            # class properly this is using the <name> -> _<name>_method -> _get_REQUIRED_value
            # call chain which instantiates each method correctly at the cost of an extra
            # lookup
            setattr(
                cls,
                partial_method_name,
                partialmethod(cls._get_REQUIRED_value, name=block_name),
            )
            setattr(
                cls,
                f"{block_name}",
                property(getattr(cls, partial_method_name)),
            )
            setattr(
                cls,
                f"get_{block_name}_display",
                partialmethod(cls._get_REQUIRED_display, name=block_name),
            )
        return cls


class ApplicationSubmission(
    WorkflowHelpers,
    BaseStreamForm,
    AccessFormData,
    AbstractFormSubmission,
    metaclass=ApplicationSubmissionMetaclass,
):
    form_data = models.JSONField(encoder=StreamFieldDataEncoder)
    form_fields = StreamField(ApplicationCustomFormFieldsBlock())
    public_id = models.CharField(
        max_length=255, null=True, blank=True, unique=True, db_index=True
    )
    summary = models.TextField(_("summary"), default="", null=True, blank=True)
    page = models.ForeignKey("wagtailcore.Page", on_delete=models.PROTECT)
    round = models.ForeignKey(
        "wagtailcore.Page",
        on_delete=models.PROTECT,
        related_name="submissions",
        null=True,
    )
    lead = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        limit_choices_to=LIMIT_TO_STAFF,
        related_name="submission_lead",
        on_delete=models.PROTECT,
    )
    next = models.OneToOneField(
        "self", on_delete=models.CASCADE, related_name="previous", null=True
    )
    reviewers = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="submissions_reviewer",
        blank=True,
        through="AssignedReviewers",
    )
    meta_terms = models.ManyToManyField(
        MetaTerm,
        related_name="submissions",
        blank=True,
    )
    flags = GenericRelation(
        Flag,
        content_type_field="target_content_type",
        object_id_field="target_object_id",
        related_query_name="submission",
    )
    activities = GenericRelation(
        "activity.Activity",
        content_type_field="source_content_type",
        object_id_field="source_object_id",
        related_query_name="submission",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True
    )
    search_document = SearchVectorField(null=True)

    # Workflow inherited from WorkflowHelpers
    status = models.CharField(
        _("status"),
        max_length=100,
        choices=get_all_possible_states(),
        default=INITIAL_STATE,
    )
    status_field = State(
        default=INITIAL_STATE,
        states=get_all_possible_states(),
    )

    screening_statuses = models.ManyToManyField(
        "funds.ScreeningStatus", related_name="submissions", blank=True
    )

    submit_time = models.DateTimeField(
        verbose_name=_("submit time"), auto_now_add=False
    )

    live_revision = models.OneToOneField(
        "ApplicationRevision",
        on_delete=models.CASCADE,
        related_name="live",
        null=True,
        editable=False,
    )
    draft_revision = models.OneToOneField(
        "ApplicationRevision",
        on_delete=models.CASCADE,
        related_name="draft",
        null=True,
        editable=False,
    )

    # archive old submissions
    is_archive = models.BooleanField(default=False)

    objects = ApplicationSubmissionQueryset.as_manager()

    wagtail_reference_index_ignore = True

    class Meta:
        indexes = [
            GinIndex(fields=["search_document"]),
            GinIndex(
                fields=["form_data"],
                name="funds_appsub_form_data_gin",
                opclasses=["jsonb_path_ops"],
            ),
        ]
        verbose_name = _("application submission")
        verbose_name_plural = _("application submissions")

    @property
    def is_draft(self):
        return self.status == DRAFT_STATE

    @status_field.getter()
    def _get_object_status(self):
        return self.status

    @property
    def title_text_display(self):
        """Return the title text for display across the site.

        Use SUBMISSION_TITLE_TEXT_TEMPLATE setting to change format.
        """

        ctx = {
            "title": self.title,
            "public_id": self.application_id_nc,
            "fund_name": self.fund_name,
            "round": self.round if self.round else self.page,
            "application_id": self.application_id_nc,
        }
        return strip_tags(settings.SUBMISSION_TITLE_TEXT_TEMPLATE.format(**ctx))

    def not_progressed(self):
        return not self.next

    @status_field.transition(
        source="*",
        target=[INITIAL_STATE, "draft_proposal", "invited_to_proposal"],
        permission=make_permission_check({UserPermissions.ADMIN}),
    )
    def restart_stage(self, **kwargs):
        """
        If running form the console please include your user using the kwarg "by"

        u = User.objects.get(email="<my@email.com>")
        for a in ApplicationSubmission.objects.all():
            a.restart_stage(by=u)
            a.save()
        """
        if hasattr(self, "previous"):
            return "draft_proposal"
        elif self.next:
            return "invited_to_proposal"
        return INITIAL_STATE

    @property
    def stage(self):
        return self.phase.stage

    @property
    def phase(self):
        return self.workflow.get(self.status)

    @property
    def active(self):
        return self.status in active_statuses

    def ensure_user_has_account(self):
        if self.user and self.user.is_authenticated:
            self.form_data["email"] = self.user.email
            if name := self.user.get_full_name():
                self.form_data["full_name"] = name
            else:
                # user doesn't have name set, so use the one from the form
                self.user.full_name = strip_html_and_nerf_urls(
                    self.form_data["full_name"]
                )
                self.user.save()
        else:
            # Rely on the form having the following must include fields (see blocks.py)
            email = self.form_data.get("email")
            full_name = self.form_data.get("full_name")

            User = get_user_model()
            if "skip_account_creation_notification" in self.form_data:
                self.form_data.pop("skip_account_creation_notification", None)
                if email:
                    # Stored stripped, else the next lookup would miss it.
                    email = email.strip()
                if full_name:
                    full_name = strip_html_and_nerf_urls(full_name)
                # Unlike get_or_create_and_notify() this accepts an inactive
                # account. Imported applicants are not told about theirs, so
                # accounts_cleanup may have deactivated it since the last import.
                is_registered, _ = is_user_already_registered(email=email)
                if is_registered:
                    self.user = get_user_by_email(email)
                    if self.user is None:
                        raise IntegrityError("Found multiple account")
                else:
                    # Not create(), a blank email is never "registered" and
                    # another import may add the account in the meantime.
                    self.user, _ = User.objects.get_or_create(
                        email=email, defaults={"full_name": full_name}
                    )
            else:
                self.user, _ = User.objects.get_or_create_and_notify(
                    email=email,
                    site=self.page.get_site(),
                    defaults={"full_name": full_name},
                )

        # Make sure the user is in the applicant group
        if not self.user.is_applicant:
            applicant_group = Group.objects.get(name=APPLICANT_GROUP_NAME)
            self.user.groups.add(applicant_group)
            self.user.save()

    def get_from_parent(self, attribute):
        try:
            return getattr(self.round.specific, attribute)
        except AttributeError:
            # We are a lab submission
            return getattr(self.page.specific, attribute)

    @property
    def fund_name(self):
        return self.page

    @cached_property
    def application_id(self):
        return self.public_id or self.id

    @property
    def application_id_nc(self):
        """
        Only used in search, e-mail and other notifications where a cached_property gives a None value.
        """
        return self.public_id or self.id

    @property
    def is_determination_form_attached(self):
        """
        We use old django determination forms but now as we are moving
        to streamfield determination forms which can be created and attached
        to funds in admin.

        This method checks if there are new determination forms attached to the
        submission or we would still use the old determination forms for backward
        compatibility.
        """
        return self.get_from_parent("determination_forms").count() > 0

    def progress_application(self, **kwargs):
        target = None
        for phase in STAGE_CHANGE_ACTIONS:
            transition_method = self.get_transition(phase)
            if transition_method and transition_method.can_proceed():
                # We convert to dict as not concerned about transitions from the first phase
                # See note in workflow.py
                target = dict(PHASES)[phase].stage
        if not target:
            raise ValueError("Incorrect State for transition")

        submission_in_db = ApplicationSubmission.objects.get(id=self.id)
        prev_meta_terms = submission_in_db.meta_terms.all()

        self.id = None
        self.public_id = None
        proposal_form = kwargs.get("proposal_form")
        proposal_form = int(proposal_form) if proposal_form else 0
        self.form_fields = self.get_from_parent("get_defined_fields")(
            target, form_index=proposal_form
        )

        self.live_revision = None
        self.draft_revision = None
        self.save()
        self.meta_terms.set(prev_meta_terms)

        submission_in_db.next = self
        submission_in_db.save()
        return True

    def from_draft(self) -> Self:
        """Sets current `form_data` to the `form_data` from the draft revision.

        Returns:
            Self with the `form_data` attribute updated.
        """
        if self.draft_revision:
            self.form_data = self.deserialised_data(
                self, self.draft_revision.form_data, self.form_fields
            )

        return self

    # TODO: It would be nice to extract this to a services.py and potentially break this into smaller, more logical functions.
    def create_revision(
        self,
        draft=False,
        force=False,
        by: Optional[AnonymousUser | AbstractBaseUser] = None,
        edited: bool = False,
        **kwargs,
    ) -> Optional[models.Model]:
        """Create a new revision on the submission

        This is used to save drafts, track changes when an RFI is made and
        save changes before rendering a preview

        Args:
            draft: if the revision is a draft
            force: force a revision even if form data is the same
            by: the author of the revision
            edited: if the form data was posted from an edit form. An open draft is
                then always updated, also when the form data is back to the live data.
                Transitions call this with the live data, that is not an edit.
            preview: if the revision is being used to save before a preview

        Returns:
            Returns the [`ApplicationRevision`][hypha.apply.funds.models.ApplicationRevision] if it was created, otherwise returns `None`
        """
        ApplicationRevision = apps.get_model("funds", "ApplicationRevision")
        self.clean_submission()
        current_submission = ApplicationSubmission.objects.get(id=self.id)
        current_data = current_submission.form_data
        has_open_draft = self.live_revision != self.draft_revision
        if current_data != self.form_data or force or (edited and has_open_draft):
            if not has_open_draft:
                revision = ApplicationRevision.objects.create(
                    submission=self,
                    form_data=self.form_data,
                    author=by,
                    is_draft=draft,
                )
            else:
                revision = self.draft_revision
                revision.form_data = self.form_data
                revision.author = by
                revision.save()

            if draft:
                self.form_data = current_submission.form_data
            else:
                # Move the revision state out of draft as it is being submitted
                if revision.is_draft:
                    revision.is_draft = False
                    revision.save()
                self.live_revision = revision
                self.search_document = self.prepare_search_vector()

            self.draft_revision = revision
            self.save(skip_custom=True)
            return revision
        else:
            revision = self.draft_revision

            # Utilized when the user has previously saved a draft,
            # then doesn't edit the draft but submits it straight
            # from the edit view
            if not draft and revision.is_draft:
                revision.is_draft = False
                revision.save()
                self.live_revision = revision
                self.search_document = self.prepare_search_vector()
                self.save(skip_custom=True)

                return revision
            return None

    def clean_submission(self):
        self.process_form_data()
        self.ensure_user_has_account()
        # New submissions have no id yet, save() stores their files once it has one.
        # Pass current submission data to avoid file save on every submit(if file is not updated)
        if self.id:
            current_submission = ApplicationSubmission.objects.get(id=self.id)
            self.process_file_data(
                self.form_data, current_submission.from_draft().raw_data
            )

    def get_assigned_meta_terms(self):
        """Returns assigned meta terms excluding the 'root' term"""
        return self.meta_terms.exclude(depth=1)

    def process_form_data(self):
        for field_name, field_id in self.named_blocks.items():
            response = self.form_data.pop(field_id, None)
            if response:
                self.form_data[field_name] = response

    def save(self, *args, update_fields=None, skip_custom=False, **kwargs):
        if update_fields is None:
            update_fields = []
        if update_fields and "form_data" not in update_fields:
            # We don't want to use this approach if the user is sending data
            return super().save(*args, update_fields=update_fields, **kwargs)
        elif skip_custom:
            return super().save(*args, **kwargs)

        creating = not self.id

        if creating:
            self.submit_time = timezone.now()
            # We are creating the object default to first stage
            self.workflow_name = self.get_from_parent("workflow_name")
            # Copy extra relevant information to the child
            self.lead = self.get_from_parent("lead")

            # We need the submission id to correctly save the files, they are
            # stored after the first insert. Until then keep them out of form_data,
            # unsaved uploads can't be serialised.
            files = self.extract_files()
            for field_id in files:
                self.form_data[field_id] = []
        elif not self.public_id:
            self.public_id = f"{self.get_from_parent('submission_id_prefix')}{self.id}"

        self.clean_submission()

        if not creating:
            # add a denormed version of the answer for searching
            self.search_document = self.prepare_search_vector()
            return super().save(*args, **kwargs)

        # New submissions get their public_id and search index from the save at
        # the end, once they have an id. Run it all in one transaction so a
        # failure can't leave a half created, unsearchable submission behind.
        # TODO: This functionality should be extracted and moved to a separate function, too hidden here
        with transaction.atomic():
            super().save(*args, **kwargs)

            AssignedReviewers = apps.get_model("funds", "AssignedReviewers")
            ApplicationRevision = apps.get_model("funds", "ApplicationRevision")

            self.process_file_data(files)
            AssignedReviewers.objects.bulk_create_reviewers(
                list(self.get_from_parent("reviewers").all()),
                self,
            )
            # TODO: This functionality should be implemented into `ApplicationSubmission.create_revision`
            first_revision = ApplicationRevision.objects.create(
                submission=self,
                form_data=self.form_data,
                author=self.user,
                is_draft=self.is_draft,
            )
            self.live_revision = first_revision
            self.draft_revision = first_revision
            self.save()

    @property
    def has_all_reviewer_roles_assigned(self):
        return self.assigned.with_roles().count() == ReviewerRole.objects.count()

    @property
    def community_review(self):
        return self.status in COMMUNITY_REVIEW_PHASES

    @property
    def missing_reviewers(self):
        reviewers_submitted = self.assigned.reviewed().values("reviewer")
        reviewers = self.reviewers.exclude(id__in=reviewers_submitted)
        return reviewers

    @property
    def staff_not_reviewed(self):
        return self.missing_reviewers.staff()

    @property
    def reviewers_not_reviewed(self):
        return self.missing_reviewers.reviewers().exclude(
            id__in=self.staff_not_reviewed
        )

    def reviewed_by(self, user):
        return self.assigned.reviewed().filter(reviewer=user).exists()

    def reviews_hidden_from(self, user):
        """Should other people's reviews, opinions and scores be hidden from user.

        See REVIEW_OTHERS_VISIBLE. With "after_own_review" non-staff users only
        see them once they have reviewed the submission: submitted (not drafted)
        their own review or agreed with another one, see reviewed_by(). With
        "never" they don't see them at all.
        """
        if settings.REVIEW_OTHERS_VISIBLE == "always" or user.is_apply_staff:
            return False
        if settings.REVIEW_OTHERS_VISIBLE == "never":
            return True
        return not self.reviewed_by(user)

    def reviews_card_hidden_from(self, user):
        """Should the "Reviews & assignees" card be hidden from user.

        When other people's reviews are hidden the card is only shown once the
        user has submitted their own review, and then only lists that.
        """
        return (
            self.reviews_hidden_from(user) and not self.reviews.by_user(user).exists()
        )

    def flagged_by(self, user):
        return self.flags.filter(user=user, type=Flag.USER).exists()

    @property
    def flagged_staff(self):
        return self.flags.filter(type=Flag.STAFF).exists()

    def has_permission_to_review(self, user):
        # Imported here as funds.permissions imports this module.
        from ..permissions import is_submission_applicant

        if user.is_apply_staff:
            return True

        # Applicants and co-applicants never review their own submission.
        if is_submission_applicant(user, self):
            return False

        if user in self.reviewers_not_reviewed:
            return True

        if (
            user.is_community_reviewer
            and self.community_review
            and not self.reviewed_by(user)
        ):
            return True

        return False

    def can_review(self, user):
        if self.reviewed_by(user):
            return False

        return self.has_permission_to_review(user)

    def can_view_draft(self, user):
        if self.user == user:
            return True

        if user.is_apply_staff and settings.SUBMISSIONS_DRAFT_ACCESS_STAFF:
            return True

        if user.is_apply_staff_admin and settings.SUBMISSIONS_DRAFT_ACCESS_STAFF_ADMIN:
            return True

        return False

    def get_searchable_contents(self):
        contents = []
        for field_id in self.question_field_ids:
            field = self.field(field_id)
            data = self.data(field_id)
            value = field.block.get_searchable_content(field.value, data)
            if value:
                if isinstance(value, list):
                    contents.append(", ".join(value))
                else:
                    contents.append(value)
        return contents

    def index_components(self):
        return {
            "A": " ".join(filter(None, [f"id:{self.application_id_nc}", self.title])),
            "C": " ".join(filter(None, [self.full_name, self.email])),
            "B": " ".join(self.get_searchable_contents()),
        }

    def prepare_search_vector(self):
        search_vectors = []
        for weight, text in self.index_components().items():
            search_vectors.append(SearchVector(Value(text), weight=weight))
        return reduce(operator.add, search_vectors)

    def get_absolute_url(self):
        return reverse("funds:submissions:detail", args=(self.id,))

    def __str__(self):
        return f"{self.title_text_display} from {self.full_name} for {self.page.title}"

    def __repr__(self):
        return f"<{self.__class__.__name__}: {self.user}, {self.round}, {self.page}>"

    @property
    def ready_for_determination(self):
        return self.status in PHASES_MAPPING["ready-for-determination"]["statuses"]

    @property
    def accepted_for_funding(self):
        accepted = self.status in PHASES_MAPPING["accepted"]["statuses"]
        return self.in_final_stage and accepted

    @property
    def in_final_stage(self):
        stages = self.workflow.stages

        stage_index = stages.index(self.stage)

        # adjust the index since list.index() is zero-based
        adjusted_index = stage_index + 1

        return adjusted_index == len(stages)

    @property
    def in_internal_review_phase(self):
        return self.status in PHASES_MAPPING["internal-review"]["statuses"]

    @property
    def in_external_review_phase(self):
        return self.status in PHASES_MAPPING["external-review"]["statuses"]

    @property
    def is_finished(self):
        accepted = self.status in PHASES_MAPPING["accepted"]["statuses"]
        dismissed = self.status in PHASES_MAPPING["dismissed"]["statuses"]
        return accepted or dismissed

    # Methods for accessing data on the submission

    def get_data(self):
        # Updated for JSONField - Not used but base get_data will error
        form_data = self.form_data.copy()
        form_data.update(
            {
                "submit_time": self.submit_time,
            }
        )

        return form_data

    # Template methods for metaclass
    def _get_REQUIRED_display(self, name):
        return self.render_answer(name)

    def _get_REQUIRED_value(self, name):
        return self.data(name)

    # The screening status helpers use .all() so a prefetch of
    # screening_statuses (see for_table) is used instead of a query per call.
    def get_current_screening_status(self):
        return min(
            self.screening_statuses.all(), key=operator.attrgetter("pk"), default=None
        )

    def get_yes_screening_status(self):
        return any(status.yes for status in self.screening_statuses.all())

    def get_no_screening_status(self):
        return min(
            (status for status in self.screening_statuses.all() if not status.yes),
            key=operator.attrgetter("pk"),
            default=None,
        )

    @status_field.on_success()
    def log_status_update(self, descriptor, source, target, **kwargs):
        instance = self
        old_phase = instance.workflow[source]

        # Update status on instance.
        instance.status = target
        instance.save(update_fields=["status"])

        by = kwargs["by"]
        request = kwargs["request"]
        notify = kwargs.get("notify", True)

        if request and notify:
            if source == DRAFT_STATE:
                # remove task from applicant dashboard for this instance
                remove_tasks_for_user(
                    code=SUBMISSION_DRAFT, user=by, related_obj=instance
                )
                # notify for a new submission
                messenger(
                    MESSAGES.NEW_SUBMISSION,
                    request=request,
                    user=by,
                    source=instance,
                )
            else:
                messenger(
                    MESSAGES.TRANSITION,
                    user=by,
                    request=request,
                    source=instance,
                    related=old_phase,
                )

            if instance.status in review_statuses:
                messenger(
                    MESSAGES.READY_FOR_REVIEW,
                    user=by,
                    request=request,
                    source=instance,
                )

        if instance.status in STAGE_CHANGE_ACTIONS:
            messenger(
                MESSAGES.INVITED_TO_PROPOSAL,
                request=request,
                user=by,
                source=instance,
            )


class AnonymizedSubmissionQueryset(models.QuerySet):
    def value(self):
        return self.aggregate(Count("value"), Avg("value"), Sum("value"))


class AnonymizedSubmission(models.Model):
    """The class to be used for stripping PII from an application and making it minimal"""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )

    value = models.FloatField(null=True)

    status = models.CharField(
        max_length=100,
        choices=get_all_possible_states(),
        default=INITIAL_STATE,
    )

    selected_category_options = models.ManyToManyField(Option)

    page = models.ForeignKey("wagtailcore.Page", on_delete=models.PROTECT)
    round = models.ForeignKey(
        "wagtailcore.Page",
        on_delete=models.PROTECT,
        related_name="anonymized_submissions",
        null=True,
    )

    submit_time = models.DateTimeField(
        verbose_name=_("submit time"), auto_now_add=False
    )

    screening_status = models.ForeignKey(
        "funds.ScreeningStatus",
        related_name="anonymized_submissions",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
    )

    objects = AnonymizedSubmissionQueryset.as_manager()

    @classmethod
    def from_dict(
        cls, dict_submission: Dict[str, Any], save_user: bool = False
    ) -> Self | None:
        """Creates an AnonymizedSubmission from a given dictionary

        Attempts to pull values from keys of `form_data`, `page_id`, `round_id`, `status`, `submit_time`, `form_fields` (for categories) and optionally (save_user=True) `user_id`.

        For convenience, it if values of previous keys are none will also try prepending `applicationsubmission__`.
        ie. if `dict_submission.get("page_id") = None`, `dict_submission.get("applicationsubmission__page_id")` will be tried

        Args:
            dict_submission: The dictionary containing the expected keys to create an AnonymizedSubmission from
            save_user: bool to save the provided user ID in `dict_submission` to the AnonymizedSubmission

        Returns: Populated AnonymizedSubmission if successful, None if not
        """
        # If all values of the application dictionary are none, don't create a new anonymized submission
        if all(x is None for x in dict_submission.values()):
            return None

        # For convenience function to try both keys
        def get_from_sub_dict(key):
            return dict_submission.get(key) or dict_submission.get(
                f"applicationsubmission__{key}"
            )

        user = None
        if save_user:
            user = get_from_sub_dict("user_id")

        value = None
        category_option_ids = []
        if form_data := get_from_sub_dict("form_data"):
            # Handling getting the value field
            value = form_data.get("value")

            # Handle getting the category options field
            if form_fields := get_from_sub_dict("form_fields"):
                for field in form_fields:
                    if isinstance(field.block, CategoryQuestionBlock):
                        category_options = form_data.get(field.id)
                        if category_options and isinstance(category_options, str):
                            category_option_ids.append(category_options)
                        elif category_options:
                            category_option_ids += category_options

        anonymized = AnonymizedSubmission.objects.create(
            user_id=user,
            page_id=get_from_sub_dict("page_id"),
            round_id=get_from_sub_dict("round_id"),
            value=value,
            status=get_from_sub_dict("status"),
            submit_time=get_from_sub_dict("submit_time"),
            screening_status_id=get_from_sub_dict("screening_statuses"),
        )

        anonymized.selected_category_options.set(category_option_ids)
        anonymized.save()

        return anonymized

    @classmethod
    def from_submission(
        cls, submission: ApplicationSubmission, save_user: bool = False
    ) -> Self:
        """Creates an AnonymizedSubmission from a given ApplicationSubmission object

        Note that this will NOT delete the provided ApplicationSubmission, just creates an AnonymizedSubmission.

        Args:
            submission: The ApplicationSubmission to create an AnonymizedSubmission from
            save_user: bool to save the user associated on the ApplicationSubmission to the AnonymizedSubmission

        Returns: Populated AnonymizedSubmission
        """

        user = None
        if save_user:
            user = submission.user

        anonymized = AnonymizedSubmission.objects.create(
            user=user,
            page=submission.page,
            round=submission.round,
            value=submission.form_data.get("value"),
            status=submission.status,
            submit_time=submission.submit_time,
            screening_status=submission.get_current_screening_status(),
        )

        # Get the category options and add them to the anonymized submission
        for field in submission.form_fields:
            if isinstance(field.block, CategoryQuestionBlock) and (
                category_option_ids := submission.form_data.get(field.id)
            ):
                anonymized.selected_category_options.add(
                    *Option.objects.filter(id__in=category_option_ids)
                )

        anonymized.save()

        return anonymized
