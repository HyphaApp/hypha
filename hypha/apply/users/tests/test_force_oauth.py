"""Tests for SOCIAL_AUTH_FORCE_OAUTH_DOMAINS, users that must log in with OAuth."""

import json
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.views import INTERNAL_RESET_SESSION_TOKEN
from django.core import mail
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from social_core.backends.google import GoogleOAuth2

from ..models import PendingSignup
from ..passkey_views import SESSION_CHALLENGE_KEY_AUTH, SESSION_CHALLENGE_KEY_REGISTER
from ..tokens import (
    ActivationTokenGenerator,
    EmailChangeTokenGenerator,
    PasswordlessLoginTokenGenerator,
    PasswordlessSignupTokenGenerator,
    PasswordResetLinkTokenGenerator,
)
from ..utils import get_required_oauth_providers, oauth_required_message
from ..views import can_set_password
from .factories import (
    OAuthUserFactory,
    UserFactory,
)
from .test_oauth_access import fake_google_auth_complete
from .test_passkey_views import (
    AUTH_COMPLETE_URL,
    CRED_ID,
    PASSKEY_LIST_URL,
    PUBKEY,
    REGISTER_BEGIN_URL,
    REGISTER_COMPLETE_URL,
    force_elevated,
    make_passkey,
    set_challenge,
)

GOOGLE_BACKEND = "social_core.backends.google.GoogleOAuth2"
PASSWORD = "defaultpassword"
MESSAGE = "Users with an @email.com email address must log in with Google."

# UserFactory creates users with an @email.com address.
force_oauth = override_settings(
    SOCIAL_AUTH_FORCE_OAUTH_DOMAINS=["email.com"],
    SOCIAL_AUTH_GOOGLE_OAUTH2_KEY="google-key",
    SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET="google-secret",
    SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=["email.com"],
    SOCIAL_AUTH_OKTA_OAUTH2_KEY="",
    SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS=["email.com"],
    RATELIMIT_ENABLE=False,
    SEND_MESSAGES=True,
)


@force_oauth
class TestGetRequiredOAuthProviders(SimpleTestCase):
    def test_domain_is_case_insensitive(self):
        self.assertEqual(get_required_oauth_providers("a@EMAIL.com"), ["Google"])
        with override_settings(
            SOCIAL_AUTH_FORCE_OAUTH_DOMAINS=["Email.com"],
            SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=["Email.com"],
        ):
            self.assertEqual(get_required_oauth_providers("a@email.com"), ["Google"])

    def test_other_domains(self):
        for email in ["a@example.com", "a@sub.email.com", "a@notemail.com", "", "a"]:
            with self.subTest(email=email):
                self.assertEqual(get_required_oauth_providers(email), [])

    def test_provider_is_not_fully_configured(self):
        """Nobody could log in, so the other login methods must keep working."""
        google = {
            "SOCIAL_AUTH_GOOGLE_OAUTH2_KEY": "google-key",
            "SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET": "google-secret",
        }
        okta = {
            "SOCIAL_AUTH_OKTA_OAUTH2_KEY": "okta-key",
            "SOCIAL_AUTH_OKTA_OAUTH2_SECRET": "okta-secret",
            "SOCIAL_AUTH_OKTA_OAUTH2_API_URL": "https://example.okta.com/oauth2",
        }
        nothing = dict.fromkeys([*google, *okta], "")
        for provider in [google, okta]:
            for missing in provider:
                with (
                    self.subTest(missing=missing),
                    override_settings(**{**nothing, **provider, missing: ""}),
                ):
                    self.assertEqual(get_required_oauth_providers("a@email.com"), [])

    def test_provider_does_not_accept_the_domain(self):
        with override_settings(
            SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=["example.com"]
        ):
            self.assertEqual(get_required_oauth_providers("a@email.com"), [])

    def test_empty_whitelist_accepts_all_domains(self):
        with override_settings(SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=[]):
            self.assertEqual(get_required_oauth_providers("a@email.com"), ["Google"])

    def test_several_providers(self):
        with override_settings(
            SOCIAL_AUTH_OKTA_OAUTH2_KEY="okta-key",
            SOCIAL_AUTH_OKTA_OAUTH2_SECRET="okta-secret",
            SOCIAL_AUTH_OKTA_OAUTH2_API_URL="https://example.okta.com/oauth2",
        ):
            self.assertEqual(
                get_required_oauth_providers("a@email.com"), ["Google", "Okta"]
            )
            self.assertIn("Google or Okta", oauth_required_message("a@email.com"))


