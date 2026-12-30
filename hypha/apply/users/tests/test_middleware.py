from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from hypha.apply.funds.tests.factories import ApplicationSubmissionFactory
from hypha.apply.users.tests.factories import StaffFactory, UserFactory

from ..middleware import TWO_FACTOR_EXEMPTED_PATH_PREFIXES


@override_settings(ENFORCE_TWO_FACTOR=True)
class TestTwoFactorAuthenticationMiddleware(TestCase):
    def enable_otp(self, user):
        return user.totpdevice_set.create(name="default")

    def test_unverified_user_redirect(self):
        user = UserFactory()
        self.client.force_login(user, backend=settings.CUSTOM_AUTH_BACKEND)

        response = self.client.get(settings.LOGIN_REDIRECT_URL, follow=True)
        assert "Permission Denied" in response.content.decode("utf-8")

        response = self.client.get(reverse("funds:submissions:list"), follow=True)
        assert "Permission Denied" in response.content.decode("utf-8")

    def test_verified_user_redirect(self):
        user = UserFactory()
        self.client.force_login(user, backend=settings.CUSTOM_AUTH_BACKEND)
        self.enable_otp(user=user)
        response = self.client.get(settings.LOGIN_REDIRECT_URL, follow=True)
        self.assertEqual(response.status_code, 200)

        response = self.client.get(reverse("funds:submissions:list"), follow=True)
        self.assertEqual(response.status_code, 200)

    def test_unverified_session_of_user_with_device_is_sent_to_login(self):
        """The set up button must not lead back to the page that shows it."""
        user = UserFactory()
        self.client.force_login(user, backend=settings.CUSTOM_AUTH_BACKEND)
        self.enable_otp(user=user)

        path = reverse("funds:submissions:list")
        setup_url = f"{reverse('two_factor:setup')}?next={path}"
        response = self.client.get(path)
        self.assertContains(response, "Permission Denied")
        self.assertContains(response, setup_url)

        response = self.client.get(setup_url, follow=True)
        self.assertRedirects(response, f"{reverse(settings.LOGIN_URL)}?next={path}")
        self.assertContains(response, "Two-factor authentication is already enabled")
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_oauth_session_is_accepted(self):
        user = StaffFactory()
        self.client.force_login(
            user, backend="social_core.backends.google.GoogleOAuth2"
        )
        response = self.client.get(reverse("funds:submissions:list"), follow=True)
        self.assertNotContains(response, "Permission Denied")

    def test_linked_oauth_account_does_not_verify_password_login(self):
        user = UserFactory()
        user.social_auth.create(provider="google-oauth2", uid=user.email)
        self.client.post(
            reverse("users:login"),
            {
                "login_view-current_step": "auth",
                "auth-username": user.email,
                "auth-password": "defaultpassword",
            },
        )
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

        response = self.client.get(reverse("funds:submissions:list"), follow=True)
        self.assertContains(response, "Permission Denied")

    def test_unverified_user_can_access_allowed_urls(self):
        user = UserFactory()
        self.client.force_login(user, backend=settings.CUSTOM_AUTH_BACKEND)

        for path in TWO_FACTOR_EXEMPTED_PATH_PREFIXES:
            if "success" in path:
                submission = ApplicationSubmissionFactory()
                path = str(path) + f"{submission.id}/"
                response = self.client.get(path, follow=True)
            elif "upload" in path:
                response = self.client.post(path, headers={"tus-resumable": "1.0.0"})
            elif "logout" in path:
                response = self.client.post(path, follow=True)
            else:
                response = self.client.get(path, follow=True)
            self.assertIn(response.status_code, [200, 201])
