import logging
from collections import defaultdict
from typing import List

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.utils.translation import gettext as _

from hypha.apply.activity import tasks
from hypha.apply.funds.models.co_applicants import (
    CoApplicantProjectPermission,
    CoApplicantRole,
)
from hypha.apply.projects.models.invoice import (
    APPROVED_BY_FINANCE,
    CHANGES_REQUESTED_BY_FINANCE,
    CHANGES_REQUESTED_BY_STAFF,
    DECLINED,
    PAID,
    PAYMENT_FAILED,
    RESUBMITTED,
)
from hypha.apply.projects.templatetags.project_tags import display_project_status
from hypha.apply.users.models import User
from hypha.apply.users.roles import (
    CONTRACTING_GROUP_NAME,
    FINANCE_GROUP_NAME,
    STAFF_GROUP_NAME,
)
from hypha.apply.users.tokens import CoApplicantInviteTokenGenerator
from hypha.apply.users.utils import get_user_by_email, humanize_timeout
from hypha.core.mail import (
    language,
    remove_extra_empty_lines,
)

from ..options import MESSAGES
from .base import AdapterBase
from .utils import (
    get_compliance_email,
    get_users_for_groups,
    is_ready_for_review,
    is_reviewer_update,
    is_transition,
)

logger = logging.getLogger(__name__)


