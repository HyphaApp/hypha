import pytest
from ddf import G
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils import timezone

from hypha.apply.funds.models.co_applicants import (
    CoApplicantInvite,
    CoApplicantInviteStatus,
    CoApplicantRole,
)
from hypha.apply.funds.tests.factories import ApplicationSubmissionFactory
from hypha.apply.users.models import PendingSignup
from hypha.apply.users.tests.factories import UserFactory

from ..tokens import (
    ActivationTokenGenerator,
    CoApplicantInviteTokenGenerator,
    EmailChangeTokenGenerator,
    PasswordlessLoginTokenGenerator,
    PasswordlessSignupTokenGenerator,
    PasswordResetLinkTokenGenerator,
)

# mark all test to use database
pytestmark = pytest.mark.django_db


def test_passwordless_login_token(time_machine, settings):
    """
    Test to check that the tokens are generated correctly and that they are valid
    for the correct amount of time.
    """
    settings.PASSWORDLESS_LOGIN_TIMEOUT = 60

    time_machine.move_to("2021-01-01 00:00:00", tick=False)
    # Create a token generator
    token_generator = PasswordlessLoginTokenGenerator()
    # Create a user
    user = UserFactory()
    # Create a token
    token = token_generator.make_token(user)

    # Check that the token is valid
    assert token_generator.check_token(user, token)

    # negative check
    assert token_generator.check_token(user, "invalid-token") is False

    # timeout check
    time_machine.shift(delta=62)
    assert token_generator.check_token(user, token) is False


def test_passwordless_signup_token(time_machine, settings):
    """
    Test to check that the tokens are generated correctly and that they are valid
    for the correct amount of time.
    """
    settings.PASSWORDLESS_SIGNUP_TIMEOUT = 60

    time_machine.move_to("2021-01-01 00:00:00", tick=False)

    # Create a token generator
    token_generator = PasswordlessSignupTokenGenerator()
    # Create a user
    signup_obj = G(PendingSignup)

    # Create a token
    token = token_generator.make_token(user=signup_obj)
    # Check that the token is valid
    assert token_generator.check_token(user=signup_obj, token=token)

    # negative check
    assert token_generator.check_token(signup_obj, "invalid-token") is False

    # timeout check
    time_machine.shift(delta=62)
    assert token_generator.check_token(signup_obj, token) is False


def test_activation_token_uses_activation_timeout(time_machine, settings):
    settings.PASSWORD_ACTIVATION_TIMEOUT = 60
    settings.PASSWORD_RESET_TIMEOUT = 3600

    time_machine.move_to("2021-01-01 00:00:00", tick=False)
    token_generator = ActivationTokenGenerator()
    user = UserFactory()
    token = token_generator.make_token(user)

    assert token_generator.check_token(user, token)

    time_machine.shift(delta=62)
    assert token_generator.check_token(user, token) is False


def test_activation_token_rejects_password_reset_tokens():
    """A reset token must not work as an activation link, or vice versa."""
    user = UserFactory()
    reset_token = PasswordResetLinkTokenGenerator().make_token(user)
    django_token = PasswordResetTokenGenerator().make_token(user)
    activation_token = ActivationTokenGenerator().make_token(user)

    assert ActivationTokenGenerator().check_token(user, reset_token) is False
    assert ActivationTokenGenerator().check_token(user, django_token) is False
    assert (
        PasswordResetLinkTokenGenerator().check_token(user, activation_token) is False
    )


def test_password_reset_token_accepts_django_tokens(time_machine, settings):
    """Reset links sent with Django's default generator must keep working."""
    settings.PASSWORD_RESET_TIMEOUT = 60

    time_machine.move_to("2021-01-01 00:00:00", tick=False)
    user = UserFactory()
    token = PasswordResetTokenGenerator().make_token(user)
    token_generator = PasswordResetLinkTokenGenerator()

    assert token_generator.check_token(user, token)

    time_machine.shift(delta=62)
    assert token_generator.check_token(user, token) is False


def test_timeout_follows_setting(settings):
    settings.PASSWORD_RESET_TIMEOUT = 11
    settings.PASSWORD_ACTIVATION_TIMEOUT = 22
    settings.PASSWORDLESS_LOGIN_TIMEOUT = 33
    settings.PASSWORDLESS_SIGNUP_TIMEOUT = 44
    settings.COAPPLICANT_INVITE_TIMEOUT = 55
    settings.EMAIL_CHANGE_TIMEOUT = 66

    assert PasswordResetLinkTokenGenerator().TIMEOUT == 11
    assert ActivationTokenGenerator().TIMEOUT == 22
    assert PasswordlessLoginTokenGenerator().TIMEOUT == 33
    assert PasswordlessSignupTokenGenerator().TIMEOUT == 44
    assert CoApplicantInviteTokenGenerator().TIMEOUT == 55
    assert EmailChangeTokenGenerator().TIMEOUT == 66


