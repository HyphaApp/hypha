import json
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import models
from django.http import HttpRequest, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods
from django_htmx.http import HttpResponseClientRedirect, HttpResponseClientRefresh
from wagtail.models import Page

from hypha.apply.activity.messaging import MESSAGES, messenger
from hypha.apply.categories.models import Option
from hypha.apply.determinations.utils import (
    has_final_determination,
    outcome_from_actions,
)
from hypha.apply.funds.tasks import generate_submission_csv
from hypha.apply.funds.views.partials import submission_export_download
from hypha.apply.funds.workflows import (
    DETERMINATION_OUTCOMES,
    PHASES,
    get_action_mapping,
    review_statuses,
)
from hypha.apply.search import constants as search_constants
from hypha.apply.search.filters import apply_date_filter
from hypha.apply.search.query_parser import filter_non_digits, parse_search_query
from hypha.apply.users.decorators import (
    is_apply_staff,
    is_apply_staff_or_reviewer_required,
)

from .. import permissions, services
from ..models import (
    ApplicationSubmission,
    ReviewerSettings,
    Round,
)
from ..tables import (
    SubmissionFilter,
    get_screening_statuses,
)
from ..utils import check_submissions_same_determination_form, get_export_polling_time

User = get_user_model()


def screening_decision_context(request, selected_screening_statuses: list) -> dict:
    screening_options = [
        {
            "slug": "null",
            "title": _("No screening"),
            "selected": "null" in selected_screening_statuses,
        },
    ] + [
        {
            "slug": str(item.id),
            "title": item.title,
            "selected": str(item.id) in selected_screening_statuses,
        }
        for item in get_screening_statuses(request)
    ]

    selected_screening_statuses_objects = filter(
        lambda x: x["selected"] is True, screening_options
    )
    return {
        "selected_screening_statuses_objects": selected_screening_statuses_objects,
        "screening_options": screening_options,
    }


