import re
from datetime import datetime, timedelta
from unittest.mock import patch

import wagtail.blocks
from bs4 import BeautifulSoup
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import AnonymousUser
from django.http import Http404
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from hypha.apply.activity.models import TEAM, Activity, Event
from hypha.apply.activity.options import MESSAGES
from hypha.apply.activity.tests.factories import ActivityFactory
from hypha.apply.determinations.tests.factories import DeterminationFactory
from hypha.apply.funds.tests.factories import (
    ApplicationRevisionFactory,
    ApplicationSubmissionFactory,
    AssignedReviewersFactory,
    AssignedWithRoleReviewersFactory,
    CoApplicantFactory,
    InvitedToProposalFactory,
    LabSubmissionFactory,
    ReminderFactory,
    ReviewerRoleFactory,
    ScreeningStatusFactory,
    SealedRoundFactory,
    SealedSubmissionFactory,
)
from hypha.apply.funds.views.submission_detail import SubmissionDetailView
from hypha.apply.funds.views.submission_edit import BaseSubmissionEditView
from hypha.apply.funds.workflows import DRAFT_STATE, INITIAL_STATE
from hypha.apply.funds.workflows.registry import RequestCommunity
from hypha.apply.projects.models import Project
from hypha.apply.projects.models.project import CONTRACTING
from hypha.apply.projects.tests.factories import ProjectFactory
from hypha.apply.review.options import YES
from hypha.apply.review.tests.factories import ReviewFactory, ReviewOpinionFactory
from hypha.apply.stream_forms.files import StreamFieldFile
from hypha.apply.users.models import User
from hypha.apply.users.roles import APPLICANT_GROUP_NAME, REVIEWER_GROUP_NAME
from hypha.apply.users.tests.factories import (
    ApplicantFactory,
    CommunityReviewerFactory,
    FinanceFactory,
    GroupFactory,
    ReviewerFactory,
    StaffFactory,
    SuperUserFactory,
)
from hypha.apply.users.tokens import CoApplicantInviteTokenGenerator
from hypha.apply.utils.testing import make_request
from hypha.apply.utils.testing.tests import BaseViewTestCase
from hypha.core.templatehook import hook
from hypha.home.factories import ApplySiteFactory

from ..models import (
    ApplicationRevision,
    ApplicationSubmission,
    ReviewerSettings,
    ScreeningStatus,
)
from ..models.co_applicants import CoApplicantInviteStatus
from .factories import CustomFormFieldsFactory
from .factories.models import CoApplicantInviteFactory


def prepare_form_data(submission, **kwargs):
    data = submission.raw_data

    for field, value in kwargs.items():
        # convert named fields into  id
        field_id = submission.field(field).id
        data[field_id] = value

    return CustomFormFieldsFactory.form_response(submission.form_fields, data)


def check_form_fields_equality(form_fields_1, form_fields_2):
    for form_field_1, form_field_2 in zip(form_fields_1, form_fields_2, strict=False):
        if form_field_1.block != form_field_2.block:  # The block types must be the same
            return False

        # Check if the form field values are StructValues (composite types)
        if isinstance(form_field_1.value, wagtail.blocks.StructValue):
            # Iterate through both StructValue fields and compare their key-value pairs
            for (key_1, field_value_1), (key_2, field_value_2) in zip(
                form_field_1.value.items(), form_field_2.value.items(), strict=False
            ):
                if key_1 != key_2:  # Keys (field_labels, etc.) must match
                    return False

                # Check if the values for these keys are equal
                if field_value_1 != field_value_2:
                    # If values aren't equal, ensure they are of the same type
                    if not isinstance(field_value_1, type(field_value_2)):
                        return False

                    # If the values are ListValues (e.g., multiple choice), compare their individual elements
                    if isinstance(field_value_1, wagtail.blocks.list_block.ListValue):
                        for item_value_1, item_value_2 in zip(
                            field_value_1, field_value_2, strict=False
                        ):
                            if item_value_1 != item_value_2:
                                return False
        else:
            if form_field_1.value != form_fields_2.value:
                return False
    return True


class BaseSubmissionViewTestCase(BaseViewTestCase):
    url_name = "funds:submissions:{}"
    base_view_name = "detail"

    def get_kwargs(self, instance):
        return {"pk": instance.id}


