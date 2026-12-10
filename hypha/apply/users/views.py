import time
from typing import Any
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import (
    get_user_model,
    login,
    logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.views import INTERNAL_RESET_SESSION_TOKEN, redirect_to_login
from django.contrib.auth.views import (
    PasswordResetConfirmView as DjPasswordResetConfirmView,
)
from django.contrib.auth.views import PasswordResetView as DjPasswordResetView
from django.contrib.messages.views import SuccessMessageMixin
from django.contrib.sites.shortcuts import get_current_site
from django.core.exceptions import PermissionDenied
from django.core.signing import TimestampSigner
from django.db import IntegrityError
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST
from django.views.generic import UpdateView
from django.views.generic.base import TemplateView
from django.views.generic.edit import FormView
from django_htmx.http import HttpResponseClientRedirect
from django_otp import devices_for_user
from django_ratelimit.core import is_ratelimited
from django_ratelimit.decorators import ratelimit
from django_ratelimit.exceptions import Ratelimited
from formtools.wizard.forms import ManagementForm as WizardManagementForm
from hijack.views import AcquireUserView
from two_factor.forms import AuthenticationTokenForm, BackupTokenForm
from two_factor.utils import default_device, get_otpauth_url, totp_digits
from two_factor.views import BackupTokensView as TwoFactorBackupTokensView
from two_factor.views import DisableView as TwoFactorDisableView
from two_factor.views import LoginView as TwoFactorLoginView
from two_factor.views import SetupView as TwoFactorSetupView
from wagtail.models import Site
from wagtail.users.views.users import change_user_perm

from hypha.core.mail import MarkdownMail
from hypha.elevate.mixins import ElevateMixin
from hypha.elevate.utils import grant_elevated_privileges
from hypha.elevate.views import redirect_to_elevate

from .decorators import require_oauth_whitelist
from .forms import (
    BecomeUserForm,
    CustomAuthenticationForm,
    Disable2FAConfirmationForm,
    PasswordlessAuthForm,
    ProfileForm,
)
from .models import ConfirmAccessToken
from .services import PasswordlessAuthService
from .tokens import (
    ActivationTokenGenerator,
    EmailChangeTokenGenerator,
    PasswordlessLoginTokenGenerator,
    PasswordlessSignupTokenGenerator,
    PasswordResetLinkTokenGenerator,
)
from .utils import (
    email_ratelimit_key,
    emails_match,
    generate_numeric_token,
    get_email_context,
    get_other_sessions,
    get_redirect_url,
    get_users_by_email,
    get_zoneinfo,
    has_passed_two_factor,
    humanize_timeout,
    login_ratelimit_key,
    send_activation_email,
    send_confirmation_email,
    send_email_in_use_email,
)

User = get_user_model()

# Differs from EmailChangeTokenGenerator.key_salt, so a value signed for one
# step of the email change flow is never accepted by the other.
EMAIL_CHANGE_REQUEST_SALT = "hypha.users.email_change.request"
# Session key holding the last email change request that mails were sent for.
EMAIL_CHANGE_SENT_SESSION_KEY = "email_change_sent"
# Session key set when a started 2FA setup is interrupted by the elevate page.
TWOFA_SETUP_RESUME_SESSION_KEY = "twofa_setup_resume"


@method_decorator(
    ratelimit(key="ip", rate=settings.DEFAULT_RATE_LIMIT, method="POST"),
    name="dispatch",
)
@method_decorator(
    ratelimit(key=login_ratelimit_key, rate=settings.DEFAULT_RATE_LIMIT, method="POST"),
    name="dispatch",
)
class LoginView(TwoFactorLoginView):
    form_list = (
        ("auth", CustomAuthenticationForm),
        ("token", AuthenticationTokenForm),
        ("backup", BackupTokenForm),
    )

    redirect_field_name = "next"
    redirect_authenticated_user = True
    template_name = "users/login.html"

    def get_context_data(self, form, **kwargs):
        context_data = super().get_context_data(form, **kwargs)
        context_data["redirect_url"] = get_redirect_url(
            self.request, self.redirect_field_name
        )
        return context_data

    def post(self, *args, **kwargs):
        # Set longer session time if Remember me is checked.
        if bool(self.request.POST.get("auth-remember_me", None) == "on"):
            self.request.session.set_expiry(settings.SESSION_COOKIE_AGE_LONG)
        return super().post(*args, **kwargs)


@never_cache
def login_redirect_view(request: HttpRequest) -> HttpResponseRedirect:
    """Replace third party login views, they lack 2FA or rate limiting.

    Anonymous users are sent to the Hypha login view. Authenticated users lack
    access to whatever sent them here, send them to the dashboard instead of
    bouncing back and forth. Only a safe "next" parameter is passed on.
    """
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    if next_url := get_redirect_url(request, "next"):
        return redirect_to_login(next_url)
    return redirect(settings.LOGIN_URL)


def can_set_password(user) -> bool:
    """Users without a usable password may set one, unless they log in via OAuth.

    OAuth users authenticate via their provider, so they are not offered a
    password.
    """
    return not user.has_usable_password() and not user.social_auth.exists()


@method_decorator(login_required, name="dispatch")
class AccountView(SuccessMessageMixin, UpdateView):
    form_class = ProfileForm
    template_name = "users/account.html"
    success_message = _("Profile updated.")

    def get_object(self):
        return self.request.user

    def get_form_kwargs(self) -> dict[str, Any]:
        kwargs = super().get_form_kwargs()
        kwargs["request"] = self.request
        return kwargs

    def form_valid(self, form):
        updated_email = form.cleaned_data["email"]
        # form.initial is populated from the instance before validation copies
        # the submitted values onto it, so it still holds the stored email.
        current_email = form.initial["email"]
        if not emails_match(current_email, updated_email):
            # Check if other profile fields are changed and if so save them.
            if set(form.changed_data) - {"email"}:
                # Keep the stored email, the new one only takes effect after confirmation.
                form.instance.email = current_email
                form.save()
                messages.success(self.request, self.success_message)

            base_url = reverse("users:email_change_confirm_password")
            query_dict = {"pk": self.request.user.pk, "updated_email": updated_email}

            signer = TimestampSigner(salt=EMAIL_CHANGE_REQUEST_SALT)
            signed_value = signer.sign_object(query_dict)
            return redirect(
                "{}?{}".format(base_url, urlencode({"value": signed_value}))
            )
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy("users:account")

    def get_context_data(self, **kwargs):
        user = self.request.user
        has_other_sessions = any(get_other_sessions(self.request))

        # Users with a usable password can always change it.
        show_password_management = user.has_usable_password() or can_set_password(user)

        return super().get_context_data(
            default_device=default_device(user),
            has_other_sessions=has_other_sessions,
            show_password_management=show_password_management,
            **kwargs,
        )


@login_required
def hijack_view(request):
    if not settings.HIJACK_ENABLE:
        raise Http404(_("Hijack feature is not enabled."))

    if not request.user.is_superuser:
        raise PermissionDenied()

    next = get_redirect_url(request, "next")
    if request.method == "POST":
        form = BecomeUserForm(request.POST)
        if form.is_valid():
            return AcquireUserView.as_view()(request)
    else:
        form = BecomeUserForm()

    return render(request, "users/become.html", {"form": form, "next": next})


@login_required
def account_email_change(request):
    if not request.is_elevated():
        return redirect_to_elevate(request.get_full_path())

    signed_value = request.GET.get("value")
    try:
        # The window has to cover the elevate step as well, which for
        # passwordless users means waiting for an emailed code.
        value = TimestampSigner(salt=EMAIL_CHANGE_REQUEST_SALT).unsign_object(
            signed_value, max_age=settings.PASSWORDLESS_LOGIN_TIMEOUT
        )
    except Exception:
        value = None

    # The value is bound to the user who requested the change, so a value made
    # on one account cannot be replayed in another user's session.
    if (
        not isinstance(value, dict)
        or value.get("pk") != request.user.pk
        or not value.get("updated_email")
    ):
        messages.error(
            request,
            _(
                "The email change request has expired or is invalid. Try changing the email again."
            ),
        )
        return redirect("users:account")

    current_email = request.user.email
    updated_email = value["updated_email"]
    if emails_match(updated_email, current_email):
        return redirect("users:account")

    # Reloading, or going back through the elevate page, must not send the same
    # mails again. The session is kept per user and, unlike the cache, is not
    # culled, so it reliably remembers the request handled last.
    if request.session.get(EMAIL_CHANGE_SENT_SESSION_KEY) == signed_value:
        # The mails are on their way, so show the same page as the first
        # request did.
        return redirect("users:confirm_link_sent")

    # Only requests that send mails are counted, so the elevate redirect and
    # reloads of a request already handled do not use up the allowance.
    if is_ratelimited(
        request,
        group="users.account_email_change",
        key="user",
        rate=settings.DEFAULT_RATE_LIMIT,
        increment=True,
    ):
        raise Ratelimited()

    _send_email_change_mails(request, updated_email)
    # Marked only once sent, so a request that failed can be retried.
    request.session[EMAIL_CHANGE_SENT_SESSION_KEY] = signed_value
    return redirect("users:confirm_link_sent")


def _send_email_change_mails(request, updated_email):
    # The old address is alerted before anything is sent to the new one, so it
    # is always notified even if the confirmation mail bounces.
    # alert email
    request.user.email_user(
        subject=_("Alert! An attempt to update your email."),
        message=render_to_string(
            "users/email_change/update_info_email.txt",
            get_email_context(user=request.user, unverified_email=updated_email),
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
    )

    site = Site.find_for_request(request)
    if accounts := get_users_by_email(updated_email).exclude(pk=request.user.pk):
        # Tell the owner of the address rather than the requesting user, so the
        # response looks the same whether or not the address is registered. It
        # goes to the stored address, the requested one may only look like it.
        for account in accounts:
            send_email_in_use_email(updated_email=account.email, site=site)
    else:
        send_confirmation_email(request.user, updated_email=updated_email, site=site)


@method_decorator(login_required, name="dispatch")
class EmailChangeDoneView(TemplateView):
    template_name = "users/email_change/done.html"


@login_required()
def become(request):
    if not settings.HIJACK_ENABLE:
        raise Http404(_("Hijack feature is not enabled."))

    if not request.user.is_superuser:
        raise PermissionDenied()

    id = request.POST.get("user_pk")
    if request.POST and id:
        target_user = User.objects.get(pk=id)
        if target_user.is_superuser:
            raise PermissionDenied()

        return AcquireUserView.as_view()(request)
    return redirect("users:account")


@login_required()
@require_oauth_whitelist
def oauth(request):
    """Generic, empty view for the OAuth associations."""

    return TemplateResponse(request, "users/oauth.html", {})


@method_decorator(login_required, name="dispatch")
@method_decorator(never_cache, name="dispatch")
class EmailChangeConfirmationView(TemplateView):
    template_name = "users/email_change/confirm.html"

    def get(self, request, *args, **kwargs):
        """Show a confirmation page — the change is only applied on POST.

        Keeping the mutation off GET means mail scanners and link-preview bots
        cannot complete the change by fetching the link.
        """
        updated_email = self.get_updated_email(request, kwargs.get("token"))
        if not updated_email:
            return render(request, "users/email_change/invalid_link.html")

        return self.render_to_response(
            self.get_context_data(updated_email=updated_email)
        )

    def post(self, request, *args, **kwargs):
        email = self.get_updated_email(request, kwargs.get("token"))
        if not email:
            return render(request, "users/email_change/invalid_link.html")

        user = request.user

        user.email = email
        try:
            user.save(update_fields=["email"])
        except IntegrityError:
            # Lost a race with another account claiming the same address.
            # Respond exactly as for an invalid link, so this does not reveal
            # that the address is registered.
            user.refresh_from_db()
            return render(request, "users/email_change/invalid_link.html")

        # Rotate the session key on this credential change.
        request.session.cycle_key()

        messages.success(
            request,
            _("Your email has been successfully updated to {email}!").format(
                email=email
            ),
        )
        return redirect("users:account")

    def get_updated_email(self, request, token):
        """Return the new email address if the token is valid for the current user.

        The token must pass EmailChangeTokenGenerator.get_updated_email() and be for
        an address no other account has. The generator's current email check
        stops it being used again once the change is applied, for as long as
        the user does not switch back to the address it was issued against.
        """
        updated_email = EmailChangeTokenGenerator().get_updated_email(
            request.user, token
        )
        if not updated_email:
            return None

        # Another account may have claimed the address since the link was
        # sent. Treat that like any other invalid link, so the response does
        # not reveal that the address is registered.
        if get_users_by_email(updated_email).exclude(pk=request.user.pk).exists():
            return None

        return updated_email


class ActivationView(TemplateView):
    redirect_field_name = "next"

    def get(self, request, *args, **kwargs):
        user = ActivationTokenGenerator().resolve(
            kwargs.get("uidb64"), kwargs.get("token")
        )

        if user:
            # Token valid — show confirmation page before consuming it.
            # Prevents link-preview bots from activating the account on GET.
            next_url = request.GET.get(self.redirect_field_name, "")
            # Set password links, see set_password_view, are for users that
            # already have an account.
            is_set_password = next_url == reverse("users:activate_password")
            return render(
                request,
                "users/activation/confirm.html",
                {
                    "is_activation": not is_set_password,
                    "is_set_password": is_set_password,
                    "next": next_url,
                },
            )

        return render(request, "users/activation/invalid.html")

    def post(self, request, *args, **kwargs):
        user = ActivationTokenGenerator().resolve(
            kwargs.get("uidb64"), kwargs.get("token")
        )

        if user:
            if request.user != user and default_device(user):
                # The emailed link does not replace the 2FA code, the
                # passwordless login view asks for it. That view redirects
                # users that are already logged in, so log out any other user.
                logout(request)
                service = PasswordlessAuthService(
                    request, redirect_field_name=self.redirect_field_name
                )
                return redirect(service._get_login_path(user))

            user.backend = settings.CUSTOM_AUTH_BACKEND
            login(request, user)

            if redirect_url := get_redirect_url(request, self.redirect_field_name):
                return redirect(redirect_url)

            # If 2FA is enabled, redirect to setup page instead of dashboard
            if settings.ENFORCE_TWO_FACTOR:
                return redirect(
                    reverse("two_factor:setup")
                    + f"?next={reverse('dashboard:dashboard')}"
                )

            return redirect("dashboard:dashboard")

        return render(request, "users/activation/invalid.html")


def create_password(request):
    """
    A custom view for setting a password, used for account activation.
    """
    redirect_url = get_redirect_url(request, redirect_field="next")

    if request.user.is_anonymous:
        raise PermissionDenied()

    # SetPasswordForm doesn't ask for the old password, so only users without
    # one may use it. Everyone else changes theirs via the password change form.
    if request.user.has_usable_password():
        return redirect("users:password_change")
    if request.user.social_auth.exists():
        return redirect("users:account")

    # An open session is not enough to set a password. Logging in elevates the
    # session, so users coming from the emailed link go straight to the form.
    if not request.is_elevated():
        return redirect_to_elevate(request.get_full_path())

    if request.method == "POST":
        form = SetPasswordForm(request.user, request.POST)

        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)  # Important!
            messages.success(request, _("Your password was successfully updated!"))
            if redirect_url:
                return redirect(redirect_url)
            return redirect("users:account")
        else:
            messages.error(request, _("Please correct the errors below."))
    else:
        form = SetPasswordForm(request.user)

    return render(
        request,
        "users/change_password.html",
        {
            "form": form,
            "is_set_password": True,
            "redirect_url": redirect_url,
        },
    )


@method_decorator(
    ratelimit(key=email_ratelimit_key, rate=settings.DEFAULT_RATE_LIMIT, method="POST"),
    name="dispatch",
)
@method_decorator(
    ratelimit(key="ip", rate=settings.DEFAULT_RATE_LIMIT, method="POST"),
    name="dispatch",
)
class PasswordResetView(DjPasswordResetView):
    redirect_field_name = "next"
    email_template_name = "users/password_reset/email.txt"
    token_generator = PasswordResetLinkTokenGenerator()
    template_name = "users/password_reset/form.html"
    success_url = reverse_lazy("users:password_reset_done")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["redirect_url"] = get_redirect_url(self.request, self.redirect_field_name)
        return ctx

    def get_extra_email_context(self):
        return get_email_context(
            site=Site.find_for_request(self.request),
            timeout=humanize_timeout(self.token_generator.TIMEOUT),
            redirect_url=get_redirect_url(self.request, self.redirect_field_name),
        )

    def form_valid(self, form):
        """
        Overrides default django form_valid to pass extra context to send_email method
        """
        opts = {
            "use_https": self.request.is_secure(),
            "token_generator": self.token_generator,
            "from_email": self.from_email,
            "email_template_name": self.email_template_name,
            "subject_template_name": self.subject_template_name,
            "request": self.request,
            "html_email_template_name": self.html_email_template_name,
            "extra_email_context": self.get_extra_email_context(),
        }
        form.save(**opts)
        return HttpResponseRedirect(self.get_success_url())


@method_decorator(never_cache, name="dispatch")
@method_decorator(login_required, name="dispatch")
class TWOFASetupView(TwoFactorSetupView):
    def dispatch(self, request, *args, **kwargs):
        # The parent view only checks this on GET. Finishing the setup verifies
        # the session, so a second device would bypass the existing one.
        if default_device(request.user):
            return self.redirect_user_with_device()

        # An open session is not enough to add a device, it would lock out the
        # owner of the account. Logging in elevates the session.
        if not request.is_elevated():
            if request.method == "POST":
                request.session[TWOFA_SETUP_RESUME_SESSION_KEY] = True
            return redirect_to_elevate(request.get_full_path())

        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        # The elevate page returns here with a GET, which normally starts over
        # with a new secret. The one the user already scanned must keep working.
        if request.session.pop(TWOFA_SETUP_RESUME_SESSION_KEY, False):
            return self.render_goto_step(self.steps.current)
        return super().get(request, *args, **kwargs)

    def redirect_user_with_device(self):
        if self.request.user.is_verified():
            return redirect(self.get_success_url())

        # The default success page is only for verified sessions.
        if has_passed_two_factor(self.request):
            return redirect(self.get_redirect_url() or "users:account")

        # The session predates the device, only logging in again verifies it.
        # Any other page may send the user back here if 2FA is enforced.
        logout(self.request)
        messages.info(
            self.request,
            _(
                "Two-factor authentication is already enabled for your account. Log in again with your verification code."
            ),
        )
        return login_redirect_view(self.request)

    def get_issuer(self):
        return get_current_site(self.request).name

    def get_context_data(self, form, **kwargs):
        context = super().get_context_data(form, **kwargs)
        if self.steps.current == "generator":
            try:
                username = self.request.user.get_username()
            except AttributeError:
                username = self.request.user.username

            otpauth_url = get_otpauth_url(
                accountname=username,
                issuer=self.get_issuer(),
                secret=context["secret_key"],
                digits=totp_digits(),
            )
            context.update(
                {
                    "otpauth_url": otpauth_url,
                }
            )

        return context


@method_decorator(
    ratelimit(key="user", rate=settings.DEFAULT_RATE_LIMIT, method="POST"),
    name="dispatch",
)
@method_decorator(login_required, name="dispatch")
class TWOFADisableView(ElevateMixin, TwoFactorDisableView):
    """
    View for disabling two-factor for a user's account.
    """

    template_name = "two_factor/profile/disable.html"
    success_url = reverse_lazy("users:account")
    form_class = Disable2FAConfirmationForm


@method_decorator(
    permission_required(change_user_perm, raise_exception=True), name="dispatch"
)
class TWOFAAdminDisableView(ElevateMixin, FormView):
    """
    View for PasswordForm to confirm the Disable 2FA process on wagtail admin.
    """

    form_class = Disable2FAConfirmationForm
    template_name = "two_factor/admin/disable.html"
    user = None

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        # store the user from url for redirecting to the same user's account edit page
        self.user = get_object_or_404(User, pk=self.kwargs.get("user_id"))
        return kwargs

    def form_valid(self, form):
        for device in devices_for_user(self.user):
            device.delete()
        return redirect(self.get_success_url())

    def get_success_url(self):
        return reverse("wagtailusers_users:edit", args=[self.user.id])

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["user"] = self.user
        return ctx


def mfa_failure_view(
    request, reason, template_name="two_factor/core/two_factor_required.html"
):
    """Renders a template asking the user to setup 2FA.

    Used by hypha.apply.users.middlewares.TwoFactorAuthenticationMiddleware,
    if ENFORCE_TWO_FACTOR is enabled.
    """
    ctx = {
        "reason": reason,
    }
    return render(request, template_name, ctx)


class BackupTokensView(ElevateMixin, TwoFactorBackupTokensView):
    success_url = "users:backup_tokens"


class PasswordResetConfirmView(DjPasswordResetConfirmView):
    redirect_field_name = "next"
    template_name = "users/password_reset/confirm.html"
    post_reset_login = True
    post_reset_login_backend = settings.CUSTOM_AUTH_BACKEND
    success_url = reverse_lazy("users:account")
    token_generator = PasswordResetLinkTokenGenerator()

    def get_success_url(self) -> str:
        if next_path := get_redirect_url(self.request, self.redirect_field_name):
            return next_path
        return super().get_success_url()

    def form_valid(self, form):
        if not default_device(self.user):
            return super().form_valid(form)

        # The emailed link does not replace the 2FA code. Save the password but
        # have the user log in with it, the login view asks for the code.
        self.post_reset_login = False
        super().form_valid(form)

        # The login view redirects users that are already logged in, possibly
        # to another account.
        logout(self.request)
        messages.success(
            self.request,
            _("Your password has been changed. Log in with your new password."),
        )
        if next_path := get_redirect_url(self.request, self.redirect_field_name):
            return redirect_to_login(next_path, login_url="users:login")
        return redirect("users:login")

    def get_context_data(self, **kwargs: Any) -> Any:
        context = super().get_context_data(**kwargs)
        redirect_url = get_redirect_url(self.request, self.redirect_field_name)
        context["redirect_url"] = redirect_url
        # Used on the invalid link page, to request a new link.
        password_reset_url = reverse("users:password_reset")
        if redirect_url:
            query = urlencode({self.redirect_field_name: redirect_url})
            password_reset_url = f"{password_reset_url}?{query}"
        context["password_reset_url"] = password_reset_url
        return context

    @method_decorator(sensitive_post_parameters())
    @method_decorator(never_cache)
    def dispatch(self, *args, **kwargs):
        self.validlink = False
        self.user = self.get_user(kwargs["uidb64"])

        if self.user is not None:
            token = kwargs["token"]
            if token == self.reset_url_token:
                session_token = self.request.session.get(INTERNAL_RESET_SESSION_TOKEN)
                if self.token_generator.check_token(self.user, session_token):
                    # If the token is valid, display the password reset form.
                    self.validlink = True
                    return super().dispatch(*args, **kwargs)
            else:
                if self.token_generator.check_token(self.user, token):
                    # Store the token in the session and redirect to the
                    # password reset form at a URL without the token. That
                    # avoids the possibility of leaking the token in the
                    # HTTP Referer header.
                    self.request.session[INTERNAL_RESET_SESSION_TOKEN] = token
                    redirect_url = self.request.path.replace(
                        token, self.reset_url_token
                    )

                    # Add handler for '?next' redirect parameter.
                    if next_path := get_redirect_url(
                        self.request, self.redirect_field_name
                    ):
                        redirect_url = f"{redirect_url}?next={next_path}"

                    return HttpResponseRedirect(redirect_url)

        # Display the "Password reset unsuccessful" page.
        return self.render_to_response(self.get_context_data())


@method_decorator(
    ratelimit(key="ip", rate=settings.DEFAULT_RATE_LIMIT, method="POST"),
    name="dispatch",
)
@method_decorator(
    ratelimit(key=email_ratelimit_key, rate=settings.DEFAULT_RATE_LIMIT, method="POST"),
    name="dispatch",
)
class PasswordLessLoginSignupView(FormView):
    """This view is used to collect the email address for passwordless login/signup.

    If the email address is already associated with an account, an email is sent. If not,
    if the registration is enabled an email is sent, to allow the user to create an account.

    NOTE: This view should never expose whether an email address is associated with an account.
    """

    template_name = "users/passwordless_login_signup.html"
    redirect_field_name = "next"
    http_method_names = ["get", "post"]
    form_class = PasswordlessAuthForm

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(settings.LOGIN_REDIRECT_URL)

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        ctx = super().get_context_data(**kwargs)
        if self.request.htmx:
            ctx["base_template"] = "includes/_partial-main.html"
        else:
            ctx["base_template"] = "base-apply.html"
        ctx["redirect_url"] = get_redirect_url(self.request, self.redirect_field_name)
        return ctx

    def post(self, request):
        form = self.get_form()
        if form.is_valid():
            service = PasswordlessAuthService(
                request,
                redirect_field_name=self.redirect_field_name,
                extended_session=form.cleaned_data.get("remember_me", False),
            )

            email = form.cleaned_data["email"]
            service.initiate_login_signup(email=email)

            return TemplateResponse(
                self.request,
                "users/passwordless_login_signup_sent.html",
                self.get_context_data(),
            )
        else:
            return self.render_to_response(self.get_context_data(form=form))


class PasswordlessLoginView(LoginView):
    """This view is used to capture the passwordless login token and log the user in.

    If the token is valid, the user is shown a confirmation page requiring a click
    before login is completed. This prevents link-preview bots (e.g. MS Outlook's
    MicrosoftPreview) from consuming the one-time token on a GET request.

    This view inherits from LoginView to reuse the 2FA views, if a mfa device is added
    to the user.
    """

    def get(self, request, uidb64, token, *args, **kwargs):
        if PasswordlessLoginTokenGenerator().resolve(uidb64, token):
            # Token is valid — show a confirmation page that requires a POST to
            # complete login. This prevents link-preview bots from consuming
            # the token before the user clicks it.
            return render(
                request,
                "users/activation/confirm.html",
                {
                    "remember_me": "remember-me" in request.GET,
                    "next": request.GET.get(self.redirect_field_name, ""),
                },
            )

        return render(request, "users/activation/invalid.html")

    def post(self, request, uidb64, token, *args, **kwargs):
        # If the wizard management form is present in POST data, we are in the
        # MFA step (user confirmed the link and is now submitting their OTP).
        # Delegate to the parent WizardView which handles the OTP form.
        # We check for the management form rather than just self.storage.authenticated_user
        # because stale session data could have authenticated_user set from a previous
        # incomplete MFA flow, causing a SuspiciousOperation crash when the user
        # submits a fresh confirmation POST (which has no management form).
        management_form = WizardManagementForm(request.POST, prefix=self.prefix)
        if management_form.is_valid() and self.storage.authenticated_user:
            return super().post(request, *args, **kwargs)

        # Initial confirmation POST — validate token and log the user in.
        user = PasswordlessLoginTokenGenerator().resolve(uidb64, token)
        if user:
            user.backend = settings.CUSTOM_AUTH_BACKEND

            if request.POST.get("remember_me"):
                self.request.session.set_expiry(settings.SESSION_COOKIE_AGE_LONG)

            if default_device(user):
                # User has MFA — store details and redirect to OTP step.
                self.storage.reset()
                self.storage.authenticated_user = user
                self.storage.data["authentication_time"] = int(time.time())
                return self.render_goto_step("token")

            login(request, user)

            if redirect_url := get_redirect_url(request, self.redirect_field_name):
                return redirect(redirect_url)

            return redirect("dashboard:dashboard")

        return render(request, "users/activation/invalid.html")


class PasswordlessSignupView(TemplateView):
    """This view is used to capture the passwordless signup token and create the account.

    On GET the token is validated but the account is NOT created yet. A confirmation
    page is shown requiring a click before account creation completes. This prevents
    link-preview bots (e.g. MS Outlook's MicrosoftPreview) from consuming the
    one-time token before the user clicks it.

    If the token is invalid, the user is shown the invalid token page.
    """

    redirect_field_name = "next"

    def get(self, request, *args, **kwargs):
        if PasswordlessSignupTokenGenerator().resolve(
            kwargs.get("uidb64"), kwargs.get("token")
        ):
            return render(
                request,
                "users/activation/confirm.html",
                {
                    "is_signup": True,
                    "remember_me": "remember-me" in request.GET,
                    "next": request.GET.get(self.redirect_field_name, ""),
                },
            )

        return render(request, "users/activation/invalid.html")

    def post(self, request, *args, **kwargs):
        pending_signup = PasswordlessSignupTokenGenerator().resolve(
            kwargs.get("uidb64"), kwargs.get("token")
        )

        if pending_signup:
            user = User.objects.create(email=pending_signup.email, is_active=True)
            user.set_unusable_password()
            user.save()
            pending_signup.delete()

            if request.POST.get("remember_me"):
                self.request.session.set_expiry(settings.SESSION_COOKIE_AGE_LONG)

            user.backend = settings.CUSTOM_AUTH_BACKEND
            login(request, user)

            redirect_url = get_redirect_url(request, self.redirect_field_name)

            if redirect_url:
                return redirect(redirect_url)

            # If 2FA is enabled, redirect to setup page instead of dashboard
            if settings.ENFORCE_TWO_FACTOR:
                redirect_url = reverse("dashboard:dashboard")
                return redirect(reverse("two_factor:setup") + f"?next={redirect_url}")

            return redirect("dashboard:dashboard")

        return render(request, "users/activation/invalid.html")


@login_required
@require_POST
@ratelimit(key="user", rate=settings.DEFAULT_RATE_LIMIT)
def send_confirm_access_email_view(request):
    """Sends email with link to login in an elevated mode."""
    # Only the code sent last is valid, more of them are easier to guess.
    ConfirmAccessToken.objects.filter(user=request.user).delete()
    token_obj = ConfirmAccessToken.objects.create(
        user=request.user, token=generate_numeric_token()
    )
    email_context = {
        "token": token_obj.token,
        "username": request.user.email,
        "site": Site.find_for_request(request),
        "user": request.user,
        "timeout": humanize_timeout(settings.PASSWORDLESS_LOGIN_TIMEOUT),
    }
    subject = _("Confirmation code for {ORG_LONG_NAME}: {token}").format(
        ORG_LONG_NAME=settings.ORG_LONG_NAME, token=token_obj.token
    )
    email = MarkdownMail("users/emails/confirm_access.md")
    email.send(
        to=request.user.email,
        subject=subject,
        from_email=settings.DEFAULT_FROM_EMAIL,
        context=email_context,
    )
    return render(
        request,
        "users/partials/confirmation_code_sent.html",
        {"redirect_url": get_redirect_url(request, "next")},
    )


@never_cache
@login_required
@ratelimit(key="user", rate=settings.DEFAULT_RATE_LIMIT)
def elevate_check_code_view(request):
    """Checks if the code is correct and if so, elevates the user session."""
    token = request.POST.get("code")

    def validate_token_and_age(token):
        try:
            token_obj = ConfirmAccessToken.objects.get(user=request.user, token=token)
            token_age_in_seconds = (timezone.now() - token_obj.modified).total_seconds()
            if token_age_in_seconds <= settings.PASSWORDLESS_LOGIN_TIMEOUT:
                token_obj.delete()
                return True
        except ConfirmAccessToken.DoesNotExist:
            return False

    redirect_url = get_redirect_url(request, "next")
    if token and validate_token_and_age(token):
        grant_elevated_privileges(request)
        return HttpResponseClientRedirect(redirect_url)

    return render(
        request,
        "users/partials/confirmation_code_sent.html",
        {"error": True, "redirect_url": redirect_url},
    )


@login_required
@require_POST
@ratelimit(key="user", rate=settings.DEFAULT_RATE_LIMIT, method="POST")
def set_password_view(request):
    """Email a link that leads to the set password form.

    For users without a usable password: passwordless signups, users created
    in the Wagtail admin and applicants whose account was created when they
    submitted an application.
    """
    if not can_set_password(request.user):
        return HttpResponse(status=400)

    send_activation_email(
        user=request.user,
        site=Site.find_for_request(request),
        email_template="users/emails/set_password.txt",
        email_subject_template="users/emails/set_password_subject.txt",
        redirect_url=reverse("users:activate_password"),
    )
    return HttpResponse(_("✓ Check your email for password set link."))


@login_required
@require_POST
def logout_other_sessions_view(request):
    """Log out all sessions of the user except the current one."""
    for session in list(get_other_sessions(request)):
        session.delete()
    messages.success(request, _("You have been logged out of all other sessions."))
    return redirect("users:account")


@require_POST
def set_timezone_view(request: HttpRequest) -> HttpResponse:
    """Store the browser timezone in the session for use in login notifications."""
    tz_name = request.POST.get("user_timezone", "")
    if get_zoneinfo(tz_name):
        request.session["user_timezone"] = tz_name
    return HttpResponse(status=204)