@login_required
@user_passes_test(is_apply_staff_or_reviewer_required)
def submissions_all(
    request: HttpRequest, template_name="submissions/all.html"
) -> HttpResponse:
    search_query = request.GET.get("query") or ""
    parsed_query = parse_search_query(search_query)
    search_term, search_filters = parsed_query["text"], parsed_query["filters"]

    show_archived = request.GET.get("archived", False) == "on"
    show_drafts = request.GET.get("drafts", False) == "on"
    selected_funds = filter_non_digits(request.GET.getlist("fund", []))
    selected_rounds = filter_non_digits(request.GET.getlist("round", []))
    selected_leads = filter_non_digits(request.GET.getlist("lead", []))
    selected_applicants = filter_non_digits(request.GET.getlist("applicants", []))
    selected_statuses = request.GET.getlist("status")
    selected_screening_statuses = filter_non_digits(
        request.GET.getlist("screening_statuses", [])
    )
    selected_reviewers = filter_non_digits(request.GET.getlist("reviewers", []))
    # Tags are only for staff.
    if request.user.is_apply_staff:
        selected_meta_terms = filter_non_digits(request.GET.getlist("meta_terms", []))
    else:
        selected_meta_terms = []
    selected_category_options = filter_non_digits(
        request.GET.getlist("category_options", [])
    )
    selected_sort = request.GET.get("sort")
    page = request.GET.get("page", 1)
    selected_updated_date = ""
    selected_submitted_date = ""

    can_view_archives = permissions.can_view_archived_submissions(request.user)
    can_access_drafts = permissions.can_access_drafts(request.user)

    selected_fund_objects: list = (
        Page.objects.filter(id__in=selected_funds) if selected_funds else []
    )
    selected_round_objects: list = (
        Round.objects.filter(id__in=selected_rounds) if selected_rounds else []
    )

    if request.htmx and not request.htmx.boosted:
        base_template = "includes/_partial-main.html"
    else:
        base_template = "base-apply.html"

    start = time.time()

    if can_view_archives and show_archived:
        qs = ApplicationSubmission.objects.include_archive()
    else:
        qs = ApplicationSubmission.objects.current()

    # By default, reviewers can see all submissions. This can be configured in Wagtail Admin > Apply > Reviewer Settings
    if request.user.is_reviewer:
        reviewer_settings = ReviewerSettings.for_request(request)
        if reviewer_settings.use_settings:
            qs = qs.for_reviewer_settings(request.user, reviewer_settings)

    if not can_access_drafts or not show_drafts:
        qs = qs.exclude_draft()

    if submitted := search_filters.get(search_constants.SUBMITTED):
        qs, selected_submitted_date = apply_date_filter(
            qs=qs, field="submit_time", values=submitted
        )

    if updated := search_filters.get(search_constants.UPDATED):
        qs, selected_updated_date = apply_date_filter(
            qs=qs.with_latest_update(),
            field="last_update",
            values=updated,
        )

    if flagged := search_filters.get("flagged"):
        if "@me" in flagged:
            qs = qs.flagged_by(request.user)
        if "@staff" in flagged:
            qs = qs.flagged_staff()

    if lead := search_filters.get(search_constants.LEAD):
        if "@me" in lead:
            qs = qs.filter(lead=request.user).active().current()

    if applicant := search_filters.get(search_constants.APPLICANT):
        qs = qs.filter(user__in=applicant)

    if reviewer := search_filters.get(search_constants.REVIEWER):
        if "@me" in reviewer:
            qs = qs.in_review_for(request.user)

    if reviewed_by := search_filters.get("reviewed-by"):
        if "@me" in reviewed_by:
            qs = qs.reviewed_by(request.user)

    if filter_id := search_filters.get(search_constants.ID):
        qs = qs.filter(id__in=filter_id)

    if filter_is := search_filters.get(search_constants.IS):
        if search_constants.ARCHIVED in filter_is:
            qs = qs.filter(is_archive=True)
        if (
            search_constants.ACTIVE in filter_is or "open" in filter_is
        ):  # Open included for legacy link support, active used to be `open`
            qs = qs.active().current()

    if search_term:
        qs = qs.search(search_term)

    filter_extras = {
        "exclude": settings.SUBMISSIONS_TABLE_EXCLUDED_FIELDS,
    }

    if selected_funds:
        qs = qs.filter(page__in=selected_funds)

    if selected_applicants:
        qs = qs.filter(user__in=selected_applicants)

    status_count_raw: dict = {}
    # year_counts_raw = {}
    # month_counts_raw = {}

    # Status Filter Options
    STATUS_MAP = dict(PHASES)
    for row in qs.order_by().values("status").annotate(n=models.Count("status")):
        phase = STATUS_MAP[row["status"]]
        display_name = phase.display_name
        try:
            count = status_count_raw[display_name]["count"]
        except KeyError:
            count = 0
        status_count_raw[display_name] = {
            "count": count + row["n"],
            "title": display_name,
            "bg_color": phase.bg_color,
            "slug": phase.display_slug,
            "selected": phase.display_slug in selected_statuses,
        }

    status_counts = sorted(
        status_count_raw.values(),
        key=lambda t: (t["selected"], t["count"]),
        reverse=True,
    )

    filter_kwargs = {**request.GET, **filter_extras}
    if not request.user.is_apply_staff:
        filter_kwargs.pop("meta_terms", None)
    filters = SubmissionFilter(filter_kwargs, queryset=qs)
    is_filtered = any(
        [
            selected_fund_objects,
            selected_statuses,
            selected_round_objects,
            selected_leads,
            selected_applicants,
            selected_reviewers,
            selected_meta_terms,
            selected_category_options,
            selected_screening_statuses,
            selected_sort,
            search_query,
            request.GET.get("archived"),
            request.GET.get("drafts"),
        ]
    )

    qs = filters.qs.for_table(request.user).prefetch_related("meta_terms")

    sort_options_raw = {
        "submitted-desc": ("-submit_time", _("Newest")),
        "submitted-asc": ("submit_time", _("Oldest")),
        "comments-desc": ("-comment_count", _("Most Commented")),
        "comments-asc": ("comment_count", _("Least Commented")),
        "updated-desc": ("-last_update", _("Recently Updated")),
        "updated-asc": ("last_update", _("Least Recently Updated")),
        "relevance-desc": ("-rank", _("Best Match")),
    }

    sort_options = [
        {"name": v[1], "param": k, "selected": selected_sort == k}
        for k, v in sort_options_raw.items()
    ]

    if selected_sort and selected_sort in sort_options_raw.keys():
        if not search_term and selected_sort == "relevance-desc":
            qs = qs.order_by("-submit_time")
        else:
            qs = qs.order_by(sort_options_raw[selected_sort][0])
    elif selected_sort in ["title-asc", "title-desc"]:
        qs = qs.order_by(f"{'-' if selected_sort == 'title-desc' else ''}title")
    elif search_term:
        qs = qs.order_by("-rank")
    else:
        qs = qs.order_by("-submit_time")

    end = time.time()

    page = Paginator(qs, per_page=60, orphans=20).page(page)

    # Pair the category ID with it's respective label
    selected_category_options = Option.objects.filter(
        pk__in=selected_category_options
    ).values("id", "value")

    if request.GET.get("format") == "csv" and permissions.can_export_submissions(
        request.user
    ):
        qs_ids = list(qs.values_list("id", flat=True))
        generate_submission_csv.delay(
            qs_ids, request.user.id, request.build_absolute_uri("/")
        )

        if not settings.CELERY_TASK_ALWAYS_EAGER:
            response = render(
                request,
                "submissions/partials/export-submission-button.html",
                {
                    "generating": True,
                    "poll_time": get_export_polling_time(len(qs_ids)),
                },
            )
            response["HX-Trigger"] = json.dumps(
                {"showMessage": _("Started CSV generation.")}
            )
            return response
        else:
            return submission_export_download(request)

    ctx = {
        "base_template": base_template,
        "search_query": search_query,
        "filters": filters,
        "page": page,
        "submissions": page.object_list,
        "submission_ids": [x.id for x in page.object_list],
        "show_archived": show_archived,
        "show_drafts": show_drafts,
        "selected_funds": selected_funds,
        "selected_fund_objects": selected_fund_objects,
        "selected_rounds": selected_rounds,
        "selected_round_objects": selected_round_objects,
        "selected_leads": selected_leads,
        "selected_applicants": selected_applicants,
        "selected_reviewers": selected_reviewers,
        "selected_meta_terms": selected_meta_terms,
        "selected_category_options": selected_category_options,
        "selected_updated_date": selected_updated_date,
        "selected_submitted_date": selected_submitted_date,
        "status_counts": status_counts,
        "sort_options": sort_options,
        "selected_sort": selected_sort,
        "selected_statuses": selected_statuses,
        "is_filtered": is_filtered,
        "duration": end - start,
        "can_view_archive": can_view_archives,
        "can_access_drafts": can_access_drafts,
        "can_bulk_archive": permissions.can_bulk_archive_submissions(request.user),
        "can_bulk_delete": permissions.can_bulk_delete_submissions(request.user),
        "can_bulk_anonymize": permissions.can_bulk_delete_submissions(request.user),
        "can_export_submissions": permissions.can_export_submissions(request.user),
        "enable_selection": permissions.can_bulk_update_submissions(request.user),
        "search_translate_map": search_constants.CONSTANTS_TRANSLATE_MAP,
    } | screening_decision_context(request, selected_screening_statuses)
    return render(request, template_name, ctx)