class TestStaffSubmissionView(BaseSubmissionViewTestCase):
    user_factory = StaffFactory
    submission = None

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()

    def __setUp__(self):
        self.refresh(self.submission)

    def setUp(self):
        self.submission = ApplicationSubmissionFactory()
        super().setUp()

    def test_can_view_a_submission(self):
        response = self.get_page(self.submission)
        self.assertContains(response, self.submission.title)

    def test_can_view_a_lab_submission(self):
        submission = LabSubmissionFactory()
        response = self.get_page(submission)
        self.assertContains(response, submission.title)

    def test_plugin_template_hooks(self):
        """Template hook points used by plugins, e.g. hypha_translate in hypha-plugins."""
        callbacks = {
            "submission_admin_actions": lambda context: (
                f"admin-actions-hook-{context['object'].pk}"
            ),
            "submission_answers_before": lambda context: (
                f"answers-before-hook-{context['object'].pk}"
            ),
        }
        for name, callback in callbacks.items():
            hook.register(name, callback)
            self.addCleanup(hook.unregister, name, callback)

        content = self.get_page(self.submission).content.decode()

        self.assertIn(f"admin-actions-hook-{self.submission.pk}", content)
        # Plugins replace the answers in #rendered-answers, e.g. with a translation.
        self.assertLess(
            content.index(f"answers-before-hook-{self.submission.pk}"),
            content.index('id="rendered-answers"'),
        )

    def test_can_progress_phase(self):
        next_status = "internal_review"
        self.post_page(
            self.submission,
            {"form-submitted-progress_form": "", "action": next_status},
            view_name="progress",
        )

        submission = self.refresh(self.submission)
        self.assertEqual(submission.status, next_status)

    def test_redirected_to_determination(self):
        submission = ApplicationSubmissionFactory(
            status="concept_review_discussion", workflow_stages=2, lead=self.user
        )
        response = self.post_page(
            submission,
            {"progress_form": "", "action": "invited_to_proposal"},
            view_name="progress",
        )

        # Invited for proposal is a a determination, so this will redirect to the determination form.
        url = self.url_from_pattern(
            "funds:submissions:determinations:form",
            kwargs={"submission_pk": submission.id},
        )
        assert response.url == f"{url}?action=invited_to_proposal"

    def test_new_form_after_progress(self):
        submission = ApplicationSubmissionFactory(
            status="invited_to_proposal", workflow_stages=2, lead=self.user
        )
        stage = submission.stage
        DeterminationFactory(submission=submission, accepted=True)

        request = make_request(self.user, method="get", site=submission.page.get_site())
        submission.progress_stage_when_possible(self.user, request)

        submission = self.refresh(submission)
        new_stage = submission.stage

        self.assertNotEqual(stage, new_stage)

        get_forms = submission.get_from_parent("get_defined_fields")

        self.assertTrue(
            check_form_fields_equality(submission.form_fields, get_forms(new_stage))
        )
        self.assertNotEqual(submission.form_fields, get_forms(stage))

    def test_cant_progress_stage_if_not_lead(self):
        submission = ApplicationSubmissionFactory(
            status="concept_review_discussion", workflow_stages=2
        )
        self.post_page(
            submission,
            {"form-submitted-progress_form": "", "action": "invited_to_proposal"},
        )

        submission = self.refresh(submission)

        self.assertEqual(submission.status, "concept_review_discussion")
        self.assertIsNone(submission.next)

    def test_not_redirected_if_determination_submitted(self):
        submission = ApplicationSubmissionFactory(lead=self.user)
        DeterminationFactory(submission=submission, rejected=True, submitted=True)

        self.post_page(
            submission,
            {"form-submitted-progress_form": "", "action": "rejected"},
            view_name="progress",
        )

        submission = self.refresh(submission)
        self.assertEqual(submission.status, "rejected")

    def test_not_redirected_if_wrong_determination_selected(self):
        submission = ApplicationSubmissionFactory(lead=self.user)
        DeterminationFactory(submission=submission, accepted=True, submitted=True)

        response = self.post_page(
            submission,
            {"progress_form": "", "action": "rejected"},
            view_name="progress",
        )
        self.assertContains(response, "you tried to progress")

        submission = self.refresh(submission)
        self.assertNotEqual(submission.status, "accepted")
        self.assertNotEqual(submission.status, "rejected")

    def test_cant_access_edit_button_when_applicant_editing(self):
        submission = ApplicationSubmissionFactory(status="more_info")
        response = self.get_page(submission)
        self.assertNotContains(response, self.url(submission, "edit", absolute=False))

    def test_can_access_edit_button(self):
        response = self.get_page(self.submission)
        self.assertContains(response, self.url(self.submission, "edit", absolute=False))

    def test_can_access_edit(self):
        response = self.get_page(self.submission, "edit")
        self.assertContains(response, self.submission.title)

    def test_previous_and_next_appears_on_page(self):
        proposal = InvitedToProposalFactory()
        response = self.get_page(proposal)
        self.assertContains(response, self.url(proposal.previous, absolute=False))

        response = self.get_page(proposal.previous)
        self.assertContains(response, self.url(proposal, absolute=False))

    def test_can_edit_submission(self):
        old_status = self.submission.status
        new_title = "A new Title"
        data = prepare_form_data(self.submission, title=new_title)
        response = self.post_page(self.submission, {"submit": True, **data}, "edit")

        url = self.url(self.submission)

        self.assertRedirects(response, url)
        submission = self.refresh(self.submission)

        # Staff edits don't affect the status
        self.assertEqual(old_status, submission.status)
        self.assertEqual(new_title, submission.title)

    def test_not_included_fields_render(self):
        submission = ApplicationSubmissionFactory(form_fields__exclude__checkbox=True)
        response = self.get_page(submission)
        self.assertNotContains(response, "check_one")

    def test_can_screen_submission(self):
        ScreeningStatus.objects.all().delete()
        screening_outcome1 = ScreeningStatusFactory()
        screening_outcome1.yes = True
        screening_outcome1.save()
        screening_outcome2 = ScreeningStatusFactory()
        screening_outcome2.yes = True
        screening_outcome2.default = True
        screening_outcome2.save()
        self.submission.screening_statuses.clear()
        self.submission.screening_statuses.add(screening_outcome2)
        url = reverse(
            "funds:submissions:partial-screening-card",
            kwargs={"pk": self.submission.pk},
        )
        self.client.post(
            url,
            {"action": screening_outcome1.id},
            secure=True,
            follow=True,
        )
        submission = self.refresh(self.submission)
        status = submission.get_current_screening_status()
        assert status == screening_outcome1

    def test_can_view_submission_screening_block(self):
        ScreeningStatus.objects.all().delete()
        screening_outcome1 = ScreeningStatusFactory()
        screening_outcome1.yes = True
        screening_outcome1.default = True
        screening_outcome1.yes = True
        screening_outcome1.save()
        screening_outcome2 = ScreeningStatusFactory()
        screening_outcome2.yes = False
        screening_outcome2.default = True
        screening_outcome2.save()
        self.submission.screening_statuses.clear()
        url = reverse(
            "funds:submissions:partial-screening-card",
            kwargs={"pk": self.submission.pk},
        )
        response = self.client.get(
            url,
            secure=True,
            follow=True,
        )
        self.assertContains(response, "Screening decision")

        # if there are no screening statuses, the block should not be visible
        ScreeningStatus.objects.all().delete()
        self.submission.screening_statuses.clear()
        response = self.client.get(url, secure=True, follow=True)
        # it returns 204 status code
        self.assertEqual(response.status_code, 204)

    def test_can_create_project(self):
        # check submission doesn't already have a Project
        self.assertFalse(self.submission.projects.exists())

        self.post_page(
            self.submission,
            {
                "project_create_form": "",
                "title": "Bucket one",
                "project_lead": self.user.id,
                "project_initial_status": CONTRACTING,
                "project_end": timezone.now().date(),
                "submission": self.submission.id,
            },
            view_name="create_project",
        )

        project = Project.objects.order_by("-pk").first()
        submission = ApplicationSubmission.objects.get(pk=self.submission.pk)

        self.assertTrue(submission.projects.exists())
        self.assertEqual(submission.projects.first().id, project.id)
        self.assertEqual(submission.projects.first().status, CONTRACTING)
        self.assertEqual(project.title, "Bucket one")

    @override_settings(PROJECTS_ALLOW_MULTIPLE=False)
    def test_cannot_create_second_project_when_multiple_disallowed(self):
        ProjectFactory(submission=self.submission)

        self.post_page(
            self.submission,
            {
                "project_create_form": "",
                "title": "Bucket two",
                "project_lead": self.user.id,
                "project_initial_status": CONTRACTING,
                "project_end": timezone.now().date(),
                "submission": self.submission.id,
            },
            view_name="create_project",
        )

        # The second project should have been rejected.
        self.assertEqual(self.submission.projects.count(), 1)

    @override_settings(PROJECTS_ALLOW_MULTIPLE=True)
    def test_can_create_second_project_when_multiple_allowed(self):
        ProjectFactory(submission=self.submission)

        self.post_page(
            self.submission,
            {
                "project_create_form": "",
                "title": "Bucket two",
                "project_lead": self.user.id,
                "project_initial_status": CONTRACTING,
                "project_end": timezone.now().date(),
                "submission": self.submission.id,
            },
            view_name="create_project",
        )

        self.assertEqual(self.submission.projects.count(), 2)

    def test_can_see_add_determination_primary_action(self):
        def assert_add_determination_displayed(submission, button_text):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(rf"\s*{button_text}\s*")
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string=pattern)
            )
            self.assertEqual(len(buttons), 1)

        submission = ApplicationSubmissionFactory(status="determination")

        # Phase: ready-for-determination, no determination
        # "Add determination" should be displayed
        assert_add_determination_displayed(submission, "Add determination")

        # Phase: ready-for-determination, draft determination
        # "Complete draft determination" should be displayed
        DeterminationFactory(
            submission=submission, author=self.user, accepted=True, submitted=False
        )
        assert_add_determination_displayed(submission, "Complete draft determination")

    def test_cant_see_add_determination_primary_action(self):
        def assert_add_determination_not_displayed(submission, button_text):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(rf"\s*{button_text}\s*")
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string=pattern)
            )
            self.assertEqual(len(buttons), 0)

        submission = ApplicationSubmissionFactory()

        # Phase: received / in_discussion
        # "Add determination" should not be displayed
        # "Complete draft determination" should not be displayed
        assert_add_determination_not_displayed(submission, "Add determination")
        assert_add_determination_not_displayed(
            submission, "Complete draft determination"
        )

        # Phase: accepted
        # "Add determination" should not be displayed
        # "Complete draft determination" should not be displayed
        submission.perform_transition("accepted", self.user)
        assert_add_determination_not_displayed(submission, "Add determination")
        assert_add_determination_not_displayed(
            submission, "Complete draft determination"
        )

    def test_screen_application_primary_action_is_displayed(self):
        ScreeningStatus.objects.all().delete()
        # Submission not screened
        screening_outcome_yes = ScreeningStatusFactory()
        screening_outcome_yes.yes = False
        screening_outcome_yes.default = True
        screening_outcome_yes.save()
        screening_outcome = ScreeningStatusFactory()
        screening_outcome.yes = True
        screening_outcome.default = True
        screening_outcome.save()
        self.submission.screening_statuses.clear()
        self.submission.screening_statuses.add(screening_outcome)
        url = reverse(
            "funds:submissions:partial-screening-card",
            kwargs={"pk": self.submission.pk},
        )
        response = self.client.get(
            url,
            secure=True,
            follow=True,
        )
        self.assertContains(response, "Screening decision")
        buttons = BeautifulSoup(response.content, "html5lib").find_all("button")
        self.assertEqual(len(buttons), 2)
        self.submission.screening_statuses.clear()

    def test_can_see_create_review_primary_action(self):
        def assert_create_review_displayed(submission, button_text):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(rf"\s*{button_text}\s*")
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string=pattern)
            )
            self.assertEqual(len(buttons), 1)

        submission = ApplicationSubmissionFactory(
            with_external_review=True, status="ext_internal_review"
        )

        # Phase: internal_review, no review
        # "Add a review" should be displayed
        assert_create_review_displayed(submission, "Add a review")

        # Phase: internal_review, draft review created
        # "Complete draft review" should be displayed
        review = ReviewFactory(
            submission=submission, author__reviewer=self.user, is_draft=True
        )
        assert_create_review_displayed(submission, "Complete draft review")
        review.delete()

        # Phase: external_review, no review
        # "Add a review" should be displayed
        submission.perform_transition("ext_post_review_discussion", self.user)
        submission.perform_transition("ext_external_review", self.user)
        assert_create_review_displayed(submission, "Add a review")

        # Phase: external_review, draft review created
        # "Complete draft review" should be displayed
        ReviewFactory(submission=submission, author__reviewer=self.user, is_draft=True)
        assert_create_review_displayed(submission, "Complete draft review")

    def test_cant_see_create_review_primary_action(self):
        def assert_create_review_not_displayed(submission, button_text):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(rf"\s*{button_text}\s*")
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string=pattern)
            )
            self.assertEqual(len(buttons), 0)

        submission = ApplicationSubmissionFactory(with_external_review=True)

        # Phase: received / in_discussion
        # "Add a review" should not be displayed
        # "Complete draft review" should not be displayed
        assert_create_review_not_displayed(submission, "Add a review")
        assert_create_review_not_displayed(submission, "Complete draft review")

        # Phase: internal_review, review completed
        # "Add a review" should not be displayed
        # "Update draft review" should not be displayed
        submission.perform_transition("ext_internal_review", self.user)
        ReviewFactory(submission=submission, author__reviewer=self.user, is_draft=False)
        assert_create_review_not_displayed(submission, "Add a review")
        assert_create_review_not_displayed(submission, "Complete draft review")

        # Phase: external_review, review completed
        # "Add a review" should not be displayed
        # "Update draft review" should not be displayed
        submission.perform_transition("ext_post_review_discussion", self.user)
        submission.perform_transition("ext_external_review", self.user)
        assert_create_review_not_displayed(submission, "Add a review")
        assert_create_review_not_displayed(submission, "Complete draft review")

    def test_can_see_assign_reviewers_primary_action(self):
        def assert_assign_reviewers_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find(class_="layout-sidebar")
                .find_all("button", class_="btn-primary", string="Assign reviewers")
            )
            self.assertEqual(len(buttons), 1)

        submission = ApplicationSubmissionFactory(status="internal_review")
        reviewer_role_a = ReviewerRoleFactory()
        reviewer_role_b = ReviewerRoleFactory()

        # Phase: internal_review - no reviewers assigned
        # Assign reviewers should be displayed
        assert_assign_reviewers_displayed(submission)

        # Phase: internal_review - not all reviewer types assigned
        # Assign reviewers should be displayed
        AssignedReviewersFactory(
            submission=submission, reviewer=ReviewerFactory(), role=reviewer_role_a
        )
        assert_assign_reviewers_displayed(submission)

        # Phase: external_review - no reviewers assigned
        # Assign reviewers should be displayed
        submission = ApplicationSubmissionFactory(
            with_external_review=True, status="ext_external_review"
        )
        assert_assign_reviewers_displayed(submission)

        # Phase: external_review - all reviewers types assigned
        # Assign reviewers should still be displayed
        AssignedReviewersFactory(
            submission=submission, reviewer=ReviewerFactory(), role=reviewer_role_a
        )
        AssignedReviewersFactory(
            submission=submission, reviewer=ReviewerFactory(), role=reviewer_role_b
        )
        assert_assign_reviewers_displayed(submission)

    def test_cant_see_assign_reviewers_primary_action(self):
        def assert_assign_reviewers_not_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find(class_="layout-sidebar")
                .find_all("a", class_="btn-primary", string="Assign reviewers")
            )
            self.assertEqual(len(buttons), 0)

        submission = ApplicationSubmissionFactory()
        reviewer_role = ReviewerRoleFactory()
        # Phase: received / in_discussion
        # Assign reviewers should not be displayed
        assert_assign_reviewers_not_displayed(submission)

        # Phase: internal_review - all reviewer types assigned
        # Assign reviewers should not be displayed
        AssignedReviewersFactory(
            submission=submission, reviewer=ReviewerFactory(), role=reviewer_role
        )
        assert_assign_reviewers_not_displayed(submission)

    def test_can_see_assign_reviewers_secondary_action(self):
        def assert_assign_reviewers_secondary_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find(class_="layout-sidebar")
                .find_all("button", class_="btn-outline", string="Reviewers")
            )
            self.assertEqual(len(buttons), 1)

        submission = ApplicationSubmissionFactory()
        reviewer_role = ReviewerRoleFactory()

        # Phase: received / in_discussion
        assert_assign_reviewers_secondary_displayed(submission)

        # Phase: internal_review - no reviewers assigned
        submission.perform_transition("internal_review", self.user)
        assert_assign_reviewers_secondary_displayed(submission)

        # Phase: internal_review - all reviewer types assigned
        AssignedReviewersFactory(
            submission=submission, reviewer=ReviewerFactory(), role=reviewer_role
        )
        assert_assign_reviewers_secondary_displayed(submission)

    def test_can_see_view_determination_primary_action(self):
        def assert_view_determination_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string="View determination")
            )
            self.assertEqual(len(buttons), 1)

        # Phase: accepted
        submission = ApplicationSubmissionFactory(status="accepted")
        DeterminationFactory(
            submission=submission, author=self.user, accepted=True, submitted=True
        )
        assert_view_determination_displayed(submission)

        # Phase: rejected
        submission = ApplicationSubmissionFactory(status="rejected")
        DeterminationFactory(
            submission=submission, author=self.user, rejected=True, submitted=True
        )
        assert_view_determination_displayed(submission)

    def test_cant_see_view_determination_primary_action(self):
        def assert_view_determination_not_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string="View determination")
            )
            self.assertEqual(len(buttons), 0)

        # Phase: received / in_discussion
        submission = ApplicationSubmissionFactory()
        assert_view_determination_not_displayed(submission)

        # Phase: ready-for-determination, no determination
        submission.perform_transition("determination", self.user)
        assert_view_determination_not_displayed(submission)

        # Phase: ready-for-determination, draft determination
        DeterminationFactory(
            submission=submission, author=self.user, accepted=True, submitted=False
        )
        assert_view_determination_not_displayed(submission)

    def test_staff_cant_see_application_draft_status(self):
        factory = RequestFactory()
        submission = ApplicationSubmissionFactory(status="draft")
        ProjectFactory(submission=submission)

        request = factory.get(f"/submission/{submission.pk}")
        request.user = StaffFactory()

        with self.assertRaises(Http404):
            SubmissionDetailView.as_view()(request, pk=submission.pk)

    @override_settings(SUBMISSIONS_DRAFT_ACCESS_STAFF=True)
    def test_staff_can_see_application_draft_status(self):
        factory = RequestFactory()
        submission = ApplicationSubmissionFactory(status="draft")
        ProjectFactory(submission=submission)

        request = factory.get(f"/submission/{submission.pk}")
        request.user = StaffFactory()

        response = SubmissionDetailView.as_view()(request, pk=submission.pk)
        self.assertEqual(response.status_code, 200)

    def test_applicant_can_see_application_draft_status(self):
        factory = RequestFactory()
        user = ApplicantFactory()
        submission = ApplicationSubmissionFactory(status="draft", user=user)
        ProjectFactory(submission=submission)

        request = factory.get(f"/submission/{submission.pk}")
        request.user = user

        response = SubmissionDetailView.as_view()(request, pk=submission.pk)
        self.assertEqual(response.status_code, 200)