@force_oauth
class TestForcedUser(TestCase):
    def setUp(self):
        self.user = UserFactory()

    def test_password_is_unusable_but_kept(self):
        self.assertFalse(self.user.has_usable_password())
        self.assertFalse(can_set_password(self.user))
        with override_settings(SOCIAL_AUTH_FORCE_OAUTH_DOMAINS=[]):
            self.assertTrue(self.user.has_usable_password())

    # The login mail needs a real request, which `client.login()` does not make.
    @override_settings(SEND_MESSAGES=False)
    def test_open_password_session_ends(self):
        with override_settings(SOCIAL_AUTH_FORCE_OAUTH_DOMAINS=[]):
            self.assertTrue(
                self.client.login(username=self.user.email, password=PASSWORD)
            )
            response = self.client.get(reverse("users:account"))
            self.assertEqual(response.status_code, 200)

        response = self.client.get(reverse("users:account"))
        self.assertRedirects(
            response,
            f"{reverse(settings.LOGIN_URL)}?next={reverse('users:account')}",
        )

    def test_can_not_set_password(self):
        user = OAuthUserFactory()
        self.client.force_login(user, backend=GOOGLE_BACKEND)
        response = self.client.post(reverse("users:set_user_password"))
        self.assertEqual(response.status_code, 400)
        response = self.client.get(reverse("users:activate_password"))
        self.assertRedirects(response, reverse("users:account"))

    @mock.patch.object(GoogleOAuth2, "auth_complete", fake_google_auth_complete)
    def test_oauth_login_works(self):
        user = UserFactory(email="staff@email.com")
        self.client.get(reverse("social:complete", args=["google-oauth2"]))
        response = self.client.get(reverse("users:account"))
        self.assertEqual(response.wsgi_request.user, user)


@force_oauth
class TestForcedUserLoginForms(TestCase):
    def setUp(self):
        self.user = UserFactory()

    def test_password_login(self):
        response = self.client.post(
            reverse("users:login"),
            {
                "auth-username": self.user.email,
                "auth-password": PASSWORD,
                "login_view-current_step": "auth",
            },
        )
        self.assertContains(response, MESSAGE)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(mail.outbox, [])

    def test_passwordless(self):
        """Same answer whether or not there is an account."""
        for email in [self.user.email, "nobody@email.com"]:
            with (
                self.subTest(email=email),
                override_settings(ENABLE_PUBLIC_SIGNUP=True),
            ):
                response = self.client.post(
                    reverse("users:passwordless_login_signup"), {"email": email}
                )
                self.assertContains(response, MESSAGE)
                self.assertEqual(mail.outbox, [])
        self.assertFalse(PendingSignup.objects.exists())

    def test_password_reset(self):
        response = self.client.post(
            reverse("users:password_reset"), {"email": self.user.email}
        )
        self.assertContains(response, MESSAGE)
        self.assertEqual(mail.outbox, [])


@force_oauth
class TestForcedUserLinks(TestCase):
    """Links that were sent before OAuth was required, or by other features."""

    def setUp(self):
        self.user = UserFactory()

    def assert_sent_to_login(self, url):
        next_url = "/apply/submissions/?a=1"
        login_url = f"{reverse(settings.LOGIN_URL)}?next=/apply/submissions/%3Fa%3D1"
        for method in [self.client.get, self.client.post]:
            with self.subTest(url=url, method=method.__name__):
                response = method(f"{url}?next={next_url}")
                self.assertRedirects(response, login_url, fetch_redirect_response=False)
                self.assertContains(self.client.get(login_url), MESSAGE)
                self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(mail.outbox, [])

    def make_url(self, name, generator, obj):
        return reverse(f"users:{name}", kwargs=generator().make_url_kwargs(obj))

    def test_activation(self):
        self.assert_sent_to_login(
            self.make_url("activate", ActivationTokenGenerator, self.user)
        )

    def test_passwordless_login(self):
        self.assert_sent_to_login(
            self.make_url(
                "do_passwordless_login", PasswordlessLoginTokenGenerator, self.user
            )
        )

    def test_passwordless_signup(self):
        pending = PendingSignup.objects.create(email="new@email.com", token="token123")
        self.assert_sent_to_login(
            self.make_url(
                "do_passwordless_signup", PasswordlessSignupTokenGenerator, pending
            )
        )
        self.assertFalse(get_user_model().objects.filter(email=pending.email).exists())

    def test_password_reset_confirm(self):
        kwargs = PasswordResetLinkTokenGenerator().make_url_kwargs(self.user)
        self.assert_sent_to_login(
            reverse("users:password_reset_confirm", kwargs=kwargs)
        )

        # The form itself, opened before OAuth was required.
        session = self.client.session
        session[INTERNAL_RESET_SESSION_TOKEN] = kwargs["token"]
        session.save()
        kwargs["token"] = "set-password"
        self.assert_sent_to_login(
            reverse("users:password_reset_confirm", kwargs=kwargs)
        )

    def test_invalid_link_does_not_redirect(self):
        kwargs = PasswordlessLoginTokenGenerator().make_url_kwargs(self.user)
        kwargs["token"] = "bad-token"
        response = self.client.get(
            reverse("users:do_passwordless_login", kwargs=kwargs)
        )
        self.assertTemplateUsed(response, "users/activation/invalid.html")

    def test_already_logged_in_user_continues_to_next(self):
        self.client.force_login(self.user, backend=GOOGLE_BACKEND)
        # Logging in changes `last_login`, which invalidates older links.
        self.user.refresh_from_db()
        url = self.make_url("activate", ActivationTokenGenerator, self.user)
        response = self.client.get(f"{url}?next=/apply/")
        self.assertRedirects(response, "/apply/", fetch_redirect_response=False)

    # The login mail needs a real request, which `force_login()` does not make.
    @override_settings(SEND_MESSAGES=False)
    def test_logged_in_as_someone_else(self):
        other = UserFactory(email="o'brien@example.com")
        self.client.force_login(other, backend=settings.CUSTOM_AUTH_BACKEND)
        url = self.make_url("activate", ActivationTokenGenerator, self.user)
        response = self.client.post(url)
        self.assertRedirects(
            response,
            reverse(settings.LOGIN_REDIRECT_URL),
            fetch_redirect_response=False,
        )
        # Still logged in. The message is escaped for use in a script.
        response = self.client.get(reverse("users:account"))
        self.assertEqual(response.wsgi_request.user, other)
        self.assertContains(response, "you are logged in as o\\u0027brien@example.com")