@login_required
@require_http_methods(["GET"])
def bulk_archive_submissions_confirm(request):
    if not permissions.can_bulk_archive_submissions(request.user):
        return HttpResponseForbidden()

    submission_ids = request.GET.getlist("selectedSubmissionIds")
    return render(
        request,
        "submissions/bulk_archive_confirm.html",
        {"submission_ids": submission_ids},
    )


@login_required
@require_http_methods(["POST"])
def bulk_archive_submissions(request):
    if not permissions.can_bulk_archive_submissions(request.user):
        return HttpResponseForbidden()

    submission_ids = request.POST.getlist("selectedSubmissionIds")
    submissions = ApplicationSubmission.objects.filter(id__in=submission_ids)

    services.bulk_archive_submissions(
        submissions=submissions,
        user=request.user,
        request=request,
    )

    if request.htmx:
        return HttpResponseClientRefresh()
    return redirect(reverse("apply:submissions:list"))


@login_required
@require_http_methods(["GET"])
def bulk_delete_submissions_confirm(request):
    if not permissions.can_bulk_delete_submissions(request.user):
        return HttpResponseForbidden()

    submission_ids = request.GET.getlist("selectedSubmissionIds")
    return render(
        request,
        "submissions/bulk_delete_confirm.html",
        {"submission_ids": submission_ids},
    )


@login_required
@require_http_methods(["POST"])
def bulk_delete_submissions(request):
    if not permissions.can_bulk_delete_submissions(request.user):
        return HttpResponseForbidden()

    submission_ids = request.POST.getlist("selectedSubmissionIds")
    submissions = ApplicationSubmission.objects.filter(id__in=submission_ids)

    services.bulk_delete_submissions(
        submissions=submissions,
        user=request.user,
        request=request,
    )

    if request.htmx:
        return HttpResponseClientRefresh()
    return redirect(reverse("apply:submissions:list"))


