from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from hypha.apply.users.models import User


class CoApplicantRole(models.TextChoices):
    VIEW = "view", _("View")
    COMMENT = "comment", _("Comment")
    EDIT = "edit", _("Edit")


class CoApplicantProjectPermission(models.TextChoices):
    PROJECT_DOCUMENT = "project_document", _("Project Document")
    CONTRACTING_DOCUMENT = "contracting_document", _("Contracting Document")
    INVOICES = "invoices", _("Invoices")
    REPORTS = "reports", _("Reports")


class CoApplicantInviteStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    ACCEPTED = "accepted", _("Accepted")
    REJECTED = "rejected", _("Rejected")
    EXPIRED = "expired", _("Expired")


class CoApplicantInvite(models.Model):
    submission = models.ForeignKey(
        "funds.ApplicationSubmission",
        on_delete=models.CASCADE,
        related_name="co_applicant_invites",
    )
    invited_user_email = models.EmailField(_("invited user email"))
    invited_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="co_applicant_invites",
    )
    status = models.CharField(
        _("status"),
        max_length=20,
        choices=CoApplicantInviteStatus,  # ty: ignore[invalid-argument-type]
        default=CoApplicantInviteStatus.PENDING,
    )
    role = models.CharField(
        _("role"),
        choices=CoApplicantRole,  # ty: ignore[invalid-argument-type]
        default=CoApplicantRole.VIEW,
    )
    project_permission = models.JSONField(blank=True, null=True, default=list)
    responded_on = models.DateTimeField(blank=True, null=True)
    invited_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("submission", "invited_user_email")
        verbose_name = _("co-applicant invite")
        verbose_name_plural = _("co-applicant invites")

    def __str__(self):
        return f"{self.invited_user_email} invited to {self.submission})"

    def respond(self, status):
        self.status = status
        self.responded_on = timezone.now()
        self.save(update_fields=["status", "responded_on"])


class CoApplicant(models.Model):
    submission = models.ForeignKey(
        "funds.ApplicationSubmission",
        on_delete=models.CASCADE,
        related_name="co_applicants",
    )
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="co_applicants"
    )
    invite = models.OneToOneField(
        CoApplicantInvite, on_delete=models.CASCADE, related_name="co_applicant"
    )
    role = models.CharField(
        _("role"),
        choices=CoApplicantRole,  # ty: ignore[invalid-argument-type]
        default=CoApplicantRole.VIEW,
    )
    project_permission = models.JSONField(blank=True, null=True, default=list)
    created_at = models.DateTimeField(auto_now_add=True, null=True)

    class Meta:
        unique_together = ("submission", "user")
        verbose_name = _("co-applicant")
        verbose_name_plural = _("co-applicants")

    def __str__(self):
        return self.user.get_display_name()
