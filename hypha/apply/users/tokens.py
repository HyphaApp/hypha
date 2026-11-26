"""
Tokens for the one-time links Hypha sends by email.

Every link type has its own generator here. A generator knows its salt, the
setting that holds its timeout (exposed as ``TIMEOUT``), how to build the URL
kwargs for a link and how to resolve a link back to its object. Emails state
how long a link is valid with ``humanize_timeout(generator.TIMEOUT)``, so the
text always matches what the generator enforces.
"""

from django.apps import apps
from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core.signing import TimestampSigner
from django.utils.crypto import constant_time_compare
from django.utils.encoding import force_bytes, force_str
from django.utils.http import (
    base36_to_int,
    urlsafe_base64_decode,
    urlsafe_base64_encode,
)


class TimeoutMixin:
    """Expose the setting named by `timeout_setting` as `TIMEOUT` (seconds)."""

    timeout_setting: str

    @property
    def TIMEOUT(self) -> int:
        # Read on every access so settings overrides take effect.
        return getattr(settings, self.timeout_setting)


class LinkTokenGenerator(TimeoutMixin, PasswordResetTokenGenerator):
    """
    Base for links of the form `<uidb64>/<token>/`, where `uidb64` is the
    primary key of an instance of `model`.

    Subclasses set `key_salt`, `timeout_setting` and `model`, and override
    `_make_hash_value()` if the default (user based) hash does not fit.
    """

    key_salt: str
    # "app_label.ModelName", resolved lazily to avoid circular imports.
    model: str = settings.AUTH_USER_MODEL

    def check_token(self, user, token):
        """
        Check that a token is correct for a given object and not older than
        `TIMEOUT`.

        The argument is named `user`, as in Django's PasswordResetTokenGenerator,
        but it is whatever object `model` points to.
        """
        obj = user
        if not (obj and token):
            return False
        # Parse the token
        try:
            ts_b36, _ = token.split("-")
        except ValueError:
            return False

        try:
            ts = base36_to_int(ts_b36)
        except ValueError:
            return False

        # Check that the timestamp/uid has not been tampered with
        for secret in [self.secret, *self.secret_fallbacks]:
            if constant_time_compare(
                self._make_token_with_timestamp(obj, ts, secret),
                token,
            ):
                break
        else:
            return False

        # Check the timestamp is within limit.
        if (self._num_seconds(self._now()) - ts) > self.TIMEOUT:
            return False

        return True

    def make_url_kwargs(self, obj) -> dict[str, str]:
        """Return the `uidb64` and `token` URL kwargs for a link to `obj`."""
        return {
            "uidb64": urlsafe_base64_encode(force_bytes(obj.pk)),
            "token": self.make_token(obj),
        }

    def get_object(self, uidb64):
        """Return the object `uidb64` points to, or `None`."""
        if not uidb64:
            return None
        model = apps.get_model(self.model)
        try:
            return model._default_manager.get(
                pk=force_str(urlsafe_base64_decode(uidb64))
            )
        except (TypeError, ValueError, OverflowError, model.DoesNotExist):
            return None

    def resolve(self, uidb64, token):
        """Return the object of a valid, unexpired link, or `None`."""
        obj = self.get_object(uidb64)
        if obj is not None and self.check_token(obj, token):
            return obj
        return None


class PasswordResetLinkTokenGenerator(LinkTokenGenerator):
    """
    Token for password reset links.

    Uses Django's salt and hash value, so it accepts links made by Django's
    default_token_generator.
    """

    # Django's own salt, so tokens from default_token_generator stay valid.
    key_salt = "django.contrib.auth.tokens.PasswordResetTokenGenerator"
    timeout_setting = "PASSWORD_RESET_TIMEOUT"


class ActivationTokenGenerator(LinkTokenGenerator):
    """
    Token for account activation and set password links.

    Has its own salt, so a password reset token can not be used as an
    activation link (or the other way around) and outlive its own timeout.
    """

    key_salt = "hypha.apply.users.tokens.ActivationTokenGenerator"
    timeout_setting = "PASSWORD_ACTIVATION_TIMEOUT"


class PasswordlessLoginTokenGenerator(LinkTokenGenerator):
    """Token for passwordless login links."""

    key_salt = "hypha.apply.users.tokens.PasswordlessLoginTokenGenerator"
    timeout_setting = "PASSWORDLESS_LOGIN_TIMEOUT"


