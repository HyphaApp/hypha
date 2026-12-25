from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from social_core.backends.google import GoogleOAuth2
from social_core.exceptions import AuthCanceled

from .factories import UserFactory


class TestOAuthAccess(TestCase):
    def login(self):
        email = "test@email.com"
        password = "password"
        user = UserFactory(email=email, password=password)
        logged_in = self.client.login(email=email, password=password)
        self.assertTrue(logged_in)
        return user

    def test_oauth_page_requires_login(self):
        """
        This checks that /account/oauth requires the user to be logged in
        """
        oauth_page = reverse("users:oauth")
        response = self.client.get(oauth_page, follow=True)
        self.assertRedirects(
            response,
            reverse(settings.LOGIN_URL) + "?next=" + reverse("users:oauth"),
            target_status_code=200,
        )

    @override_settings()
    def test_oauth_not_set_up(self):
        del settings.SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS

        self.login()
        response = self.client.get(reverse("users:oauth"), follow=True)
        self.assertEqual(response.status_code, 403)

    def test_oauth_user_email_not_whitelisted(self):
        self.login()
        response = self.client.get(reverse("users:oauth"), follow=True)
        self.assertEqual(response.status_code, 403)

    @override_settings(SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=["email.com"])
    def test_oauth_whitelisted_user_can_access_oauth_settings_page(self):
        """
        Checks that the test user can access the OAuth page as their email is whitelisted
        """
        self.login()

        response = self.client.get(reverse("users:oauth"), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Google OAuth")
        self.assertNotContains(response, "Disconnect Google OAuth")

        self.assertTemplateUsed(response, "users/oauth.html")

    @override_settings(
        SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=[],
        SOCIAL_AUTH_OKTA_OAUTH2_WHITELISTED_DOMAINS=["email.com"],
    )
    def test_oauth_okta_whitelisted_user_can_access_oauth_settings_page(self):
        """
        Checks that a user whose email is whitelisted for Okta (but not Google)
        can still access the OAuth page
        """
        self.login()

        response = self.client.get(reverse("users:oauth"), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "users/oauth.html")


@override_settings(
    SOCIAL_AUTH_GOOGLE_OAUTH2_KEY="google-key",
    SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET="google-secret",
    SOCIAL_AUTH_OKTA_OAUTH2_KEY="okta-key",
    SOCIAL_AUTH_OKTA_OAUTH2_SECRET="okta-secret",
    SOCIAL_AUTH_OKTA_OAUTH2_API_URL="https://example.okta.com/oauth2/default",
)
class TestOAuthLoginButtons(TestCase):
    """`social:begin` only accepts POST since social-auth-app-django 6.0."""

    def test_begin_rejects_get(self):
        response = self.client.get(reverse("social:begin", args=["google-oauth2"]))
        self.assertEqual(response.status_code, 405)

    def test_begin_redirects_to_provider_on_post(self):
        for backend, provider in [
            ("google-oauth2", "https://accounts.google.com/"),
            ("okta-oauth2", "https://example.okta.com/oauth2/default/v1/authorize"),
        ]:
            with self.subTest(backend=backend):
                response = self.client.post(reverse("social:begin", args=[backend]))
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(provider))

    def test_login_page_posts_to_begin(self):
        response = self.client.get(reverse("users:login"))
        for backend in ["google-oauth2", "okta-oauth2"]:
            with self.subTest(backend=backend):
                self.assertContains(
                    response,
                    f'action="{reverse("social:begin", args=[backend])}"',
                )
                self.assertContains(response, f'form="{backend}-login-form"')

    def test_passwordless_login_page_posts_to_begin(self):
        response = self.client.get(reverse("users:passwordless_login_signup"))
        for backend in ["google-oauth2", "okta-oauth2"]:
            with self.subTest(backend=backend):
                self.assertContains(
                    response,
                    f'action="{reverse("social:begin", args=[backend])}"',
                )
                self.assertContains(response, f'form="{backend}-login-form"')

    def test_next_is_carried_over_by_the_oauth_form(self):
        """`do_auth()` only reads POST data, so `next` must be a form field."""
        response = self.client.get(reverse("users:login") + "?next=/dashboard/")
        self.assertContains(
            response, '<input type="hidden" name="next" value="/dashboard/">'
        )

        self.client.post(
            reverse("social:begin", args=["google-oauth2"]), {"next": "/dashboard/"}
        )
        self.assertEqual(self.client.session["next"], "/dashboard/")

    @override_settings(SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=["email.com"])
    def test_account_oauth_page_posts_to_begin(self):
        user = UserFactory(email="test@email.com")
        self.client.force_login(user)

        response = self.client.get(reverse("users:oauth"))
        self.assertContains(
            response, f'action="{reverse("social:begin", args=["google-oauth2"])}"'
        )


