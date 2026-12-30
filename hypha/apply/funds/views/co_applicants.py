import json
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.db.models import Case, IntegerField, Value, When
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views import View
from django.views.decorators.http import require_POST
from django_htmx.http import HttpResponseClientRedirect
from two_factor.utils import default_device

from hypha.apply.activity.messaging import MESSAGES, messenger
from hypha.apply.users.models import User
from hypha.apply.users.roles import APPLICANT_GROUP_NAME
from hypha.apply.users.services import PasswordlessAuthService
from hypha.apply.users.tokens import CoApplicantInviteTokenGenerator
from hypha.apply.users.utils import (
    get_user_by_email,
    humanize_timeout,
    is_user_already_registered,
)

from ..forms import EditCoApplicantForm, InviteCoApplicantForm
from ..models import ApplicationSubmission, CoApplicant, CoApplicantInvite
from ..models.co_applicants import CoApplicantInviteStatus
from ..permissions import has_permission


@method_decorator(login_required, name="dispatch")
class CoApplicantInviteView(View):
    def dispatch(self, request, *args, **kwargs):
        self.submission = get_object_or_404(ApplicationSubmission, id=kwargs.get("pk"))
        permission, reason = has_permission(
            "co_applicant_invite",
            request.user,
            object=self.submission,
            raise_exception=False,
        )
        if not permission:
            messages.warning(self.request, reason)
            return HttpResponseRedirect(self.submission.get_absolute_url())
        return super().dispatch(request, *args, **kwargs)

    def render_form(self, form, status=200):
        return render(
            self.request,
            "funds/modals/invite_co_applicant_form.html",
            context={
                "form": form,
                "value": _("Invite"),
                "object": self.submission,
                "timeout": humanize_timeout(CoApplicantInviteTokenGenerator().TIMEOUT),
            },
            status=status,
        )

    def get(self, *args, **kwargs):
        return self.render_form(
            InviteCoApplicantForm(submission=self.submission, user=self.request.user)
        )

    def post(self, *args, **kwargs):
        form = InviteCoApplicantForm(
            self.request.POST,
            submission=self.submission,
            user=self.request.user,
        )
        if form.is_valid():
            form.instance.submission = self.submission
            form.instance.invited_user_email = form.cleaned_data["invited_user_email"]
            form.instance.role = form.cleaned_data["role"]
            form.instance.project_permission = form.cleaned_data.get(
                "project_permission", None
            )
            form.instance.invited_by = self.request.user
            form.instance.invited_at = timezone.now()
            co_applicant_invite = form.save()

            messenger(
                MESSAGES.INVITE_COAPPLICANT,
                request=self.request,
                user=self.request.user,
                source=co_applicant_invite.submission,
                related=co_applicant_invite,
            )
            return HttpResponse(
                status=204,
                headers={
                    "HX-Trigger": json.dumps(
                        {
                            "coApplicantUpdated": None,
                            "showMessage": _("Co-applicant invited"),
                        }
                    ),
                },
            )
        return self.render_form(form, status=400)


class CoApplicantInviteAcceptView(View):
    def dispatch(self, request, *args, **kwargs):
        self.invite = CoApplicantInviteTokenGenerator().resolve(
            kwargs.get("uidb64"), kwargs.get("token")
        )
        if not self.invite:
            return self.render_invalid()

        if self.invite.status != CoApplicantInviteStatus.PENDING:
            return self.render_invalid()

        email = self.invite.invited_user_email
        self.invited_user = get_user_by_email(email)
        if self.invited_user is None:
            # Several legacy accounts match, but none of them exactly. Accepting
            # would create yet another one.
            is_registered, _reason = is_user_already_registered(email=email)
            if is_registered:
                return self.render_invalid(multiple_accounts=True)
        elif not self.invited_user.is_active:
            return self.render_invalid(account_inactive=True)

        return super().dispatch(request, *args, **kwargs)

    def render_invalid(self, **context):
        return render(
            self.request,
            "funds/coapplicant_invite_landing_page.html",
            context={"is_valid": False, **context},
            status=200,
        )

    def get(self, *args, **kwargs):
        user = self.invited_user
        if user and (user.is_apply_staff or user.is_apply_staff_admin):
            return HttpResponseRedirect(reverse_lazy("dashboard:dashboard"))
        return render(
            self.request,
            "funds/coapplicant_invite_landing_page.html",
            context={
                "invite": self.invite,
                "is_valid": True,
                "two_factor_required": settings.ENFORCE_TWO_FACTOR
                or bool(default_device(user)),
            },
            status=200,
        )

    def post(self, args, **kwargs):
        action = self.request.POST.get("action")
        if action == "accept":
            self.invite.respond(CoApplicantInviteStatus.ACCEPTED)

            # handle auto login/signup
            user = self.invited_user
            if user is None:
                user = User.objects.create(email=self.invite.invited_user_email)
                applicant_group = Group.objects.get(name=APPLICANT_GROUP_NAME)
                user.groups.add(applicant_group)
                user.set_unusable_password()
                user.save()

            # create Co-applicant and add to submission
            co_applicant, created = CoApplicant.objects.get_or_create(
                invite=self.invite,
                submission=self.invite.submission,
                user=user,
                role=self.invite.role,
                project_permission=self.invite.project_permission,
            )

            if not self.request.user.is_authenticated or self.request.user != user:
                if default_device(user):
                    # The invite link does not replace the 2FA code, the
                    # passwordless login view asks for it. That view redirects
                    # users that are already logged in, so log out any other user.
                    logout(self.request)
                    service = PasswordlessAuthService(self.request)
                    service.next_url = self.get_success_url()
                    return HttpResponseClientRedirect(service._get_login_path(user))

                user.backend = settings.CUSTOM_AUTH_BACKEND
                if settings.ENFORCE_TWO_FACTOR:
                    login(self.request, user)
                    return HttpResponseClientRedirect(
                        reverse_lazy("two_factor:setup")
                        + f"?next={self.get_success_url()}"
                    )

                login(self.request, user)
            return HttpResponseClientRedirect(self.get_success_url())
        self.invite.respond(CoApplicantInviteStatus.REJECTED)
        if self.request.user.is_authenticated:
            return HttpResponseClientRedirect(reverse("dashboard:dashboard"))
        return HttpResponseClientRedirect("/")

    def get_success_url(self):
        return reverse_lazy(
            "apply:submissions:detail", args=(self.invite.submission_id,)
        )