class TestAuthorUpdateView(BaseSubmissionViewTestCase):
    user_factory = StaffFactory

    def test_staff_can_update_author(self):
        submission = ApplicationSubmissionFactory()
        new_author = ApplicantFactory()

        data = {
            "author_form": "",
            "author": new_author.id,
        }
        response = self.post_page(submission, data, view_name="change_author")
        self.assertEqual(response.status_code, 200)

        submission.refresh_from_db()
        self.assertEqual(submission.user, new_author)


class TestReviewersUpdateView(BaseSubmissionViewTestCase):
    user_factory = StaffFactory

    def setUp(self):
        super().setUp()
        self.staff = StaffFactory.create_batch(4)
        self.reviewers = ReviewerFactory.create_batch(4)
        self.roles = ReviewerRoleFactory.create_batch(2)

    def post_form(self, submission, reviewer_roles=None, reviewers=None):
        if reviewer_roles is None:
            reviewer_roles = []
        if reviewers is None:
            reviewers = []
        data = {
            "reviewer_form": "",
            "reviewer_reviewers": [r.id for r in reviewers],
        }
        data.update(
            **{
                f"role_reviewer_{str(role.id)}": reviewer.id
                for role, reviewer in zip(self.roles, reviewer_roles, strict=False)
            }
        )
        return self.post_page(submission, data, view_name="reviewers_update")

    def test_lead_can_add_staff_single(self):
        submission = ApplicationSubmissionFactory(lead=self.user)

        self.post_form(submission, reviewer_roles=[self.staff[0]])

        self.assertCountEqual(submission.reviewers.all(), [self.staff[0]])

    def test_lead_can_change_staff_single(self):
        submission = ApplicationSubmissionFactory(lead=self.user)
        AssignedWithRoleReviewersFactory(
            role=self.roles[0], submission=submission, reviewer=self.staff[0]
        )
        self.assertCountEqual(submission.reviewers.all(), [self.staff[0]])

        self.post_form(submission, reviewer_roles=[self.staff[1]])

        self.assertCountEqual(submission.reviewers.all(), [self.staff[1]])
        self.assertEqual(
            submission.assigned.with_roles().first().reviewer, self.staff[1]
        )

    def test_lead_cant_add_reviewers_single(self):
        submission = ApplicationSubmissionFactory(lead=self.user)

        self.post_form(submission, reviewers=self.reviewers)

        self.assertCountEqual(submission.reviewers.all(), [])

    def test_lead_can_add_reviewers_for_proposal(self):
        submission = InvitedToProposalFactory(lead=self.user)

        self.post_form(submission, reviewers=self.reviewers)

        self.assertCountEqual(submission.reviewers.all(), self.reviewers)

    def test_lead_can_remove_some_reviewers_for_proposal(self):
        submission = InvitedToProposalFactory(lead=self.user, reviewers=self.reviewers)
        self.assertCountEqual(submission.reviewers.all(), self.reviewers)

        self.post_form(submission, reviewers=self.reviewers[0:2])

        self.assertCountEqual(submission.reviewers.all(), self.reviewers[0:2])

    def test_staff_cant_add_reviewers_proposal(self):
        submission = ApplicationSubmissionFactory()

        self.post_form(submission, reviewers=self.reviewers)

        self.assertCountEqual(submission.reviewers.all(), [])

    def test_staff_cant_remove_reviewers_proposal(self):
        submission = ApplicationSubmissionFactory(reviewers=self.reviewers)
        self.assertCountEqual(submission.reviewers.all(), self.reviewers)

        self.post_form(submission, reviewers=[])

        self.assertCountEqual(submission.reviewers.all(), self.reviewers)

    def test_lead_can_change_role_reviewer_and_review_remains(self):
        submission = ApplicationSubmissionFactory()
        AssignedWithRoleReviewersFactory(
            role=self.roles[0], submission=submission, reviewer=self.staff[0]
        )

        # Add a review from that staff reviewer
        ReviewFactory(
            submission=submission, author__reviewer=self.staff[0], author__staff=True
        )

        # Assign a different reviewer to the same role
        self.post_form(submission, reviewer_roles=[self.staff[1]])

        # Make sure that the ex-role-reviewer is still assigned record
        self.assertCountEqual(submission.reviewers.all(), self.staff[0:2])

    def test_can_be_made_role_and_not_duplicated(self):
        submission = ApplicationSubmissionFactory()

        ReviewFactory(
            submission=submission, author__reviewer=self.staff[0], author__staff=True
        )

        self.post_form(submission, reviewer_roles=[self.staff[0]])
        self.assertCountEqual(submission.reviewers.all(), [self.staff[0]])

    def test_can_remove_external_reviewer_and_review_remains(self):
        submission = InvitedToProposalFactory(lead=self.user)
        reviewer = self.reviewers[0]
        AssignedReviewersFactory(submission=submission, reviewer=reviewer)
        ReviewFactory(submission=submission, author__reviewer=reviewer)

        self.post_form(submission, reviewers=[])

        self.assertCountEqual(submission.reviewers.all(), [reviewer])

    def test_can_add_external_reviewer_and_review_remains(self):
        submission = InvitedToProposalFactory(lead=self.user)
        reviewer = self.reviewers[0]
        AssignedReviewersFactory(submission=submission, reviewer=reviewer)
        ReviewFactory(submission=submission, author__reviewer=reviewer)

        self.post_form(submission, reviewers=[self.reviewers[1]])

        self.assertCountEqual(submission.reviewers.all(), [reviewer, self.reviewers[1]])

    @patch("hypha.apply.funds.views.submission_edit.messenger")
    def test_unchanged_role_reviewer_not_reported_as_updated(self, messenger):
        submission = ApplicationSubmissionFactory(lead=self.user)
        AssignedWithRoleReviewersFactory(
            role=self.roles[0], submission=submission, reviewer=self.staff[0]
        )

        self.post_form(submission, reviewer_roles=[self.staff[0]])

        self.assertCountEqual(messenger.call_args.kwargs["added"], [])
        self.assertCountEqual(messenger.call_args.kwargs["removed"], [])

    @patch("hypha.apply.funds.views.submission_edit.messenger")
    def test_changed_role_reviewer_reported_as_updated(self, messenger):
        submission = ApplicationSubmissionFactory(lead=self.user)
        AssignedWithRoleReviewersFactory(
            role=self.roles[0], submission=submission, reviewer=self.staff[0]
        )

        self.post_form(submission, reviewer_roles=[self.staff[1]])

        added = messenger.call_args.kwargs["added"]
        removed = messenger.call_args.kwargs["removed"]
        self.assertEqual([a.reviewer for a in added], [self.staff[1]])
        self.assertEqual([r.reviewer for r in removed], [self.staff[0]])