class PasswordlessSignupTokenGenerator(LinkTokenGenerator):
    """Token for passwordless signup links, pointing at a PendingSignup."""

    # Shares the login salt, kept so links already sent stay valid.
    key_salt = "hypha.apply.users.tokens.PasswordlessLoginTokenGenerator"
    timeout_setting = "PASSWORDLESS_SIGNUP_TIMEOUT"
    model = "users.PendingSignup"

    def _make_hash_value(self, user, timestamp):
        """
        Hash the signup request's primary key, email, and some user state
        that's sure to change after a signup is completed produce a token that is
        invalidated when it's used.

        The token field and modified field will be updated after creating or
        updating the signup request.

        Failing those things, settings.PASSWORDLESS_SIGNUP_TIMEOUT eventually
        invalidates the token.

        Running this data through salted_hmac() prevents password cracking
        attempts using the reset token, provided the secret isn't compromised.
        """
        # Truncate microseconds so that tokens are consistent even if the
        # database doesn't support microseconds.
        modified_timestamp = user.modified.replace(microsecond=0, tzinfo=None)
        return f"{user.pk}{user.token}{modified_timestamp}{timestamp}{user.email}"


class CoApplicantInviteTokenGenerator(LinkTokenGenerator):
    """Token for co-applicant invite links, pointing at a CoApplicantInvite.

    The token is bound to the address the invite is sent to: the matching
    account's own address if there is one, else the invited address. Accepting
    logs that account in, so the token must only work for the inbox it was
    sent to.
    """

    key_salt = "hypha.apply.users.tokens.CoApplicantInviteTokenGenerator"
    timeout_setting = "COAPPLICANT_INVITE_TIMEOUT"
    model = "funds.CoApplicantInvite"

    def __init__(self, recipient_email: str | None = None) -> None:
        self.recipient_email = recipient_email
        super().__init__()

    def _make_hash_value(self, invite, timestamp):
        """
        Hash the invite's primary key, submission id and recipient email address
        together with the timestamp, so the token is only valid for this
        specific invite.

        Also hash `invited_at` and `responded_on`. A re-invite sets a new
        `invited_at`, so only the link in the latest email works, and a
        response (accept or reject) sets `responded_on`, so a link can not be
        used again after the invite is re-sent.

        Failing those things, settings.COAPPLICANT_INVITE_TIMEOUT eventually
        invalidates the token.

        Running this data through salted_hmac() prevents password cracking
        attempts using the token, provided the secret isn't compromised.
        """
        if not self.recipient_email:
            raise ValueError("An invite token needs the recipient email.")

        # Truncate microseconds so that tokens are consistent even if the
        # database doesn't support microseconds.
        def _ts(value):
            return "" if value is None else value.replace(microsecond=0, tzinfo=None)

        return (
            f"{invite.pk}{invite.submission_id}"
            f"{_ts(invite.invited_at)}{_ts(invite.responded_on)}"
            f"{timestamp}{self.recipient_email}"
        )


class EmailChangeTokenGenerator(TimeoutMixin):
    """
    Token for email change confirmation links, of the form `<token>/`.

    The new address is not stored anywhere, so it travels in the link as a
    signed payload. The payload binds the change to the user *and* to their
    current email. Binding the pk stops a token issued for one account being
    replayed against another, and binding the current email stops it being
    used again: once the change is applied it no longer matches.

    Not a LinkTokenGenerator: the token carries a payload, so checking it
    returns the new address (`get_updated_email()`) rather than True/False.
    """

    key_salt = "hypha.users.email_change.confirm"
    timeout_setting = "EMAIL_CHANGE_TIMEOUT"

    def _signer(self):
        return TimestampSigner(salt=self.key_salt)

    def make_token(self, user, updated_email) -> str:
        return self._signer().sign_object(
            {
                "pk": user.pk,
                "current_email": user.email,
                "updated_email": updated_email,
            }
        )

    def get_updated_email(self, user, token):
        """
        Return the new email address if the token is valid for `user`,
        otherwise `None`.

        The token must be unexpired, issued for this user and issued against
        the email they still hold.
        """
        if not (user and token):
            return None

        try:
            payload = self._signer().unsign_object(token, max_age=self.TIMEOUT)
        except Exception:
            # Bad or expired signature, or a payload that does not decode.
            return None

        if not isinstance(payload, dict):
            return None

        if payload.get("pk") != user.pk:
            return None

        if payload.get("current_email") != user.email:
            return None

        return payload.get("updated_email") or None