# The login mail needs a real request, which `force_login()` does not make.
@override_settings(SEND_MESSAGES=False)
@force_oauth
class TestChangeEmailToForcedDomain(TestCase):
    def setUp(self):
        self.user = UserFactory(email="someone@example.com")
        self.client.force_login(self.user, backend=settings.CUSTOM_AUTH_BACKEND)

    def test_profile_form(self):
        response = self.client.post(
            reverse("users:account"), {"full_name": "Someone", "email": "me@email.com"}
        )
        self.assertContains(response, MESSAGE)

    def test_link_sent_earlier(self):
        token = EmailChangeTokenGenerator().make_token(self.user, "me@email.com")
        url = reverse("users:confirm_email", kwargs={"token": token})
        for method in [self.client.get, self.client.post]:
            with self.subTest(method=method.__name__):
                response = method(url, follow=True)
                self.assertRedirects(response, reverse("users:account"))
                self.assertContains(response, MESSAGE)
                self.user.refresh_from_db()
                self.assertEqual(self.user.email, "someone@example.com")

    def test_forced_user_can_save_profile(self):
        user = UserFactory()
        self.client.force_login(user, backend=GOOGLE_BACKEND)
        response = self.client.post(
            reverse("users:account"), {"full_name": "New Name", "email": user.email}
        )
        self.assertRedirects(response, reverse("users:account"))
        user.refresh_from_db()
        self.assertEqual(user.full_name, "New Name")


@force_oauth
class TestForcedUserPasskeys(TestCase):
    def setUp(self):
        self.user = UserFactory()
        self.passkey = make_passkey(self.user, credential_id=CRED_ID, public_key=PUBKEY)

    @mock.patch("hypha.apply.users.passkey_views.verify_authentication_response")
    def test_login_is_refused(self, mock_verify):
        mock_verify.return_value = mock.MagicMock(new_sign_count=1)
        set_challenge(self.client, SESSION_CHALLENGE_KEY_AUTH)
        response = self.client.post(
            AUTH_COMPLETE_URL,
            data=json.dumps(
                {
                    "id": CRED_ID,
                    "rawId": CRED_ID,
                    "response": {
                        "clientDataJSON": "AAAA",
                        "authenticatorData": "AAAA",
                        "signature": "AAAA",
                    },
                }
            ),
            content_type="application/json",
        )
        mock_verify.assert_called_once()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": MESSAGE})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(mail.outbox, [])

    def test_registration_is_refused(self):
        force_elevated(self)
        self.client.force_login(self.user, backend=GOOGLE_BACKEND)
        set_challenge(self.client, SESSION_CHALLENGE_KEY_REGISTER)
        for url in [REGISTER_BEGIN_URL, REGISTER_COMPLETE_URL]:
            with self.subTest(url=url):
                response = self.client.post(
                    url, data="{}", content_type="application/json"
                )
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json(), {"error": MESSAGE})

    def test_list_explains_and_still_allows_delete(self):
        self.client.force_login(self.user, backend=GOOGLE_BACKEND)
        response = self.client.get(PASSKEY_LIST_URL)
        self.assertContains(response, MESSAGE)
        self.assertNotContains(response, REGISTER_BEGIN_URL)
        self.assertContains(
            response, reverse("users:passkey_delete", args=[self.passkey.pk])
        )