@method_decorator(login_required, name="dispatch")
class EditCoApplicantView(View):
    def dispatch(self, request, *args, **kwargs):
        self.invite = get_object_or_404(CoApplicantInvite, id=kwargs.get("invite_pk"))
        has_permission(
            "co_applicants_update",
            user=request.user,
            object=self.invite,
            raise_exception=True,
        )
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        if self.invite.status == CoApplicantInviteStatus.ACCEPTED:
            form = EditCoApplicantForm(instance=self.invite.co_applicant)
            co_applicant_exists = True
        else:
            form = EditCoApplicantForm(instance=self.invite)
            co_applicant_exists = False
        return render(
            request,
            "funds/modals/edit_co_applicant_form.html",
            context={
                "form": form,
                "invite": self.invite,
                "value": _("Save"),
                "co_applicant_exists": co_applicant_exists,
            },
            status=200,
        )

    def post(self, request, *args, **kwargs):
        if self.invite.status == CoApplicantInviteStatus.ACCEPTED:
            form = EditCoApplicantForm(
                self.request.POST, instance=self.invite.co_applicant
            )
            if form.is_valid():
                form.save()

        return HttpResponse(
            status=204,
            headers={
                "HX-Trigger": json.dumps(
                    {
                        "coApplicantUpdated": None,
                        "showMessage": _("Co-applicant updated"),
                    }
                ),
            },
        )


@login_required
@require_POST
def co_applicant_re_invite_view(request, invite_pk):
    invite = get_object_or_404(CoApplicantInvite, id=invite_pk)
    has_permission(
        "co_applicants_update", user=request.user, object=invite, raise_exception=True
    )
    invite.status = CoApplicantInviteStatus.PENDING
    invite.invited_at = timezone.now()
    invite.save(update_fields=["status", "invited_at"])
    messenger(
        MESSAGES.INVITE_COAPPLICANT,
        request=request,
        user=request.user,
        source=invite.submission,
        related=invite,
    )
    return HttpResponse(
        status=204,
        headers={
            "HX-Trigger": json.dumps(
                {
                    "coApplicantUpdated": None,
                    "showMessage": _("Co-applicant re-invited"),
                }
            ),
        },
    )


@login_required
@require_POST
def co_applicant_invite_delete_view(request, invite_pk):
    invite = get_object_or_404(CoApplicantInvite, id=invite_pk)
    has_permission(
        "co_applicants_update", user=request.user, object=invite, raise_exception=True
    )
    if hasattr(invite, "co_applicant"):
        invite.co_applicant.delete()
    invite.delete()

    return HttpResponse(
        status=204,
        headers={
            "HX-Trigger": json.dumps(
                {
                    "coApplicantUpdated": None,
                    "showMessage": _("Co-applicant deleted"),
                }
            ),
        },
    )


@login_required
def list_coapplicant_invites(request, pk):
    submission = get_object_or_404(ApplicationSubmission, pk=pk)
    has_permission(
        "co_applicants_view", user=request.user, object=submission, raise_exception=True
    )
    status_order = Case(
        When(status="accepted", then=Value(0)),
        When(status="pending", then=Value(1)),
        When(status="rejected", then=Value(2)),
        When(status="expired", then=Value(3)),
        default=Value(4),
        output_field=IntegerField(),
    )
    co_applicant_invites = (
        CoApplicantInvite.objects.filter(submission=submission)
        .annotate(status_priority=status_order)
        .order_by("status_priority", "-responded_on", "-created_at")
    )

    # Mark pending invites whose link has expired.
    expired_before = timezone.now() - timedelta(
        seconds=CoApplicantInviteTokenGenerator().TIMEOUT
    )
    CoApplicantInvite.objects.filter(
        submission=submission,
        status=CoApplicantInviteStatus.PENDING,
        invited_at__lt=expired_before,
    ).update(status=CoApplicantInviteStatus.EXPIRED)

    return render(
        request,
        "funds/includes/co-applicant-block.html",
        context={
            "co_applicants": co_applicant_invites,
            "object": submission,
        },
        status=200,
    )