class TestReviewerSubmissionView(BaseSubmissionViewTestCase):
    user_factory = ReviewerFactory

    def setUp(self):
        super().setUp()
        self.applicant = ApplicantFactory()
        self.reviewer_role = ReviewerRoleFactory()
        apply_site = ApplySiteFactory()
        self.reviewer_settings, _ = ReviewerSettings.objects.get_or_create(
            site_id=apply_site.id
        )
        self.reviewer_settings.use_settings = True
        self.reviewer_settings.save()

    def test_cant_see_add_determination_primary_action(self):
        def assert_add_determination_not_displayed(submission, button_text):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(rf"\s*{button_text}\s*")
            buttons = BeautifulSoup(response.content, "html5lib").find_all(
                "a", class_="btn-primary", string=pattern
            )
            self.assertEqual(len(buttons), 0)

        submission = ApplicationSubmissionFactory(
            status="determination", user=self.applicant, reviewers=[self.user]
        )

        # Phase: ready-for-determination, no determination
        # "Add determination" should not be displayed
        # "Complete draft determination" should not be displayed
        assert_add_determination_not_displayed(submission, "Add determination")
        assert_add_determination_not_displayed(
            submission, "Complete draft determination"
        )

        # Phase: ready-for-determination, draft determination
        # "Add determination" should not be displayed
        # "Complete draft determination" should not be displayed
        DeterminationFactory(submission=submission, accepted=True, submitted=False)
        assert_add_determination_not_displayed(submission, "Add determination")
        assert_add_determination_not_displayed(
            submission, "Complete draft determination"
        )

    def test_can_see_create_review_primary_action(self):
        def assert_create_review_displayed(submission, button_text):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(rf"\s*{button_text}\s*")
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string=pattern)
            )
            self.assertEqual(len(buttons), 1)

        submission = ApplicationSubmissionFactory(
            with_external_review=True,
            status="ext_external_review",
            user=self.applicant,
            reviewers=[self.user],
        )

        # Phase: external_review, no review
        # "Add a review" should be displayed
        submission.perform_transition("ext_post_review_discussion", self.user)
        submission.perform_transition("ext_external_review", self.user)
        assert_create_review_displayed(submission, "Add a review")

        # Phase: external_review, draft review created
        # "Complete draft review" should be displayed
        ReviewFactory(submission=submission, author__reviewer=self.user, is_draft=True)
        assert_create_review_displayed(submission, "Complete draft review")

    def test_cant_see_draft_answers_partial(self):
        self.reviewer_settings.use_settings = False
        self.reviewer_settings.save()
        submission = ApplicationSubmissionFactory(
            status=DRAFT_STATE, user=self.applicant
        )
        response = self.client.get(
            reverse("apply:submissions:partial-answers", kwargs={"pk": submission.pk}),
            secure=True,
        )
        self.assertEqual(response.status_code, 403)

    def test_cant_see_create_review_primary_action(self):
        def assert_create_review_not_displayed(submission, button_text):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(rf"\s*{button_text}\s*")
            buttons = BeautifulSoup(response.content, "html5lib").find_all(
                "a", class_="btn-primary", string=pattern
            )
            self.assertEqual(len(buttons), 0)

        submission = ApplicationSubmissionFactory(
            with_external_review=True, user=self.applicant, reviewers=[self.user]
        )

        # Phase: received / in_discussion
        # "Add a review" should not be displayed
        # "Complete draft review" should not be displayed
        assert_create_review_not_displayed(submission, "Add a review")
        assert_create_review_not_displayed(submission, "Complete draft review")

        # Phase: internal_review, only viewable by staff users
        # "Add a review" should not be displayed
        # "Update draft review" should not be displayed
        submission.perform_transition("ext_internal_review", self.user)
        assert_create_review_not_displayed(submission, "Add a review")
        assert_create_review_not_displayed(submission, "Complete draft review")

        # Phase: external_review, review completed
        # "Add a review" should not be displayed
        # "Update draft review" should not be displayed
        submission.perform_transition("ext_post_review_discussion", self.user)
        submission.perform_transition("ext_external_review", self.user)
        ReviewFactory(submission=submission, author__reviewer=self.user, is_draft=False)
        assert_create_review_not_displayed(submission, "Add a review")
        assert_create_review_not_displayed(submission, "Complete draft review")

    def test_cant_see_assign_reviewers_primary_action(self):
        submission = ApplicationSubmissionFactory(
            status="internal_review", user=self.applicant, reviewers=[self.user]
        )
        response = self.get_page(submission)

        buttons = (
            BeautifulSoup(response.content, "html5lib")
            .find(class_="layout-sidebar")
            .find_all("a", class_="btn-primary", string="Assign reviewers")
        )
        self.assertEqual(len(buttons), 0)

    def test_cant_see_assign_reviewers_secondary_action(self):
        submission = ApplicationSubmissionFactory(
            status="internal_review", user=self.applicant, reviewers=[self.user]
        )
        response = self.get_page(submission)
        buttons = (
            BeautifulSoup(response.content, "html5lib")
            .find(class_="layout-sidebar")
            .find_all("a", class_="btn-outline", string="Reviewers")
        )
        self.assertEqual(len(buttons), 0)

    def test_can_see_view_determination_primary_action(self):
        def assert_view_determination_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string="View determination")
            )
            self.assertEqual(len(buttons), 1)

        # Phase: accepted
        submission = ApplicationSubmissionFactory(
            status="accepted", user=self.applicant, reviewers=[self.user]
        )
        DeterminationFactory(submission=submission, accepted=True, submitted=True)
        assert_view_determination_displayed(submission)

        # Phase: rejected
        submission = ApplicationSubmissionFactory(
            status="rejected", user=self.applicant, reviewers=[self.user]
        )
        DeterminationFactory(submission=submission, rejected=True, submitted=True)
        assert_view_determination_displayed(submission)

    def test_cant_see_view_determination_primary_action(self):
        def assert_view_determination_not_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find(class_="layout-sidebar")
                .find_all("a", class_="btn-primary", string="View determination")
            )
            self.assertEqual(len(buttons), 0)

        # Phase: received / in_discussion
        submission = ApplicationSubmissionFactory(
            user=self.applicant, reviewers=[self.user]
        )
        assert_view_determination_not_displayed(submission)

        # Phase: ready-for-determination, no determination
        submission.perform_transition("determination", self.user)
        assert_view_determination_not_displayed(submission)

        # Phase: ready-for-determination, draft determination
        DeterminationFactory(
            submission=submission, author=self.user, accepted=True, submitted=False
        )
        assert_view_determination_not_displayed(submission)

    def test_can_access_any_submission(self):
        """
        Reviewer settings are being used with default values.
        """
        submission = ApplicationSubmissionFactory(user=self.applicant)
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

    def test_can_only_access_reviewed_submission(self):
        self.reviewer_settings.submission = "reviewed"
        self.reviewer_settings.state = "all"
        self.reviewer_settings.outcome = "all"
        self.reviewer_settings.save()
        submission = ApplicationSubmissionFactory(
            user=self.applicant, reviewers=[self.user]
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 403)

        ReviewFactory(submission=submission, author__reviewer=self.user, is_draft=False)
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

    def test_can_only_access_external_review_or_higher_submission(self):
        self.reviewer_settings.submission = "all"
        self.reviewer_settings.state = "ext_state_or_higher"
        self.reviewer_settings.outcome = "all"
        self.reviewer_settings.assigned = False
        self.reviewer_settings.save()

        submission = ApplicationSubmissionFactory(user=self.applicant)
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 403)

        submission = ApplicationSubmissionFactory(
            with_external_review=True, user=self.applicant
        )
        submission.perform_transition("ext_internal_review", self.user)
        submission.perform_transition("ext_post_review_discussion", self.user)
        submission.perform_transition("ext_external_review", self.user)
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

    def test_cant_access_dismissed_submission(self):
        self.reviewer_settings.submission = "all"
        self.reviewer_settings.state = "all"
        self.reviewer_settings.outcome = "all"
        self.reviewer_settings.assigned = False
        self.reviewer_settings.save()

        submission = ApplicationSubmissionFactory(
            status="rejected", user=self.applicant
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

        self.reviewer_settings.outcome = "all_except_dismissed"
        self.reviewer_settings.save()
        submission = ApplicationSubmissionFactory(
            status="rejected", user=self.applicant
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 403)

    def test_can_only_access_accepted_submission(self):
        self.reviewer_settings.submission = "all"
        self.reviewer_settings.state = "all"
        self.reviewer_settings.save()

        submission = ApplicationSubmissionFactory(
            status="rejected", user=self.applicant
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

        self.reviewer_settings.outcome = "accepted"
        self.reviewer_settings.save()
        submission = ApplicationSubmissionFactory(
            status="rejected", user=self.applicant
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 403)

        submission = ApplicationSubmissionFactory(
            status="accepted", user=self.applicant
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

    def test_can_only_access_assigned_submission(self):
        self.reviewer_settings.submission = "all"
        self.reviewer_settings.state = "all"
        self.reviewer_settings.outcome = "all"
        self.reviewer_settings.save()

        submission = ApplicationSubmissionFactory(
            status="accepted", user=self.applicant
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

        self.reviewer_settings.assigned = True
        self.reviewer_settings.save()

        submission = ApplicationSubmissionFactory(
            status="accepted", user=self.applicant
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 403)

        submission = ApplicationSubmissionFactory(
            status="accepted", user=self.applicant, reviewers=[self.user]
        )
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

    def test_can_view_applicant_pii(self):
        submission = ApplicationSubmissionFactory(
            with_external_review=True,
            status="ext_external_review",
            user=self.applicant,
            reviewers=[self.user],
        )

        response = self.get_page(submission)

        self.assertContains(response, str(self.applicant))
        self.assertContains(response, self.applicant.email)

    @override_settings(HIDE_IDENTITY_FROM_REVIEWERS=True)
    def test_cant_view_applicant_pii(self):
        submission = ApplicationSubmissionFactory(
            with_external_review=True,
            status="ext_external_review",
            user=self.applicant,
            reviewers=[self.user],
        )

        response = self.get_page(submission)

        self.assertNotContains(response, str(self.applicant))
        self.assertNotContains(response, self.applicant.email)


class TestApplicantSubmissionView(BaseSubmissionViewTestCase):
    user_factory = ApplicantFactory
    submission = None
    draft_proposal_submission = None

    def setUp(self):
        super().setUp()
        self.submission = ApplicationSubmissionFactory(user=self.user)
        self.draft_proposal_submission = InvitedToProposalFactory(
            user=self.user, draft=True
        )

    def __setUp__(self):
        self.refresh(self.submission)
        self.refresh(self.draft_proposal_submission)

    def test_can_view_own_submission(self):
        response = self.get_page(self.submission)
        self.assertContains(response, self.submission.title)

    def test_sees_latest_draft_if_it_exists(self):
        draft_revision = ApplicationRevisionFactory(submission=self.submission)
        self.submission.draft_revision = draft_revision
        self.submission.save()

        draft_submission = self.submission.from_draft()
        response = self.get_page(self.submission)

        self.assertContains(response, draft_submission.title)

    def test_cant_view_others_submission(self):
        submission = ApplicationSubmissionFactory()
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 403)

    def test_get_edit_link_when_editable(self):
        submission = ApplicationSubmissionFactory(user=self.user, status="more_info")
        response = self.get_page(submission)
        self.assertContains(response, "Edit")
        self.assertContains(response, self.url(submission, "edit", absolute=False))
        self.assertNotContains(response, "Congratulations")

    def test_get_congratulations_draft_proposal(self):
        response = self.get_page(self.draft_proposal_submission)
        self.assertContains(response, "Congratulations")

    def test_can_edit_own_submission(self):
        response = self.get_page(self.draft_proposal_submission, "edit")
        self.assertContains(response, self.draft_proposal_submission.title)

    def test_can_submit_submission(self):
        old_status = self.draft_proposal_submission.status

        data = prepare_form_data(
            self.draft_proposal_submission, title="This is different"
        )

        response = self.post_page(
            self.draft_proposal_submission, {"submit": True, **data}, "edit"
        )

        url = self.url_from_pattern(
            "funds:submissions:detail", kwargs={"pk": self.draft_proposal_submission.id}
        )

        self.assertRedirects(response, url)
        submission = self.refresh(self.draft_proposal_submission)
        self.assertNotEqual(old_status, submission.status)

    @patch("hypha.apply.funds.views.submission_edit.messenger")
    def test_changed_submission_reported_as_edited(self, messenger):
        submission = ApplicationSubmissionFactory(user=self.user, status="more_info")
        data = prepare_form_data(submission, title="This is different")

        self.post_page(submission, {"submit": True, **data}, "edit")

        submission = self.refresh(submission)
        messenger.assert_called_once()
        self.assertEqual(messenger.call_args.args, (MESSAGES.APPLICANT_EDIT,))
        self.assertEqual(
            messenger.call_args.kwargs["related"], submission.live_revision
        )

    @patch("hypha.apply.funds.views.submission_edit.messenger")
    def test_unchanged_submission_not_reported_as_edited(self, messenger):
        submission = ApplicationSubmissionFactory(user=self.user, status="more_info")
        data = prepare_form_data(submission)
        # Submit once so the stored data is exactly what the form produces.
        self.post_page(submission, {"submit": True, **data}, "edit")
        submission = self.refresh(submission)
        submission.status = "more_info"
        submission.save()
        revisions = submission.revisions.count()
        messenger.reset_mock()

        self.post_page(submission, {"submit": True, **data}, "edit")

        self.assertEqual(submission.revisions.count(), revisions)
        messenger.assert_not_called()

    def test_gets_draft_on_edit_submission(self):
        draft_revision = ApplicationRevisionFactory(
            submission=self.draft_proposal_submission
        )
        self.draft_proposal_submission.draft_revision = draft_revision
        self.draft_proposal_submission.save()

        response = self.get_page(self.draft_proposal_submission, "edit")
        self.assertDictEqual(
            response.context["object"].form_data, draft_revision.form_data
        )

    def test_cant_edit_submission_incorrect_state(self):
        submission = InvitedToProposalFactory(user=self.user)
        response = self.get_page(submission, "edit")
        self.assertEqual(response.status_code, 403)

    def test_cant_edit_other_submission(self):
        submission = InvitedToProposalFactory(draft=True)
        response = self.get_page(submission, "edit")
        self.assertEqual(response.status_code, 403)

    def test_cant_see_or_screen_submission(self):
        """
        Test that an applicant cannot set the screening decision
        and that they don't see the screening decision form.
        """
        outcome = ScreeningStatusFactory()
        url = reverse(
            "funds:submissions:partial-screening-card",
            kwargs={"pk": self.submission.pk},
        )
        response = self.client.get(url, secure=True, follow=True)
        self.assertEqual(response.status_code, 204)

        # trying to post to the screening decision form
        response = self.client.post(
            url, {"action": outcome.id}, secure=True, follow=True
        )
        self.assertEqual(response.status_code, 204)

    def test_cant_see_add_determination_primary_action(self):
        def assert_add_determination_not_displayed(submission, button_text):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(rf"\s*{button_text}\s*")
            buttons = BeautifulSoup(response.content, "html5lib").find_all(
                "a", class_="btn-primary", string=pattern
            )
            self.assertEqual(len(buttons), 0)

        submission = ApplicationSubmissionFactory(
            status="determination", user=self.user
        )

        # Phase: ready-for-determination, no determination
        # "Add determination" should not be displayed
        # "Complete draft determination" should not be displayed
        assert_add_determination_not_displayed(submission, "Add determination")
        assert_add_determination_not_displayed(
            submission, "Complete draft determination"
        )

        # Phase: ready-for-determination, draft determination
        # "Add determination" should not be displayed
        # "Complete draft determination" should not be displayed
        DeterminationFactory(submission=submission, accepted=True, submitted=False)
        assert_add_determination_not_displayed(submission, "Add determination")
        assert_add_determination_not_displayed(
            submission, "Complete draft determination"
        )

    def test_cant_see_create_review_primary_action(self):
        def assert_create_review_not_displayed(submission):
            response = self.get_page(submission)
            # Ignore whitespace (including line breaks) in button text
            pattern = re.compile(r"\s*Add a review\s*")
            buttons = BeautifulSoup(response.content, "html5lib").find_all(
                "a", class_="btn-primary", string=pattern
            )
            self.assertEqual(len(buttons), 0)

        submission = ApplicationSubmissionFactory(user=self.user)

        # Phase: received / in_discussion
        # "Add a review" should not be displayed
        assert_create_review_not_displayed(submission)

        # Phase: internal_review
        # "Add a review" should not be displayed
        staff_user = StaffFactory()
        submission.perform_transition("internal_review", staff_user)
        assert_create_review_not_displayed(submission)

    def test_cant_see_assign_reviewers_primary_action(self):
        submission = ApplicationSubmissionFactory(
            status="internal_review", user=self.user
        )
        ReviewerRoleFactory()
        response = self.get_page(submission)
        buttons = (
            BeautifulSoup(response.content, "html5lib")
            .find(class_="layout-sidebar")
            .find_all("a", class_="btn-primary", string="Assign reviewers")
        )
        self.assertEqual(len(buttons), 0)

    def test_cant_see_assign_reviewers_secondary_action(self):
        submission = ApplicationSubmissionFactory(
            status="internal_review", user=self.user
        )
        ReviewerRoleFactory()
        response = self.get_page(submission)
        buttons = (
            BeautifulSoup(response.content, "html5lib")
            .find(class_="layout-sidebar")
            .find_all("a", class_="btn-outline", string="Reviewers")
        )
        self.assertEqual(len(buttons), 0)

    def test_can_see_view_determination_primary_action(self):
        def assert_view_determination_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find("section", attrs={"data-testid": "sidebar-primary-actions"})
                .find_all("a", class_="btn-primary", string="View determination")
            )
            self.assertEqual(len(buttons), 1)

        # Phase: accepted
        submission = ApplicationSubmissionFactory(status="accepted", user=self.user)
        DeterminationFactory(submission=submission, accepted=True, submitted=True)
        assert_view_determination_displayed(submission)

        # Phase: rejected
        submission = ApplicationSubmissionFactory(status="rejected", user=self.user)
        DeterminationFactory(submission=submission, rejected=True, submitted=True)
        assert_view_determination_displayed(submission)

    def test_cant_see_view_determination_primary_action(self):
        def assert_view_determination_not_displayed(submission):
            response = self.get_page(submission)
            buttons = (
                BeautifulSoup(response.content, "html5lib")
                .find(class_="layout-sidebar")
                .find_all("a", class_="btn-primary", string="View determination")
            )
            self.assertEqual(len(buttons), 0)

        # Phase: received / in_discussion
        submission = ApplicationSubmissionFactory(user=self.user)
        assert_view_determination_not_displayed(submission)

        # Phase: ready-for-determination, no determination
        submission.perform_transition("determination", self.user)
        assert_view_determination_not_displayed(submission)

        # Phase: ready-for-determination, draft determination
        DeterminationFactory(submission=submission, accepted=True, submitted=False)
        assert_view_determination_not_displayed(submission)

    @override_settings(HIDE_STAFF_IDENTITY=True)
    def test_applicant_cant_see_hidden_lead(self):
        lead = StaffFactory()
        submission = ApplicationSubmissionFactory(user=self.user, lead=lead)
        DeterminationFactory(submission=submission, accepted=True, submitted=True)
        response = self.get_page(submission)
        self.assertNotContains(response, str(lead))

    def test_applicant_can_see_lead(self):
        lead = StaffFactory()
        submission = ApplicationSubmissionFactory(user=self.user, lead=lead)
        response = self.client.get(
            reverse("apply:submissions:partial-get-lead", kwargs={"pk": submission.pk}),
            secure=True,
            follow=True,
        )
        self.assertContains(response, str(lead))


class TestRevisionsView(BaseSubmissionViewTestCase):
    user_factory = ApplicantFactory

    def test_create_revisions_on_submit(self):
        submission = ApplicationSubmissionFactory(
            status="draft_proposal", workflow_stages=2, user=self.user
        )
        old_data = submission.form_data.copy()

        new_title = "New title"
        new_data = prepare_form_data(submission, title=new_title)

        self.post_page(submission, {"submit": True, **new_data}, "edit")

        submission = self.refresh(submission)

        self.maxDiff = None
        self.assertEqual(submission.status, "proposal_discussion")
        self.assertEqual(submission.revisions.count(), 2)
        self.assertDictEqual(submission.revisions.last().form_data, old_data)
        self.assertDictEqual(submission.live_revision.form_data, submission.form_data)
        self.assertEqual(submission.live_revision.author, self.user)
        self.assertEqual(submission.title, new_title)

    def test_dont_update_live_revision_on_save(self):
        submission = ApplicationSubmissionFactory(
            status="draft_proposal", workflow_stages=2, user=self.user
        )
        old_data = submission.form_data.copy()

        new_data = prepare_form_data(submission, title="New title")

        self.post_page(submission, {"save": True, **new_data}, "edit")

        submission = self.refresh(submission)

        self.maxDiff = None
        self.assertEqual(submission.status, "draft_proposal")
        self.assertEqual(submission.revisions.count(), 2)
        self.assertDictEqual(
            submission.draft_revision.form_data, submission.from_draft().form_data
        )
        self.assertEqual(submission.draft_revision.author, self.user)
        self.assertDictEqual(submission.live_revision.form_data, old_data)

    def test_existing_draft_edit_and_submit(self):
        submission = ApplicationSubmissionFactory(
            status="draft_proposal", workflow_stages=2, user=self.user
        )
        draft_data = prepare_form_data(submission, title="A new title")

        self.post_page(submission, {"save": True, **draft_data}, "edit")

        submission = self.refresh(submission)

        newer_title = "Newer title"
        draft_data = prepare_form_data(submission, title=newer_title)
        self.post_page(submission, {"submit": True, **draft_data}, "edit")

        submission = self.refresh(submission)

        self.maxDiff = None
        self.assertDictEqual(
            submission.draft_revision.form_data, submission.from_draft().form_data
        )
        self.assertDictEqual(submission.live_revision.form_data, submission.form_data)
        self.assertEqual(submission.revisions.count(), 2)

        self.assertEqual(submission.title, newer_title)

    def test_draft_can_be_changed_back_to_live_data(self):
        submission = ApplicationSubmissionFactory(
            status="draft_proposal", workflow_stages=2, user=self.user
        )

        def post(action, title):
            data = prepare_form_data(self.refresh(submission), title=title)
            for field_id in submission.file_field_ids:
                # Uploading a file is a change, leave the existing ones in place.
                data.pop(field_id, None)
            self.post_page(submission, {action: True, **data}, "edit")

        # Store the data as the form cleans it, so posting it again is identical.
        post("submit", "Live title")
        ApplicationSubmission.objects.filter(pk=submission.pk).update(
            status="draft_proposal"
        )

        for action in ["save", "preview"]:
            with self.subTest(action=action):
                post("save", "Draft title")
                draft = self.refresh(submission).draft_revision
                self.assertEqual(draft.form_data["title"], "Draft title")

                post(action, "Live title")
                draft = self.refresh(submission).draft_revision
                self.assertEqual(draft.form_data["title"], "Live title")

        post("save", "Draft title")
        post("submit", "Live title")
        updated = self.refresh(submission)
        self.assertEqual(updated.title, "Live title")
        self.assertEqual(updated.live_revision.form_data["title"], "Live title")


class TestSubmitEditNotifications(BaseSubmissionViewTestCase):
    """Submitting an edit sends one notification, not one per thing that happened."""

    user_factory = ApplicantFactory

    def submit_edit(self, submission, data):
        """Submit the edit form and return the types of the messages it triggered."""
        existing = list(Event.objects.values_list("pk", flat=True))
        self.post_page(submission, {"submit": True, **data}, "edit")
        return list(
            Event.objects.exclude(pk__in=existing)
            .order_by("pk")
            .values_list("type", flat=True)
        )

    def test_changed_submission_only_sends_edit(self):
        submission = ApplicationSubmissionFactory(user=self.user, status="more_info")

        data = prepare_form_data(submission, title="New title")
        sent = self.submit_edit(submission, data)

        self.assertEqual(self.refresh(submission).status, INITIAL_STATE)
        self.assertEqual(sent, [MESSAGES.APPLICANT_EDIT])

    def test_unchanged_submission_only_sends_transition(self):
        submission = ApplicationSubmissionFactory(user=self.user, status="more_info")
        data = prepare_form_data(submission)
        for field_id in submission.file_field_ids:
            # Uploading a file is a change, leave the existing ones in place.
            data.pop(field_id, None)
        # Store the data as the form cleans it, so the next submit is identical.
        self.post_page(submission, {"submit": True, **data}, "edit")
        ApplicationSubmission.objects.filter(pk=submission.pk).update(
            status="more_info"
        )
        submission = self.refresh(submission)
        before = submission.form_data
        revisions = submission.revisions.count()

        sent = self.submit_edit(submission, data)

        submission = self.refresh(submission)
        self.assertEqual(submission.form_data, before)
        self.assertEqual(submission.revisions.count(), revisions)
        self.assertEqual(submission.status, INITIAL_STATE)
        self.assertEqual(sent, [MESSAGES.TRANSITION])

    def test_proposal_only_sends_proposal_submitted(self):
        submission = InvitedToProposalFactory(user=self.user, draft=True)

        data = prepare_form_data(submission, title="New title")
        sent = self.submit_edit(submission, data)

        self.assertEqual(self.refresh(submission).status, "proposal_discussion")
        self.assertEqual(sent, [MESSAGES.PROPOSAL_SUBMITTED])

    def test_draft_only_sends_new_submission(self):
        submission = ApplicationSubmissionFactory(user=self.user, status=DRAFT_STATE)

        data = prepare_form_data(submission, title="New title")
        sent = self.submit_edit(submission, data)

        self.assertEqual(self.refresh(submission).status, INITIAL_STATE)
        self.assertEqual(sent, [MESSAGES.NEW_SUBMISSION])


class TestRevisionCompare(BaseSubmissionViewTestCase):
    base_view_name = "revisions:compare"
    user_factory = StaffFactory

    def get_kwargs(self, instance):
        return {
            "submission_pk": instance.pk,
            "to": instance.live_revision.id,
            "from": instance.revisions.last().id,
        }

    def test_renders_with_all_the_diffs(self):
        submission = ApplicationSubmissionFactory()
        new_data = ApplicationSubmissionFactory(
            round=submission.round, form_fields=submission.form_fields
        ).form_data

        submission.form_data = new_data

        submission.create_revision()

        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)


class TestRevisionList(BaseSubmissionViewTestCase):
    base_view_name = "revisions:list"
    user_factory = StaffFactory

    def get_kwargs(self, instance):
        return {"submission_pk": instance.pk}

    def test_list_doesnt_include_draft(self):
        submission = ApplicationSubmissionFactory()
        draft_revision = ApplicationRevisionFactory(submission=submission)
        submission.draft_revision = draft_revision
        submission.save()

        response = self.get_page(submission)

        self.assertNotIn(draft_revision, response.context["object_list"])

    def test_get_in_correct_order(self):
        submission = ApplicationSubmissionFactory()

        revision = ApplicationRevisionFactory(submission=submission)
        ApplicationRevision.objects.filter(id=revision.id).update(
            timestamp=timezone.now() - timedelta(days=1)
        )

        revision_older = ApplicationRevisionFactory(submission=submission)
        ApplicationRevision.objects.filter(id=revision_older.id).update(
            timestamp=timezone.now() - timedelta(days=2)
        )

        response = self.get_page(submission)

        self.assertSequenceEqual(
            response.context["object_list"],
            [submission.live_revision, revision, revision_older],
        )


class TestStaffSealedView(BaseSubmissionViewTestCase):
    user_factory = StaffFactory

    def test_redirected_to_sealed(self):
        submission = SealedSubmissionFactory()
        response = self.get_page(submission)
        url = self.url_from_pattern(
            "funds:submissions:sealed", kwargs={"pk": submission.id}
        )
        self.assertRedirects(response, url)

    def test_cant_post_to_sealed(self):
        submission = SealedSubmissionFactory()
        response = self.post_page(submission, {"some": "data"}, "sealed")
        # Because of the redirect chain the url returned is not absolute
        url = self.url_from_pattern(
            "funds:submissions:sealed", kwargs={"pk": submission.id}, absolute=False
        )
        self.assertRedirects(response, url)

    def test_non_sealed_redirected_away(self):
        submission = ApplicationSubmissionFactory()
        response = self.get_page(submission, "sealed")
        url = self.url_from_pattern(
            "funds:submissions:detail", kwargs={"pk": submission.id}
        )
        self.assertRedirects(response, url)


class TestSuperUserSealedView(BaseSubmissionViewTestCase):
    user_factory = SuperUserFactory

    def test_can_post_to_sealed(self):
        submission = SealedSubmissionFactory()
        response = self.post_page(submission, {}, "sealed")
        url = self.url_from_pattern(
            "funds:submissions:detail", kwargs={"pk": submission.id}
        )
        self.assertRedirects(response, url)

    def test_peeking_is_logged(self):
        submission = SealedSubmissionFactory()
        self.post_page(submission, {}, "sealed")

        self.assertTrue("peeked" in self.client.session)
        self.assertTrue(str(submission.id) in self.client.session["peeked"])
        self.assertEqual(Activity.objects.count(), 1)
        self.assertTrue("sealed" in Activity.objects.first().message)

    def test_not_asked_again(self):
        submission = SealedSubmissionFactory()

        self.post_page(submission, {}, "sealed")

        # Now request the page again
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)

    def test_can_view_multiple_sealed(self):
        sealed_round = SealedRoundFactory()
        first, second = SealedSubmissionFactory.create_batch(2, round=sealed_round)

        self.post_page(first, {}, "sealed")
        self.post_page(second, {}, "sealed")

        self.assertTrue("peeked" in self.client.session)
        self.assertTrue(str(first.id) in self.client.session["peeked"])
        self.assertTrue(str(second.id) in self.client.session["peeked"])


