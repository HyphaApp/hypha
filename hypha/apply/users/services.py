from typing import Optional

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.crypto import get_random_string
from django.utils.translation import gettext as _
from wagtail.models import Site

from hypha.core.mail import MarkdownMail

from .models import PendingSignup
from .tokens import PasswordlessLoginTokenGenerator, PasswordlessSignupTokenGenerator
from .utils import (
    emails_match,
    get_redirect_url,
    get_user_by_email,
    get_users_by_email,
    humanize_timeout,
    local_event_time,
    oauth_required_message,
)

User = get_user_model()


def send_passkey_notification(request, user, passkey_name, *, added):
    """Notify the user by email that a passkey was added to or removed from
    their account. Mirrors the login notification so the two feel consistent.

    Args:
        request: The current request (used for timezone and site resolution).
        user: The user whose account changed.
        passkey_name: Display name of the affected passkey.
        added: True if the passkey was added, False if it was removed.
    """
    if not settings.SEND_MESSAGES or not user.email:
        return

    if added:
        subject = _("A passkey was added to your %(org)s account") % {
            "org": settings.ORG_LONG_NAME
        }
        template = "users/emails/passkey_added_notification.md"
    else:
        subject = _("A passkey was removed from your %(org)s account") % {
            "org": settings.ORG_LONG_NAME
        }
        template = "users/emails/passkey_removed_notification.md"

    if settings.EMAIL_SUBJECT_PREFIX:
        subject = str(settings.EMAIL_SUBJECT_PREFIX) + str(subject)

    email = MarkdownMail(template)
    email.send(
        to=user.email,
        subject=subject,
        from_email=settings.DEFAULT_FROM_EMAIL,
        context={
            "user": user,
            "passkey_name": passkey_name,
            "event_time": local_event_time(request),
            "site": Site.find_for_request(request) if request else None,
            "ORG_EMAIL": settings.ORG_EMAIL,
        },
    )


def redirect_to_oauth_login(request, email, next_url=""):
    """
    Redirect someone that followed a link meant for `email`, an address that
    requires OAuth, to the login page and tell them why.
    """
    if request.user.is_authenticated:
        if emails_match(request.user.email, email):
            # Already logged in, with OAuth since nothing else is accepted.
            return redirect(next_url or settings.LOGIN_REDIRECT_URL)

        messages.warning(
            request,
            _(
                "The link is for {email}, but you are logged in as {current_email}. Log out and open the link again."
            ).format(email=email, current_email=request.user.email),
        )
        return redirect(settings.LOGIN_REDIRECT_URL)

    messages.warning(request, oauth_required_message(email))
    if next_url:
        return redirect_to_login(next_url)
    return redirect(settings.LOGIN_URL)


class PasswordlessAuthService:
    login_token_generator_class = PasswordlessLoginTokenGenerator
    signup_token_generator_class = PasswordlessSignupTokenGenerator

    next_url = None

    def __init__(
        self,
        request: HttpRequest,
        redirect_field_name: str = "next",
        extended_session: Optional[bool] = False,
    ) -> None:
        """The service utilized to handle passwordless auth requests.

        Determines if a user is logging in or signing up, and sends the appropriate magic links.

        Args:
            request: HttpRequest object.
            redirect_field: The name of a field containing the redirect URL.
            extended_session: Include the `remember-me` param in the magic link, defaults to False.
        """
        self.redirect_field_name = redirect_field_name
        self.next_url = get_redirect_url(request, self.redirect_field_name)
        self.extended_session = extended_session
        self.request = request
        self.site = Site.find_for_request(request)

    def _get_login_path(self, user):
        login_path = reverse(
            "users:do_passwordless_login",
            kwargs=self.login_token_generator_class().make_url_kwargs(user),
        )

        if params := self._get_url_params():
            login_path = f"{login_path}?{params}"

        return login_path

    def _get_signup_path(self, signup_obj):
        signup_path = reverse(
            "users:do_passwordless_signup",
            kwargs=self.signup_token_generator_class().make_url_kwargs(signup_obj),
        )

        if params := self._get_url_params():
            signup_path = f"{signup_path}?{params}"

        return signup_path

    def _get_url_params(self) -> None | str:
        """Gets a URL encoded string of params for the magic link

        Populates the redirect url & remember me params if they exist

        Returns:
            A url encoded string if params exist, `None` otherwise.
        """
        params = []

        # Utilized this instead of QueryDict to allow `remember-me` to not need a value.
        # Redundant to have a useless value (ie. `remember-me=1`) when the login view only checks for the key
        if self.next_url:
            params.append(f"next={self.next_url}")
        if self.extended_session:
            params.append("remember-me")

        if params:
            return "&".join(params)

        return None

    def send_login_email(self, user):
        login_path = self._get_login_path(user)
        timeout = humanize_timeout(self.login_token_generator_class().TIMEOUT)

        context = {
            "user": user,
            "is_active": user.is_active,
            "name": user.get_full_name(),
            "username": user.get_username(),
            "login_path": login_path,
            "timeout": timeout,
            "site": self.site,
        }

        subject = _("Log in to {user} at {ORG_LONG_NAME}").format(
            user=user.get_username(), ORG_LONG_NAME=settings.ORG_LONG_NAME
        )
        # Force subject to a single line to avoid header-injection issues.
        subject = "".join(subject.splitlines())

        email = MarkdownMail("users/emails/passwordless_login_email.md")
        email.send(
            to=user.email,
            subject=subject,
            from_email=settings.DEFAULT_FROM_EMAIL,
            context=context,
        )

    def send_new_account_login_email(self, signup_obj):
        signup_path = self._get_signup_path(signup_obj)
        timeout = humanize_timeout(self.signup_token_generator_class().TIMEOUT)

        context = {
            "signup_path": signup_path,
            "timeout": timeout,
            "site": self.site,
        }

        subject = _("Welcome to {ORG_LONG_NAME}").format(
            ORG_LONG_NAME=settings.ORG_LONG_NAME
        )
        # Force subject to a single line to avoid header-injection issues.
        subject = "".join(subject.splitlines())

        email = MarkdownMail("users/emails/passwordless_new_account_login.md")
        email.send(
            to=signup_obj.email,
            subject=subject,
            from_email=settings.DEFAULT_FROM_EMAIL,
            context=context,
        )

    def initiate_login_signup(self, email: str) -> None:
        """Send a passwordless login/signup email.

        If the user exists, send a login email. If the user does not exist, send a
        signup invite email.

        If several legacy accounts match, but none of them exactly, each one gets
        its own login email. A signup would only add yet another account.

        Args:
            email: Email address to send the email to.

        Returns:
            None
        """
        if user := get_user_by_email(email):
            self.send_login_email(user)
            return

        if users := get_users_by_email(email):
            for user in users:
                self.send_login_email(user)
            return

        # No account found and no public signup, do nothing.
        if not settings.ENABLE_PUBLIC_SIGNUP:
            return

        # Self registration is enabled
        signup_obj, _ = PendingSignup.objects.update_or_create(
            email=email,
            defaults={
                "token": get_random_string(32, "abcdefghijklmnopqrstuvwxyz0123456789")
            },
        )
        self.send_new_account_login_email(signup_obj)