def make_fake_google_auth_complete(email):
    """Skip the token exchange with Google and run the pipeline directly."""

    def auth_complete(self, *args, **kwargs):
        kwargs.update(
            {
                "backend": self,
                "response": {
                    "sub": "1234",
                    "email": email,
                    "email_verified": True,
                    "name": "Staff Member",
                },
            }
        )
        return self.strategy.authenticate(*args, **kwargs)

    return auth_complete


fake_google_auth_complete = make_fake_google_auth_complete("staff@email.com")


def fake_google_auth_canceled(self, *args, **kwargs):
    """Fail the same way as a user canceling the login at Google."""
    raise AuthCanceled(self)


@override_settings(
    SOCIAL_AUTH_GOOGLE_OAUTH2_KEY="google-key",
    SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET="google-secret",
    SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=["email.com"],
)
class TestOAuthComplete(TestCase):
    def complete(self):
        return self.client.get(reverse("social:complete", args=["google-oauth2"]))

    @mock.patch.object(GoogleOAuth2, "auth_complete", fake_google_auth_complete)
    def test_successful_login_gets_long_session(self):
        response = self.complete()

        self.assertEqual(response.status_code, 302)
        user = get_user_model().objects.get(email="staff@email.com")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(user.full_name, "")
        self.assertEqual(
            self.client.session.get_expiry_age(), settings.SESSION_COOKIE_AGE_LONG
        )

    @mock.patch.object(GoogleOAuth2, "auth_complete", fake_google_auth_canceled)
    def test_failed_login_keeps_default_session(self):
        response = self.complete()

        self.assertRedirects(
            response, reverse("users:login"), fetch_redirect_response=False
        )
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(
            self.client.session.get_expiry_age(), settings.SESSION_COOKIE_AGE
        )


@override_settings(
    SOCIAL_AUTH_GOOGLE_OAUTH2_KEY="google-key",
    SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET="google-secret",
    SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=["sj\u00f6boda.se", "email.com"],
)
class TestOAuthNonAsciiEmail(TestCase):
    """The provider may return an address that is not in ASCII, see ascii_email()."""

    def complete(self, email):
        with mock.patch.object(
            GoogleOAuth2, "auth_complete", make_fake_google_auth_complete(email)
        ):
            return self.client.get(reverse("social:complete", args=["google-oauth2"]))

    def test_finds_punycode_account(self):
        user = UserFactory(email="kalle@xn--sjboda-xxa.se")
        self.complete("kalle@sj\u00f6boda.se")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    # With a whitelist `auth_allowed` already refuses a non-ASCII local part.
    @override_settings(SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=[])
    def test_non_ascii_local_part_is_rejected(self):
        # "\u0131" is "I" in upper case, so `iexact` may match the wrong account.
        UserFactory(email="bill@email.com")
        response = self.complete("b\u0131ll@email.com")
        self.assertRedirects(
            response, reverse("users:login"), fetch_redirect_response=False
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(SOCIAL_AUTH_GOOGLE_OAUTH2_WHITELISTED_DOMAINS=[])
    def test_already_associated_user_can_still_log_in(self):
        user = UserFactory(email="bill@email.com")
        user.social_auth.create(provider="google-oauth2", uid="1234", id_key="sub")
        self.complete("b\u0131ll@email.com")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