class TestSuperUserSubmissionView(BaseSubmissionViewTestCase):
    user_factory = SuperUserFactory
    submission = None

    def setUp(self):
        self.submission = ApplicationSubmissionFactory()
        super().setUp()

    def __setUp__(self):
        self.refresh(self.submission)

    def test_can_screen_submission(self):
        ScreeningStatus.objects.all().delete()
        screening_outcome1 = ScreeningStatusFactory()
        screening_outcome1.yes = True
        screening_outcome1.save()
        screening_outcome2 = ScreeningStatusFactory()
        screening_outcome2.yes = True
        screening_outcome2.default = True
        screening_outcome2.save()
        self.submission.screening_statuses.clear()
        self.submission.screening_statuses.add(screening_outcome2)
        url = reverse(
            "funds:submissions:partial-screening-card",
            kwargs={"pk": self.submission.pk},
        )
        self.client.post(
            url,
            data={"action": screening_outcome1.id},
            secure=True,
            follow=True,
        )
        assert self.submission.get_current_screening_status() == screening_outcome1

    def test_can_screen_applications_in_final_status(self):
        """
        Now that the submission has been rejected (final determination),
        we can still screen it because we are super user
        """
        submission = ApplicationSubmissionFactory(rejected=True)
        ScreeningStatus.objects.all().delete()
        screening_outcome1 = ScreeningStatusFactory()
        screening_outcome1.yes = True
        screening_outcome1.save()
        screening_outcome2 = ScreeningStatusFactory()
        screening_outcome2.yes = False
        screening_outcome2.default = True
        screening_outcome2.save()
        submission.screening_statuses.add(screening_outcome2)
        url = reverse(
            "funds:submissions:partial-screening-card",
            kwargs={"pk": self.submission.pk},
        )
        response = self.client.post(
            url,
            data={"action": screening_outcome1.id},
            secure=True,
            follow=True,
        )
        assert response.status_code == 200
        assert self.submission.get_current_screening_status() == screening_outcome1

        # Check that an activity was created that should only be viewable internally
        activity = Activity.objects.filter(
            message__icontains="Screening decision"
        ).first()
        assert activity
        self.assertEqual(activity.visibility, TEAM)