def test_resolve_user_link(time_machine, settings):
    settings.PASSWORDLESS_LOGIN_TIMEOUT = 60

    time_machine.move_to("2021-01-01 00:00:00", tick=False)
    token_generator = PasswordlessLoginTokenGenerator()
    user = UserFactory()
    kwargs = token_generator.make_url_kwargs(user)

    assert token_generator.resolve(**kwargs) == user
    assert token_generator.resolve(kwargs["uidb64"], "invalid-token") is None
    assert token_generator.resolve("not-base64!", kwargs["token"]) is None
    assert token_generator.resolve(None, kwargs["token"]) is None

    other_kwargs = token_generator.make_url_kwargs(UserFactory())
    assert token_generator.resolve(other_kwargs["uidb64"], kwargs["token"]) is None

    time_machine.shift(delta=62)
    assert token_generator.resolve(**kwargs) is None


def test_resolve_pending_signup_link():
    token_generator = PasswordlessSignupTokenGenerator()
    signup_obj = G(PendingSignup)

    assert token_generator.resolve(**token_generator.make_url_kwargs(signup_obj)) == (
        signup_obj
    )


def test_resolve_coapplicant_invite_link(time_machine, settings):
    settings.COAPPLICANT_INVITE_TIMEOUT = 60

    time_machine.move_to("2021-01-01 00:00:00", tick=False)
    token_generator = CoApplicantInviteTokenGenerator("invited@example.com")
    invite = CoApplicantInvite.objects.create(
        submission=ApplicationSubmissionFactory(),
        invited_user_email="invited@example.com",
        role=CoApplicantRole.EDIT,
    )
    kwargs = token_generator.make_url_kwargs(invite)

    assert token_generator.resolve(**kwargs) == invite

    time_machine.shift(delta=62)
    assert token_generator.resolve(**kwargs) is None


def _make_invite():
    return CoApplicantInvite.objects.create(
        submission=ApplicationSubmissionFactory(),
        invited_user_email="invited@example.com",
        role=CoApplicantRole.EDIT,
        invited_at=timezone.now(),
    )


def test_coapplicant_invite_link_invalid_after_reinvite(time_machine):
    time_machine.move_to("2021-01-01 00:00:00", tick=False)
    token_generator = CoApplicantInviteTokenGenerator("invited@example.com")
    invite = _make_invite()
    old_kwargs = token_generator.make_url_kwargs(invite)

    # Same as co_applicant_re_invite_view.
    time_machine.shift(delta=60)
    invite.status = CoApplicantInviteStatus.PENDING
    invite.invited_at = timezone.now()
    invite.save(update_fields=["status", "invited_at"])
    new_kwargs = token_generator.make_url_kwargs(invite)

    assert token_generator.resolve(**old_kwargs) is None
    assert token_generator.resolve(**new_kwargs) == invite


def test_coapplicant_invite_link_invalid_after_response():
    token_generator = CoApplicantInviteTokenGenerator("invited@example.com")
    invite = _make_invite()
    kwargs = token_generator.make_url_kwargs(invite)

    invite.respond(CoApplicantInviteStatus.REJECTED)
    invite.status = CoApplicantInviteStatus.PENDING
    invite.save(update_fields=["status"])

    assert token_generator.resolve(**kwargs) is None


def test_link_tokens_are_not_interchangeable():
    user = UserFactory()
    token = PasswordlessLoginTokenGenerator().make_token(user)

    assert ActivationTokenGenerator().check_token(user, token) is False
    assert PasswordResetLinkTokenGenerator().check_token(user, token) is False


class TestEmailChangeToken:
    def test_valid_token_returns_updated_email(self):
        user = UserFactory()
        token_generator = EmailChangeTokenGenerator()
        token = token_generator.make_token(user, "new@example.com")

        assert token_generator.get_updated_email(user, token) == "new@example.com"

    def test_token_for_other_user_is_invalid(self):
        user = UserFactory()
        token_generator = EmailChangeTokenGenerator()
        token = token_generator.make_token(user, "new@example.com")

        assert token_generator.get_updated_email(UserFactory(), token) is None

    def test_token_is_invalid_once_current_email_changed(self):
        user = UserFactory()
        token_generator = EmailChangeTokenGenerator()
        token = token_generator.make_token(user, "new@example.com")
        user.email = "new@example.com"

        assert token_generator.get_updated_email(user, token) is None

    def test_expired_token_is_invalid(self, time_machine, settings):
        settings.EMAIL_CHANGE_TIMEOUT = 60
        time_machine.move_to("2021-01-01 00:00:00", tick=False)
        user = UserFactory()
        token_generator = EmailChangeTokenGenerator()
        token = token_generator.make_token(user, "new@example.com")

        time_machine.shift(delta=62)
        assert token_generator.get_updated_email(user, token) is None

    def test_tampered_token_is_invalid(self):
        user = UserFactory()
        token_generator = EmailChangeTokenGenerator()
        token = token_generator.make_token(user, "new@example.com")

        assert token_generator.get_updated_email(user, token + "x") is None
        assert token_generator.get_updated_email(user, "") is None