@login_required
@require_http_methods(["GET"])
def bulk_anonymize_submissions_confirm(request):
    if not settings.SUBMISSION_ANONYMIZATION_ENABLED:
        return HttpResponseForbidden()
    if not permissions.can_bulk_delete_submissions(request.user):
        return HttpResponseForbidden()

    submission_ids = request.GET.getlist("selectedSubmissionIds")
    return render(
        request,
        "submissions/bulk_anonymize_confirm.html",
        {"submission_ids": submission_ids},
    )


@login_required
@require_http_methods(["POST"])
def bulk_anonymize_submissions(request):
    if not settings.SUBMISSION_ANONYMIZATION_ENABLED:
        return HttpResponseForbidden()
    if not permissions.can_bulk_delete_submissions(request.user):
        return HttpResponseForbidden()

    submission_ids = request.POST.getlist("selectedSubmissionIds")
    submissions = ApplicationSubmission.objects.filter(id__in=submission_ids)

    services.bulk_anonymize_submissions(
        submissions=submissions,
        user=request.user,
        request=request,
    )

    if request.htmx:
        return HttpResponseClientRefresh()
    return redirect(reverse("apply:submissions:list"))


@login_required
@user_passes_test(is_apply_staff)
@require_http_methods(["POST"])
def bulk_update_submissions_status(request: HttpRequest) -> HttpResponse:
    submission_ids = request.POST.getlist("selectedSubmissionIds")
    action = request.POST.get("action")

    transitions = get_action_mapping(workflow=None)[action]["transitions"]

    submissions = ApplicationSubmission.objects.filter(id__in=submission_ids)

    # should redirect
    excluded = []
    for submission in submissions:
        if has_final_determination(submission):
            excluded.append(submission)

    non_determine_states = set(transitions) - set(DETERMINATION_OUTCOMES.keys())
    if not any(non_determine_states):
        if excluded:
            messages.warning(
                request,
                _(
                    "A determination already exists for the following submissions and they have been excluded: {submissions}"
                ).format(
                    submissions=", ".join(
                        [submission.title_text_display for submission in excluded]
                    ),
                ),
            )

        submissions = submissions.exclude(
            id__in=[submission.id for submission in excluded]
        )
        if not check_submissions_same_determination_form(submissions):
            messages.error(
                request, _("Submissions expect different forms - please contact admin")
            )
            return HttpResponseClientRefresh()
        action = outcome_from_actions(transitions)
        return HttpResponseClientRedirect(
            reverse("apply:submissions:determinations:batch")
            + "?action="
            + action
            + "&submissions="
            + ",".join([str(submission.id) for submission in submissions]),
        )
    elif set(transitions) != non_determine_states:
        messages.error(
            request, _("Inconsistent states provided - please talk to an admin")
        )
        return HttpResponseClientRefresh()

    failed = []
    phase_changes = {}
    for submission in submissions:
        valid_actions = {
            action for action, _ in submission.get_actions_for_user(request.user)
        }
        old_phase = submission.phase
        try:
            transition = (valid_actions & set(transitions)).pop()
            submission.perform_transition(
                transition,
                request.user,
                request=request,
                notify=False,
            )
        except (PermissionDenied, KeyError):
            failed.append(submission)
        else:
            phase_changes[submission.id] = old_phase

    if failed:
        messages.warning(
            request,
            _("Failed to update: ")
            + ", ".join(str(submission) for submission in failed),
        )

    if succeeded_submissions := submissions.exclude(id__in=(s.id for s in failed)):
        base_message = _("Successfully updated status to {status}: ").format(
            status=succeeded_submissions[0].phase
        )
        submissions_text = [
            submission.title_text_display for submission in succeeded_submissions
        ]
        messages.success(request, base_message + ", ".join(submissions_text))

        messenger(
            MESSAGES.BATCH_TRANSITION,
            user=request.user,
            request=request,
            sources=succeeded_submissions,
            related=phase_changes,
        )

    if ready_for_review := filter(lambda phase: phase in review_statuses, transitions):
        messenger(
            MESSAGES.BATCH_READY_FOR_REVIEW,
            user=request.user,
            request=request,
            sources=succeeded_submissions.filter(status__in=ready_for_review),
        )

    return HttpResponseClientRefresh()