class TestSubmissionEditPlaceholderFile(TestCase):
    def test_empty_entries_in_list_are_skipped(self):
        # Older form_data can have e.g. null in lists, deserialised as [].
        stream_file = StreamFieldFile(
            None, None, None, name="submission/1/field/a.pdf", filename="a.pdf"
        )
        placeholders = BaseSubmissionEditView().get_placeholder_file([stream_file, []])
        self.assertEqual([p.file_id for p in placeholders], [stream_file.name])


class BaseSubmissionFileViewTestCase(BaseViewTestCase):
    url_name = "funds:submissions:{}"
    base_view_name = "serve_private_media"

    def get_kwargs(self, instance):
        document_fields = list(instance.file_field_ids)
        field_id = document_fields[0]
        document = instance.data(field_id)
        return {
            "pk": instance.pk,
            "field_id": field_id,
            "file_name": document.basename,
        }


class TestStaffSubmissionFileView(BaseSubmissionFileViewTestCase):
    user_factory = StaffFactory

    def test_staff_can_access(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [])


class TestUserSubmissionFileView(BaseSubmissionFileViewTestCase):
    user_factory = ApplicantFactory

    def test_owner_can_access(self):
        submission = ApplicationSubmissionFactory(user=self.user, with_files=True)
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [])

    def test_user_can_not_access(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.redirect_chain, [])