class EmailAdapter(AdapterBase):
    adapter_type = "Email"
    messages = {
        MESSAGES.NEW_SUBMISSION: "messages/email/submission_confirmation.html",
        MESSAGES.DRAFT_SUBMISSION: "messages/email/submission_confirmation.html",
        MESSAGES.INVITE_COAPPLICANT: "handle_co_applicant_invite",
        MESSAGES.COMMENT: "notify_comment",
        MESSAGES.EDIT_SUBMISSION: "messages/email/submission_edit.html",
        MESSAGES.TRANSITION: "handle_transition",
        MESSAGES.BATCH_TRANSITION: "handle_batch_transition",
        MESSAGES.DETERMINATION_OUTCOME: "handle_determination",
        MESSAGES.BATCH_DETERMINATION_OUTCOME: "handle_batch_determination",
        MESSAGES.INVITED_TO_PROPOSAL: "messages/email/invited_to_proposal.html",
        MESSAGES.BATCH_READY_FOR_REVIEW: "handle_batch_ready_for_review",
        MESSAGES.READY_FOR_REVIEW: "handle_ready_for_review",
        MESSAGES.REVIEWERS_UPDATED: "handle_ready_for_review",
        MESSAGES.BATCH_REVIEWERS_UPDATED: "handle_batch_ready_for_review",
        MESSAGES.UPLOAD_CONTRACT: "messages/email/contract_uploaded.html",
        MESSAGES.SUBMIT_CONTRACT_DOCUMENTS: "messages/email/submit_contract_documents.html",
        MESSAGES.CREATED_PROJECT: "messages/email/project_created.html",
        MESSAGES.SENT_TO_COMPLIANCE: "messages/email/sent_to_compliance.html",
        MESSAGES.REQUEST_PROJECT_CHANGE: "messages/email/project_request_change.html",
        MESSAGES.ASSIGN_PAF_APPROVER: "messages/email/assign_paf_approvers.html",
        MESSAGES.APPROVE_PAF: "messages/email/paf_for_approval.html",
        MESSAGES.CREATE_INVOICE: "messages/email/invoice_created.html",
        MESSAGES.UPDATE_INVOICE: "handle_invoice_updated",
        MESSAGES.UPDATE_INVOICE_STATUS: "handle_invoice_status_updated",
        MESSAGES.APPROVE_INVOICE: "messages/email/invoice_approved.html",
        MESSAGES.SUBMIT_REPORT: "messages/email/report_submitted.html",
        MESSAGES.SKIPPED_REPORT: "messages/email/report_skipped.html",
        MESSAGES.REPORT_FREQUENCY_CHANGED: "messages/email/report_frequency.html",
        MESSAGES.REPORT_NOTIFY: "messages/email/report_notify.html",
        MESSAGES.REVIEW_REMINDER: "messages/email/ready_to_review.html",
        MESSAGES.PROJECT_TRANSITION: "handle_project_transition",
        MESSAGES.UPDATE_AUTHOR: "messages/email/author_updated.html",
        MESSAGES.COMMENT_ASSIGNED: "messages/email/comment_assigned.html",
    }

    def get_subject(self, message_type, source):
        if source and hasattr(source, "title"):
            if is_ready_for_review(message_type) or is_reviewer_update(message_type):
                subject = _(
                    "Application ready to review: {source.title_text_display}"
                ).format(source=source)
                if message_type in {
                    MESSAGES.BATCH_READY_FOR_REVIEW,
                    MESSAGES.BATCH_REVIEWERS_UPDATED,
                }:
                    subject = _("Multiple applications are now ready for your review")
            elif message_type in {MESSAGES.REVIEW_REMINDER}:
                subject = _(
                    "Reminder: Application ready to review: {source.title_text_display}"
                ).format(source=source)
            elif message_type == MESSAGES.INVITE_COAPPLICANT:
                subject = _("You are invited as a co-applicant")
            elif message_type in [
                MESSAGES.SENT_TO_COMPLIANCE,
                MESSAGES.APPROVE_PAF,
            ]:
                subject = _("Project is waiting for approval: {source.title}").format(
                    source=source
                )
            elif message_type == MESSAGES.UPLOAD_CONTRACT:
                subject = _("Contract uploaded for the project: {source.title}").format(
                    source=source
                )
            elif message_type == MESSAGES.SUBMIT_CONTRACT_DOCUMENTS:
                subject = _(
                    "Contract Documents required approval for the project: {source.title}"
                ).format(source=source)
            elif message_type == MESSAGES.PROJECT_TRANSITION:
                from hypha.apply.projects.models.project import (
                    CONTRACTING,
                    INVOICING_AND_REPORTING,
                )

                if source.status == CONTRACTING:
                    subject = _(
                        "Project is waiting for the contract: {source.title}"
                    ).format(source=source)
                elif source.status == INVOICING_AND_REPORTING:
                    subject = _(
                        "Project is ready for invoicing: {source.title}"
                    ).format(source=source)
                else:
                    subject = _(
                        "Project status has changed to {project_status}: {source.title}"
                    ).format(
                        project_status=display_project_status(source, source.user),
                        source=source,
                    )
            elif message_type == MESSAGES.REQUEST_PROJECT_CHANGE:
                subject = _("Project has been rejected, please update and resubmit")
            elif message_type == MESSAGES.ASSIGN_PAF_APPROVER:
                subject = _(
                    "Project documents are ready to be assigned for approval: {source.title}".format(
                        source=source
                    )
                )
            elif message_type == MESSAGES.COMMENT:
                subject = _(
                    "New comment on application to {ORG_LONG_NAME}: {source.title}"
                ).format(ORG_LONG_NAME=settings.ORG_LONG_NAME, source=source)
            elif message_type in {
                MESSAGES.DETERMINATION_OUTCOME,
                MESSAGES.BATCH_DETERMINATION_OUTCOME,
            }:
                subject = _(
                    "Your application to {ORG_LONG_NAME} has been reviewed: {source.title_text_display}"
                ).format(ORG_LONG_NAME=settings.ORG_LONG_NAME, source=source)
            elif message_type == MESSAGES.DRAFT_SUBMISSION:
                subject = _(
                    "Draft saved – application to {ORG_LONG_NAME}: {source.title}"
                ).format(ORG_LONG_NAME=settings.ORG_LONG_NAME, source=source)
            else:
                try:
                    subject = source.page.specific.subject or _(
                        "Your application to {ORG_LONG_NAME}: {source.title_text_display}"
                    ).format(ORG_LONG_NAME=settings.ORG_LONG_NAME, source=source)
                except AttributeError:
                    subject = _("Your {ORG_LONG_NAME} project: {source.title}").format(
                        ORG_LONG_NAME=settings.ORG_LONG_NAME, source=source
                    )
            return subject

    def extra_kwargs(self, message_type, source, sources, **kwargs):
        return {
            "subject": self.get_subject(message_type, source),
        }

    def handle_transition(self, old_phase, source, **kwargs):
        if not settings.SEND_TRANSITION_EMAIL:
            return

        from hypha.apply.funds.workflows import PHASES

        submission = source

        # Retrieve status index to see if we are going forward or backward.
        old_index = list(dict(PHASES).keys()).index(old_phase.name)
        target_index = list(dict(PHASES).keys()).index(submission.status)
        is_forward = old_index < target_index

        kwargs["old_phase"] = old_phase.public_name
        kwargs["new_phase"] = submission.phase.public_name

        if is_forward:
            return self.render_message(
                "messages/email/transition.html",
                source=submission,
                **kwargs,
            )

    def handle_co_applicant_invite(self, source, related, **kwargs):
        from hypha.apply.funds.utils import generate_invite_path

        invited_user = get_user_by_email(related.invited_user_email)
        can_accept = True
        if invited_user and (invited_user.is_org_faculty):
            can_accept = False

        accept_link = generate_invite_path(invite=related)
        return self.render_message(
            "messages/email/invite_co_applicant.html",
            source=source,
            can_accept=can_accept,
            accept_link=accept_link,
            timeout=humanize_timeout(CoApplicantInviteTokenGenerator().TIMEOUT),
            related=related,
            invited_user=invited_user,
            **kwargs,
        )

    def handle_batch_transition(self, transitions, sources, **kwargs):
        submissions = sources
        kwargs.pop("source")
        for submission in submissions:
            old_phase = transitions[submission.id]
            return self.handle_transition(
                old_phase=old_phase, source=submission, **kwargs
            )

    def handle_project_transition(self, source, **kwargs):
        from hypha.apply.projects.models.project import (
            CONTRACTING,
            INVOICING_AND_REPORTING,
        )

        if source.status == CONTRACTING:
            return self.render_message(
                "messages/email/ready_for_contracting.html",
                source=source,
                **kwargs,
            )

        if source.status == INVOICING_AND_REPORTING:
            return self.render_message(
                "messages/email/ready_for_invoicing.html",
                source=source,
                **kwargs,
            )

    def handle_invoice_status_updated(self, related, **kwargs):
        if kwargs.get("recipient") and (
            user := User.objects.get(email=kwargs["recipient"])
        ):
            if user.is_applicant:
                return self.render_message(
                    "messages/email/invoice_status_updated_applicant.html",
                    has_changes_requested=related.has_changes_requested,
                    **kwargs,
                )
            elif user.is_org_faculty:
                kwargs["source_user"] = kwargs["user"]
                kwargs["user"] = user
                return self.render_message(
                    "messages/email/invoice_status_updated_staff.html",
                    has_changes_requested=related.has_changes_requested,
                    **kwargs,
                )

    def handle_invoice_updated(self, **kwargs):
        return self.render_message(
            "messages/email/invoice_updated.html",
            **kwargs,
        )

    def handle_determination(self, determination, source, **kwargs):
        submission = source
        if determination.send_notice:
            return self.render_message(
                "messages/email/determination.html",
                source=submission,
                determination=determination,
                **kwargs,
            )

    def handle_batch_determination(self, determinations, sources, **kwargs):
        # Batch messages are sent one submission at a time, see
        # `AdapterBase.batch_recipients`.
        submission = sources[0]
        determination = determinations[submission.id]
        if not determination.send_notice:
            return
        kwargs.pop("source")
        return self.render_message(
            "messages/email/determination.html",
            source=submission,
            determination=determination,
            **kwargs,
        )

    def handle_ready_for_review(self, request, source, **kwargs):
        if settings.SEND_READY_FOR_REVIEW:
            return self.render_message(
                "messages/email/ready_to_review.html",
                source=source,
                request=request,
                **kwargs,
            )

    def handle_batch_ready_for_review(self, request, sources, **kwargs):
        if settings.SEND_READY_FOR_REVIEW:
            return self.render_message(
                "messages/email/batch_ready_to_review.html",
                sources=sources,
                request=request,
                **kwargs,
            )

    def notify_comment(self, **kwargs):
        comment = kwargs["comment"]
        recipient = kwargs["recipient"]
        # Pass the user object to render_message rather than the email string
        recipient_obj = User.objects.get(email__exact=recipient)
        kwargs["recipient"] = recipient_obj
        if not comment.privileged:
            return self.render_message("messages/email/comment.html", **kwargs)

    def recipients(self, message_type, source, user, **kwargs):
        if is_ready_for_review(message_type):
            return self.reviewers(source)

        if is_reviewer_update(message_type):
            # Notify newly added reviewers only if they can review in the current phase
            reviewers = self.reviewers(source)
            added = kwargs.get("added", [])
            return [
                assigned_reviewer.reviewer.email
                for assigned_reviewer in added
                if assigned_reviewer.reviewer.email in reviewers
            ]

        if is_transition(message_type):
            # Only notify the applicant if the new phase can be seen within the workflow
            if not source.phase.permissions.can_view(source.user):
                return []

        if message_type == MESSAGES.COMMENT_ASSIGNED:
            assignee = kwargs.get("assignee")
            return [assignee.email]

        if message_type == MESSAGES.INVITE_COAPPLICANT:
            related = kwargs["related"]
            # Accepting the invite logs the matching account in, so like other
            # login links it goes to that account's own address.
            invited_user = get_user_by_email(related.invited_user_email)
            if invited_user:
                return [invited_user.email]
            return [related.invited_user_email]

        if message_type == MESSAGES.APPROVE_PAF:
            from hypha.apply.projects.models.project import ProjectSettings

            # notify the assigned approvers
            request = kwargs.get("request")
            project_settings = ProjectSettings.for_request(request)
            if project_settings.paf_approval_sequential:
                next_paf_approval = source.paf_approvals.filter(approved=False).first()
                if next_paf_approval and next_paf_approval.user:
                    return [next_paf_approval.user.email]
            return list(
                filter(
                    lambda approver: approver is not None,
                    source.paf_approvals.filter(approved=False).values_list(
                        "user__email", flat=True
                    ),
                )
            )

        if message_type == MESSAGES.ASSIGN_PAF_APPROVER:
            from hypha.apply.projects.models.project import ProjectSettings

            # notify PAFReviewerRole's groups' users to assign approvers
            request = kwargs.get("request")
            project_settings = ProjectSettings.for_request(request)
            if project_settings.paf_approval_sequential:
                next_paf_approval = source.paf_approvals.filter(approved=False).first()
                if next_paf_approval and not next_paf_approval.user:
                    assigners = get_users_for_groups(
                        list(next_paf_approval.paf_reviewer_role.user_roles.all()),
                        exact_match=True,
                    )
                    return [assigner.email for assigner in assigners]

            assigners_emails = []
            if user == source.lead:
                for approval in source.paf_approvals.filter(
                    approved=False, user__isnull=True
                ):
                    assigners_emails.extend(
                        [
                            assigner.email
                            for assigner in get_users_for_groups(
                                list(approval.paf_reviewer_role.user_roles.all()),
                                exact_match=True,
                            )
                        ]
                    )
            else:
                assigners_emails.extend(
                    [
                        assigner.email
                        for assigner in get_users_for_groups(
                            list(user.groups.all()), exact_match=True
                        )
                    ]
                )
            return set(assigners_emails)

        if message_type == MESSAGES.REQUEST_PROJECT_CHANGE:
            return [source.lead.email]

        if message_type == MESSAGES.SENT_TO_COMPLIANCE:
            return get_compliance_email(
                target_user_gps=[
                    CONTRACTING_GROUP_NAME,
                    FINANCE_GROUP_NAME,
                    STAFF_GROUP_NAME,
                ]
            )

        if message_type == MESSAGES.SUBMIT_CONTRACT_DOCUMENTS:
            return get_compliance_email(target_user_gps=[STAFF_GROUP_NAME])

        if message_type in {MESSAGES.SUBMIT_REPORT, MESSAGES.UPDATE_INVOICE}:
            # Don't tell the user if they did these activities
            if user.is_applicant:
                return []

        if message_type in {MESSAGES.REVIEW_REMINDER}:
            return self.reviewers(source)

        if message_type == MESSAGES.UPDATE_INVOICE_STATUS:
            related = kwargs.get("related", None)
            if related and (status := related.status):
                if status in {
                    CHANGES_REQUESTED_BY_STAFF,
                    DECLINED,
                    PAID,
                    APPROVED_BY_FINANCE,
                    PAYMENT_FAILED,
                }:
                    co_applicants = source.submission.co_applicants.filter(
                        project_permission__contains=[
                            CoApplicantProjectPermission.INVOICES
                        ],
                        role__in=[CoApplicantRole.EDIT],
                    ).values_list("user__email", flat=True)
                    return [source.user.email, *co_applicants]
                elif status in {CHANGES_REQUESTED_BY_FINANCE, RESUBMITTED}:
                    return [source.lead.email]
            return []

        if message_type == MESSAGES.PROJECT_TRANSITION:
            from hypha.apply.projects.models.project import (
                CONTRACTING,
                INVOICING_AND_REPORTING,
            )

            if source.status == CONTRACTING:
                if settings.STAFF_UPLOAD_CONTRACT:
                    return get_compliance_email(
                        target_user_gps=[CONTRACTING_GROUP_NAME, STAFF_GROUP_NAME]
                    )
                return get_compliance_email(target_user_gps=[CONTRACTING_GROUP_NAME])
            if source.status == INVOICING_AND_REPORTING:
                co_applicants = source.submission.co_applicants.filter(
                    project_permission__contains=[
                        CoApplicantProjectPermission.INVOICES
                    ],
                    role__in=[CoApplicantRole.EDIT],
                ).values_list("user__email", flat=True)
                return [source.user.email, *co_applicants]

        if message_type == MESSAGES.APPROVE_INVOICE:
            if user.is_apply_staff:
                return get_compliance_email(target_user_gps=[FINANCE_GROUP_NAME])
            return []

        if message_type == MESSAGES.CREATE_INVOICE:
            if user == source.user:
                return [source.lead.email]
            else:
                co_applicants = source.submission.co_applicants.filter(
                    project_permission__contains=[
                        CoApplicantProjectPermission.INVOICES
                    ],
                    role__in=[CoApplicantRole.EDIT],
                ).values_list("user__email", flat=True)
                return [source.user.email, *co_applicants]

        if isinstance(source, get_user_model()):
            return user.email

        ApplicationSubmission = apps.get_model("funds", "ApplicationSubmission")
        Project = apps.get_model("application_projects", "Project")
        if message_type == MESSAGES.COMMENT:
            # Comment handling for Submissions
            comment = kwargs["related"]
            if isinstance(source, ApplicationSubmission):
                # add co-applicants with Comment or edit access
                co_applicants = source.co_applicants.filter(
                    role__in=[CoApplicantRole.COMMENT, CoApplicantRole.EDIT]
                ).values_list("user__email", flat=True)
                recipients: List[str] = [source.user.email, *co_applicants]

            # Comment handling for Projects
            elif isinstance(source, Project):
                # co_applciants with Comment permission
                co_applicants = (
                    source.submission.co_applicants.filter(
                        role__in=[CoApplicantRole.COMMENT, CoApplicantRole.EDIT]
                    )
                    .exclude(project_permission=[])
                    .values_list("user__email", flat=True)
                )
                recipients = [source.user.email, *co_applicants]
            try:
                recipients.remove(comment.user.email)
            except ValueError:
                pass

            return recipients

        if isinstance(source, ApplicationSubmission):
            # co-applicants edit/full-access access
            co_applicants = source.co_applicants.filter(
                role__in=[CoApplicantRole.EDIT]
            ).values_list("user__email", flat=True)
            return [source.user.email, *co_applicants]
        elif isinstance(source, Project):
            # co-applicants edit access
            co_applicants = (
                source.submission.co_applicants.exclude(project_permission=[])
                .filter(role__in=[CoApplicantRole.EDIT])
                .values_list("user__email", flat=True)
            )
            return [source.user.email, *co_applicants]
        return [source.user.email]

    def batch_recipients(self, message_type, sources, **kwargs):
        if not (is_ready_for_review(message_type) or is_reviewer_update(message_type)):
            return super().batch_recipients(message_type, sources, **kwargs)

        added = [reviewer.email for _, reviewer in kwargs.get("added", []) if reviewer]

        reviewers_to_message = defaultdict(list)
        for source in sources:
            reviewers = self.reviewers(source)
            for reviewer in reviewers:
                if not is_reviewer_update(message_type) or reviewer in added:
                    reviewers_to_message[reviewer].append(source)

        return [
            {
                "recipients": [reviewer],
                "sources": sources,
            }
            for reviewer, sources in reviewers_to_message.items()
        ]

    def reviewers(self, source):
        return [
            reviewer.email
            for reviewer in source.missing_reviewers.all()
            if source.phase.permissions.can_review(reviewer)
            and not reviewer.is_apply_staff
        ]

    def render_message(self, template, **kwargs):
        with language(settings.LANGUAGE_CODE):
            text = render_to_string(template, kwargs, kwargs["request"])

        return remove_extra_empty_lines(text)

    def send_message(self, message, source, subject, recipient, logs, **kwargs):
        try:
            from_email = source.page.specific.from_address
        except AttributeError:  # we're dealing with a project
            from_email = source.submission.page.specific.from_address
        except Exception as e:
            from_email = None
            logger.exception(e)

        try:
            tasks.send_mail(subject, message, from_email, [recipient], logs=logs)
        except Exception as e:
            return "Error: " + str(e)