class TestAnonSubmissionFileView(BaseSubmissionFileViewTestCase):
    user_factory = AnonymousUser

    def test_anonymous_can_not_access(self):
        submission = ApplicationSubmissionFactory(with_files=True)
        response = self.get_page(submission)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.redirect_chain), 1)
        for path, _ in response.redirect_chain:
            self.assertIn(reverse(settings.LOGIN_URL), path)


class BaseProjectDeleteTestCase(BaseViewTestCase):
    url_name = "funds:submissions:reminders:{}"
    base_view_name = "delete"

    def get_kwargs(self, instance):
        return {"pk": instance.id, "submission_pk": instance.submission.id}


class TestStaffReminderDeleteView(BaseProjectDeleteTestCase):
    user_factory = StaffFactory

    def test_confirm_message(self):
        reminder = ReminderFactory()
        response = self.get_page(reminder)
        self.assertContains(response, "Are you sure you want to delete")
        self.assertEqual(response.status_code, 200)


class TestUserReminderDeleteView(BaseProjectDeleteTestCase):
    user_factory = ApplicantFactory

    def test_doesnt_has_access(self):
        reminder = ReminderFactory()
        response = self.get_page(reminder)
        self.assertEqual(response.status_code, 403)


class TestReviewerLeaderboard(TestCase):
    def test_non_staff_cannot_access_reviewer_leaderboard(self):
        for factory in [ApplicantFactory, CommunityReviewerFactory, ReviewerFactory]:
            with self.subTest(role=factory.__name__):
                self.client.force_login(factory())
                response = self.client.get(
                    "/apply/submissions/reviews/", follow=True, secure=True
                )
                self.assertEqual(response.status_code, 403)

    def test_staff_can_access_leaderboard(self):
        self.client.force_login(StaffFactory())
        response = self.client.get(
            "/apply/submissions/reviews/", follow=True, secure=True
        )
        self.assertEqual(response.status_code, 200)


class TestSubmissionsAll(TestCase):
    def test_relevance_sort_with_filter_only_query(self):
        staff = StaffFactory()
        ApplicationSubmissionFactory(lead=staff)
        self.client.force_login(staff)
        response = self.client.get(
            reverse("funds:submissions:list"),
            {"query": "lead:@me", "sort": "relevance-desc"},
            secure=True,
        )
        self.assertEqual(response.status_code, 200)


class TestSubmissionsAllDateSearch(TestCase):
    months = ["2022-12", "2023-01", "2023-06", "2024-01", "2024-02"]

    @classmethod
    def setUpTestData(cls):
        cls.staff = StaffFactory()
        cls.submissions = {}
        for month in cls.months:
            date = timezone.make_aware(datetime.strptime(month, "%Y-%m"))
            submission = ApplicationSubmissionFactory()
            # Set directly in the database, submit_time is set on creation.
            ApplicationSubmission.objects.filter(pk=submission.pk).update(
                submit_time=date + timedelta(days=14)
            )
            submission.activities.all().delete()
            # Only the latest activity counts as the last update.
            ActivityFactory(source=submission, timestamp=date - timedelta(days=900))
            ActivityFactory(source=submission, timestamp=date + timedelta(days=14))
            cls.submissions[submission.pk] = month

    def search(self, query):
        self.client.force_login(self.staff)
        response = self.client.get(
            reverse("funds:submissions:list"), {"query": query}, secure=True
        )
        self.assertEqual(response.status_code, 200)
        return response.context

    def test_finds_submissions(self):
        cases = {
            "2023-06-15": ["2023-06"],
            ">2023-06-15": ["2024-01", "2024-02"],
            "2023-06": ["2023-06"],
            ">2023-01": ["2023-06", "2024-01", "2024-02"],
            ">=2023-01": ["2023-01", "2023-06", "2024-01", "2024-02"],
            "<2023-06": ["2022-12", "2023-01"],
            "<=2023-06": ["2022-12", "2023-01", "2023-06"],
            "2023": ["2023-01", "2023-06"],
            ">2023": ["2024-01", "2024-02"],
            "<=2023": ["2022-12", "2023-01", "2023-06"],
            "hello": [],
            "2023-13": [],
            "0000": [],
        }
        for name in ("submitted", "updated"):
            for value, expected in cases.items():
                with self.subTest(query=f"{name}:{value}"):
                    context = self.search(f"{name}:{value}")
                    found = [self.submissions[pk] for pk in context["submission_ids"]]
                    self.assertEqual(sorted(found), expected)
                    self.assertEqual(
                        [status["count"] for status in context["status_counts"]],
                        [len(expected)] if expected else [],
                    )

    def test_date_picker_value(self):
        cases = {
            "{0}:>=2023-01-05 {0}:<=2023-06-20": "2023-01-05/2023-06-20",
            "{0}:>=2023-01-05 {0}:<=2023": "",
            "{0}:2023-01": "",
            "{0}:2023": "",
            "{0}:hello": "",
        }
        for name in ("submitted", "updated"):
            for query, expected in cases.items():
                with self.subTest(query=query.format(name)):
                    context = self.search(query.format(name))
                    self.assertEqual(context[f"selected_{name}_date"], expected)


class TestUpdateReviewersMixin(BaseSubmissionViewTestCase):
    user_factory = StaffFactory

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.staff = StaffFactory.create_batch(4)
        cls.reviewers = ReviewerFactory.create_batch(4)
        cls.roles = ReviewerRoleFactory.create_batch(2)

    def post_form(self, submission, reviewer_roles=None, reviewers=None):
        if reviewer_roles is None:
            reviewer_roles = []
        if reviewers is None:
            reviewers = []
        data = {
            "reviewer_form": "",
            "reviewer_reviewers": [r.id for r in reviewers],
        }
        data.update(
            **{
                f"role_reviewer_{str(role.id)}": reviewer.id
                for role, reviewer in zip(self.roles, reviewer_roles, strict=False)
            }
        )
        return self.post_page(submission, data, view_name="reviewers_update")

    def test_submission_transition_all_reviewer_roles_not_assigned(self):
        submission = ApplicationSubmissionFactory(lead=self.user, status=INITIAL_STATE)
        self.post_form(submission, reviewer_roles=[self.staff[0]])
        submission = ApplicationSubmission.objects.get(id=submission.id)

        # Submission state shouldn't change when all_reviewer_roles_not_assigned
        self.assertEqual(submission.status, INITIAL_STATE)

    def test_submission_transition_to_internal_review(self):
        submission = ApplicationSubmissionFactory(lead=self.user, status=INITIAL_STATE)
        self.post_form(submission, reviewer_roles=[self.staff[0], self.staff[1]])
        submission = ApplicationSubmission.objects.get(id=submission.id)

        # Automatically transition the application to "Internal review".
        self.assertEqual(
            submission.status, submission.workflow.stepped_phases[2][0].name
        )

    def test_submission_transition_to_proposal_internal_review(self):
        submission = ApplicationSubmissionFactory(
            lead=self.user, status="proposal_discussion", workflow_stages=2
        )
        self.post_form(submission, reviewer_roles=[self.staff[0], self.staff[1]])
        submission = ApplicationSubmission.objects.get(id=submission.id)

        # Automatically transition the application to "Internal review".
        self.assertEqual(submission.status, "proposal_internal_review")


class TestSubmissionExportStatus(BaseViewTestCase):
    user_factory = StaffFactory

    def get_start_export_url(self, **extra):
        response = self.client.get(
            reverse("apply:submissions:submission-export-status"),
            secure=True,
            follow=True,
            **extra,
        )
        self.assertEqual(response.status_code, 200)
        return response.context["start_export_url"]

    def test_keeps_query_from_current_url(self):
        url = self.get_start_export_url(
            headers={"Hx-Current-Url": "https://testserver/list/?query=test"}
        )
        self.assertEqual(url, "https://testserver/list/?query=test&format=csv")

    def test_without_current_url_header(self):
        self.assertEqual(self.get_start_export_url(), "?format=csv")


class TestPartialReviewsCardVisibility(TestCase):
    def setUp(self):
        self.submission = ApplicationSubmissionFactory(
            status="com_community_review",
            workflow_name=RequestCommunity.admin_name,
        )
        self.community_reviewer = CommunityReviewerFactory(
            full_name="Community Own-Reviewer"
        )
        ReviewFactory(
            submission=self.submission,
            author__reviewer=self.community_reviewer,
            visibility_reviewer=True,
        )
        ReviewFactory(
            submission=self.submission,
            author__reviewer=ReviewerFactory(full_name="Visible Shared-Reviewer"),
            visibility_reviewer=True,
        )
        ReviewFactory(
            submission=self.submission,
            author__reviewer=ReviewerFactory(full_name="Hidden Private-Reviewer"),
            visibility_private=True,
        )
        self.url = reverse(
            "funds:submissions:partial-reviews-card", args=[self.submission.id]
        )

    def test_community_reviewer_does_not_see_private_reviews(self):
        self.client.force_login(self.community_reviewer)
        response = self.client.get(self.url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Community Own-Reviewer")
        self.assertContains(response, "Visible Shared-Reviewer")
        self.assertNotContains(response, "Hidden Private-Reviewer")

    @override_settings(REVIEW_OTHERS_VISIBLE="always")
    def test_finance_reviewer_does_not_see_private_reviews(self):
        finance = FinanceFactory()
        finance.groups.add(GroupFactory(name=REVIEWER_GROUP_NAME))
        self.client.force_login(finance)
        response = self.client.get(self.url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Visible Shared-Reviewer")
        self.assertNotContains(response, "Hidden Private-Reviewer")


class TestPartialReviewsCardApplicant(TestCase):
    def test_applicant_gets_nothing(self):
        applicant = ApplicantFactory()
        submission = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2, user=applicant
        )
        self.client.force_login(applicant)
        response = self.client.get(
            reverse("funds:submissions:partial-reviews-card", args=[submission.id]),
            secure=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")


class TestPartialReviewsDecisions(TestCase):
    def setUp(self):
        self.reviewer = ReviewerFactory()
        self.submission = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2, reviewers=[self.reviewer]
        )

    def get(self, *submissions):
        ids = ",".join(str(s.id) for s in submissions)
        return self.client.get(
            reverse("funds:submissions:partial-reviews-decisions") + f"?ids={ids}",
            secure=True,
        )

    def test_reviewer_settings_limit_submissions(self):
        reviewer_settings, _ = ReviewerSettings.objects.get_or_create(
            site_id=ApplySiteFactory().id
        )
        reviewer_settings.use_settings = True
        reviewer_settings.assigned = True
        reviewer_settings.save()
        not_assigned = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2
        )
        self.client.force_login(self.reviewer)
        response = self.get(self.submission, not_assigned)
        self.assertContains(response, f'id="r{self.submission.id}"')
        self.assertNotContains(response, f'id="r{not_assigned.id}"')

    def test_private_review_not_in_reviewer_recommendation(self):
        ReviewFactory(
            submission=self.submission, visibility_private=True, recommendation_yes=True
        )
        self.client.force_login(self.reviewer)
        self.assertNotContains(self.get(self.submission), "recommendation: Yes")
        self.client.force_login(StaffFactory())
        self.assertContains(self.get(self.submission), "recommendation: Yes")

    @override_settings(REVIEW_OTHERS_VISIBLE="always")
    def test_private_review_not_in_finance_reviewer_recommendation(self):
        ReviewFactory(
            submission=self.submission, visibility_private=True, recommendation_yes=True
        )
        finance = FinanceFactory()
        finance.groups.add(GroupFactory(name=REVIEWER_GROUP_NAME))
        self.client.force_login(finance)
        response = self.get(self.submission)
        self.assertContains(response, f'id="r{self.submission.id}"')
        self.assertNotContains(response, "recommendation: Yes")

    def test_shared_review_in_reviewer_recommendation(self):
        ReviewFactory(
            submission=self.submission,
            visibility_reviewer=True,
            recommendation=YES,
        )
        self.client.force_login(self.reviewer)
        self.assertContains(self.get(self.submission), "recommendation: Yes")

    def test_nothing_shown_for_own_submissions(self):
        applied = ApplicationSubmissionFactory(user=self.reviewer)
        co_applied = CoApplicantFactory(user=self.reviewer).submission
        for submission in (applied, co_applied):
            ReviewFactory(
                submission=submission, visibility_reviewer=True, recommendation=YES
            )
        self.client.force_login(self.reviewer)
        response = self.get(applied, co_applied)
        self.assertContains(response, f'id="r{applied.id}"')
        self.assertContains(response, f'id="r{co_applied.id}"')
        self.assertNotContains(response, "Submitted Count")
        self.assertNotContains(response, "recommendation: Yes")
        # Other submissions in the same list are not affected.
        self.assertContains(self.get(applied, self.submission), "Submitted Count")


@override_settings(HIDE_STAFF_IDENTITY=True)
class TestReviewsCardOpinionAuthor(TestCase):
    def test_hidden_from_reviewers(self):
        submission = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2
        )
        ReviewOpinionFactory(
            review=ReviewFactory(
                submission=submission,
                author__reviewer=ReviewerFactory(),
                visibility_reviewer=True,
            ),
            author__reviewer=StaffFactory(full_name="Staff Opinion-Giver"),
            opinion_agree=True,
        )
        url = reverse("funds:submissions:partial-reviews-card", args=[submission.id])
        self.client.force_login(ReviewerFactory())
        response = self.client.get(url, secure=True)
        self.assertContains(response, "Agree")
        self.assertNotContains(response, "Staff Opinion-Giver")
        self.client.force_login(StaffFactory())
        response = self.client.get(url, secure=True)
        self.assertContains(response, "Staff Opinion-Giver")


@override_settings(REVIEW_OTHERS_VISIBLE="after_own_review")
class TestReviewsCardHiddenUntilOwnReview(TestCase):
    def setUp(self):
        self.submission = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2
        )
        self.reviewer = ReviewerFactory()
        AssignedReviewersFactory(submission=self.submission, reviewer=self.reviewer)
        ReviewFactory(
            submission=self.submission,
            author__reviewer=ReviewerFactory(full_name="Other Shared-Reviewer"),
            visibility_reviewer=True,
        )
        self.card_url = reverse(
            "funds:submissions:partial-reviews-card", args=[self.submission.id]
        )
        self.detail_url = self.submission.get_absolute_url()
        self.client.force_login(self.reviewer)

    def test_card_not_loaded_without_own_review(self):
        response = self.client.get(self.detail_url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.card_url)
        response = self.client.get(self.card_url, secure=True)
        self.assertEqual(response.content, b"")

    def test_card_shown_with_own_review(self):
        ReviewFactory(submission=self.submission, author__reviewer=self.reviewer)
        response = self.client.get(self.detail_url, secure=True)
        self.assertContains(response, self.card_url)
        response = self.client.get(self.card_url, secure=True)
        self.assertContains(response, "Other Shared-Reviewer")

    def test_community_card_not_loaded_without_own_review(self):
        submission = ApplicationSubmissionFactory(
            status="com_community_review",
            workflow_name=RequestCommunity.admin_name,
        )
        self.client.force_login(CommunityReviewerFactory())
        response = self.client.get(submission.get_absolute_url(), secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response,
            reverse("funds:submissions:partial-reviews-card", args=[submission.id]),
        )


@override_settings(REVIEW_OTHERS_VISIBLE="after_own_review")
class TestPartialReviewsDecisionsHiddenUntilOwnReview(TestCase):
    def setUp(self):
        self.submission = ApplicationSubmissionFactory()
        self.url = (
            reverse("funds:submissions:partial-reviews-decisions")
            + f"?ids={self.submission.id}"
        )

    def test_reviewer_gets_nothing(self):
        self.client.force_login(ReviewerFactory())
        response = self.client.get(self.url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")

    def test_staff_with_reviewer_role_gets_reviews(self):
        user = StaffFactory()
        user.groups.add(GroupFactory(name=REVIEWER_GROUP_NAME))
        self.client.force_login(user)
        response = self.client.get(self.url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.content.strip(), b"")


@override_settings(REVIEW_OTHERS_VISIBLE="never")
class TestReviewsCardOthersNeverVisible(TestCase):
    def setUp(self):
        self.submission = ApplicationSubmissionFactory(
            status="external_review", workflow_stages=2
        )
        self.reviewer = ReviewerFactory(full_name="Own Card-Reviewer")
        AssignedReviewersFactory(submission=self.submission, reviewer=self.reviewer)
        ReviewFactory(
            submission=self.submission,
            author__reviewer=ReviewerFactory(full_name="Other Shared-Reviewer"),
            visibility_reviewer=True,
        )
        self.card_url = reverse(
            "funds:submissions:partial-reviews-card", args=[self.submission.id]
        )
        self.detail_url = self.submission.get_absolute_url()
        self.client.force_login(self.reviewer)

    def test_card_only_lists_own_review(self):
        ReviewFactory(submission=self.submission, author__reviewer=self.reviewer)
        response = self.client.get(self.detail_url, secure=True)
        self.assertContains(response, self.card_url)
        response = self.client.get(self.card_url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Own Card-Reviewer")
        self.assertNotContains(response, "Other Shared-Reviewer")
        self.assertNotContains(response, "No public reviews yet")

    def test_staff_sees_all_reviews(self):
        self.client.force_login(StaffFactory())
        response = self.client.get(self.card_url, secure=True)
        self.assertContains(response, "Other Shared-Reviewer")


class TestCoApplicantInviteAccept(TestCase):
    def setUp(self):
        GroupFactory(name=APPLICANT_GROUP_NAME)

    def make_invite(self, email):
        invite = CoApplicantInviteFactory(
            invited_user_email=email, status=CoApplicantInviteStatus.PENDING
        )
        url = reverse(
            "apply:submissions:accept_coapplicant_invite",
            kwargs=CoApplicantInviteTokenGenerator().make_url_kwargs(invite),
        )
        return invite, url

    def accept(self, url):
        return self.client.post(url, {"action": "accept"}, secure=True)

    def test_attaches_existing_account_in_other_case(self):
        user = ApplicantFactory(email="bob@example.com")
        invite, url = self.make_invite("Bob@Example.com")
        self.accept(url)
        invite.refresh_from_db()
        self.assertEqual(invite.status, CoApplicantInviteStatus.ACCEPTED)
        self.assertEqual(invite.co_applicant.user, user)

    def test_refused_when_several_accounts_match(self):
        ApplicantFactory(email="Bob@example.com")
        ApplicantFactory(email="bob@example.com")
        invite, url = self.make_invite("BOB@example.com")
        user_count = User.objects.count()

        self.assertContains(
            self.client.get(url, secure=True), "Multiple accounts found"
        )
        self.assertContains(self.accept(url), "Multiple accounts found")
        invite.refresh_from_db()
        self.assertEqual(invite.status, CoApplicantInviteStatus.PENDING)
        self.assertEqual(User.objects.count(), user_count)
        self.assertNotIn(SESSION_KEY, self.client.session)
