import re
from base64 import b32decode
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.views import INTERNAL_RESET_SESSION_TOKEN
from django.core import mail
from django.shortcuts import resolve_url
from django.test import TestCase, override_settings
from django.urls import resolve, reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django_otp.oath import totp

from hypha.apply.utils.testing.tests import BaseViewTestCase

from ..models import PendingSignup
from ..tokens import (
    ActivationTokenGenerator,
    PasswordlessLoginTokenGenerator,
    PasswordlessSignupTokenGenerator,
    PasswordResetLinkTokenGenerator,
)
from ..views import login_redirect_view
from .factories import (
    ApplicantFactory,
    OAuthUserFactory,
    StaffFactory,
    SuperUserFactory,
    UserFactory,
)
from .test_email_change import elevate_session


def make_uid(obj):
    return urlsafe_base64_encode(force_bytes(obj.pk))


def get_emailed_path(email, prefix):
    """Return the path and query of the link in `email` that starts with `prefix`."""
    return re.search(rf"https?://[^/\s]+({re.escape(prefix)}\S*)", email.body)[1]


NEW_PASSWORD = "correct-horse-battery-staple"


def enable_2fa(user):
    return user.totpdevice_set.create(name="default")


def login_with_2fa(client, user, device, password="defaultpassword", url=None):
    """Log in with password and 2FA code, return the response of both steps."""
    url = url or reverse("users:login")
    password_response = client.post(
        url,
        {
            "login_view-current_step": "auth",
            "auth-username": user.email,
            "auth-password": password,
        },
    )
    code_response = client.post(
        url,
        {
            "login_view-current_step": "token",
            "token-otp_token": f"{totp(device.bin_key):06d}",
        },
    )
    return password_response, code_response


class BaseTestProfielView(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.url = reverse("users:account")


class TestProfileView(BaseTestProfielView):
    def setUp(self):
        self.user = UserFactory()
        self.client.force_login(self.user)

    def test_cant_access_if_not_logged_in(self):
        self.client.logout()
        response = self.client.get(self.url, follow=True)
        # Initial redirect will be via to https through a 301
        self.assertRedirects(
            response,
            reverse(settings.LOGIN_URL) + "?next=" + self.url,
        )

    def test_has_required_text_and_buttons(self):
        response = self.client.get(self.url, follow=True)
        self.assertContains(response, reverse("users:password_change"))
        self.assertContains(response, "Enable 2FA")
        self.assertContains(response, reverse("two_factor:setup"))
        self.assertNotContains(response, "Slack name")

    def test_doesnt_includes_change_password_for_oauth(self):
        self.client.force_login(OAuthUserFactory())
        response = self.client.get(self.url, follow=True)
        self.assertNotContains(response, reverse("users:password_change"))

    def test_case_only_email_change_saves_without_confirmation(self):
        self.user.email = "Bob@example.com"
        self.user.save()
        # Not the default first backend, OAuth, which disables the email field.
        self.client.force_login(self.user, backend=settings.CUSTOM_AUTH_BACKEND)
        response = self.client.post(
            self.url,
            data={"full_name": self.user.full_name, "email": "bob@example.com"},
        )
        self.assertRedirects(response, self.url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "bob@example.com")
        self.assertEqual(len(mail.outbox), 0)


class TestStaffProfileView(BaseTestProfielView):
    def setUp(self):
        self.staff = StaffFactory()
        self.client.force_login(self.staff)

    def test_can_set_slack_name(self):
        response = self.client.get(self.url, follow=True)
        self.assertContains(response, "Slack name")


class TestPasswordReset(BaseViewTestCase):
    user_factory = UserFactory
    url_name = "users:{}"
    base_view_name = "password_reset"

    def test_receives_email(self):
        response = self.post_page(None, data={"email": self.user.email})
        self.assertRedirects(response, self.url(None, view_name="password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(
            "https://testserver/account/password/reset/confirm", mail.outbox[0].body
        )

    def test_email_is_not_html_escaped(self):
        self.user.full_name = "Anna O'Brien"
        self.user.save()
        self.post_page(None, data={"email": self.user.email, "next": "/apply/?a=1&b=2"})
        email_body = mail.outbox[0].body
        self.assertIn("Dear Anna O'Brien,", email_body)
        self.assertIn("?next=/apply/?a=1&b=2", email_body)


class TestPasswordResetWithoutPassword(TestCase):
    """Password reset is only for users that have a password.

    Everyone else logs in without one and uses "Set password" on the account
    page.
    """

    def assert_no_reset_email(self, user):
        response = self.client.post(
            reverse("users:password_reset"), {"email": user.email}
        )
        # Same response as when an email is sent, to not reveal anything.
        self.assertRedirects(response, reverse("users:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_not_sent_to_user_with_empty_password(self):
        """Users created in the Wagtail admin are saved with an empty password."""
        user = UserFactory()
        user.password = ""
        user.save()
        self.assert_no_reset_email(user)

    def test_not_sent_to_user_with_unusable_password(self):
        self.assert_no_reset_email(OAuthUserFactory())


class TestPasswordResetConfirmLogin(TestCase):
    """The emailed link does not replace the code of users with 2FA."""

    login_url = reverse("users:login")

    def setUp(self):
        self.user = UserFactory()

    def reset_password(self, **query):
        url = reverse(
            "users:password_reset_confirm",
            kwargs=PasswordResetLinkTokenGenerator().make_url_kwargs(self.user),
        )
        if query:
            url = f"{url}?{urlencode(query)}"
        form_url = self.client.get(url)["Location"]
        response = self.client.post(
            form_url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        return response

    def test_with_2fa_needs_code_to_log_in(self):
        device = enable_2fa(self.user)
        next_url = reverse("users:account")
        response = self.reset_password(next=next_url)
        self.assertRedirects(response, f"{self.login_url}?next={next_url}")

        password_response, code_response = login_with_2fa(
            self.client,
            self.user,
            device,
            password=NEW_PASSWORD,
            url=response["Location"],
        )
        self.assertContains(password_response, "Two factor verification")
        self.assertFalse(password_response.wsgi_request.user.is_authenticated)
        self.assertRedirects(code_response, next_url)
        self.assertEqual(self.client.session["otp_device_id"], device.persistent_id)

    def test_with_2fa_logs_out_other_user(self):
        enable_2fa(self.user)
        self.client.force_login(UserFactory())
        response = self.reset_password()
        self.assertNotIn("_auth_user_id", self.client.session)
        # The login view redirects logged in users, so a 200 is the login form.
        self.assertRedirects(response, self.login_url)


class TestTwoFactorSetup(TestCase):
    url = reverse("two_factor:setup")

    def setUp(self):
        self.user = UserFactory()
        # Logging in for real, unlike force_login(), elevates the session.
        self.client.post(
            reverse("users:login"),
            {
                "login_view-current_step": "auth",
                "auth-username": self.user.email,
                "auth-password": "defaultpassword",
            },
        )
        self.assert_logged_in()

    def assert_logged_in(self):
        self.assertEqual(self.client.session["_auth_user_id"], str(self.user.pk))

    def post_welcome_step(self):
        return self.client.post(self.url, {"twofa_setup_view-current_step": "welcome"})

    def post_code_step(self, key):
        return self.client.post(
            self.url,
            {
                "twofa_setup_view-current_step": "generator",
                "generator-token": totp(key),
            },
        )

    def test_setup_adds_device_and_verifies_session(self):
        response = self.post_welcome_step()
        response = self.post_code_step(b32decode(response.context["secret_key"]))
        self.assertRedirects(response, reverse("two_factor:setup_complete"))
        device = self.user.totpdevice_set.get()
        self.assertEqual(self.client.session["otp_device_id"], device.persistent_id)

    def test_requires_elevated_session(self):
        response = self.post_welcome_step()
        key = b32decode(response.context["secret_key"])
        # Logging in elevates the session, without the cookie it no longer is.
        del self.client.cookies["elevate"]
        for request in (
            lambda: self.client.get(self.url),
            self.post_welcome_step,
            lambda: self.post_code_step(key),
        ):
            response = request()
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("users:elevate"), response["Location"])
        self.assertFalse(self.user.totpdevice_set.exists())

    def test_cannot_finish_setup_with_existing_device(self):
        # Such as when the setup was finished in another browser meanwhile.
        response = self.post_welcome_step()
        key = b32decode(response.context["secret_key"])
        device = enable_2fa(self.user)
        self.assertRedirects(self.post_code_step(key), reverse(settings.LOGIN_URL))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.user.totpdevice_set.get(), device)

    def test_verified_session_stays_logged_in(self):
        device = enable_2fa(self.user)
        self.client.logout()
        login_with_2fa(self.client, self.user, device)
        for response in (self.client.get(self.url), self.post_welcome_step()):
            self.assertRedirects(response, reverse("two_factor:setup_complete"))
        self.assert_logged_in()

    def test_passkey_session_stays_logged_in(self):
        enable_2fa(self.user)
        session = self.client.session
        session["passkey_authenticated"] = True
        session.save()
        for response in (self.client.get(self.url), self.post_welcome_step()):
            self.assertRedirects(response, reverse("users:account"))
        next_url = reverse("users:password_change")
        response = self.client.get(f"{self.url}?next={next_url}")
        self.assertRedirects(response, next_url)
        self.assert_logged_in()

    def test_oauth_session_stays_logged_in(self):
        enable_2fa(self.user)
        self.client.force_login(
            self.user, backend="social_core.backends.google.GoogleOAuth2"
        )
        self.assertRedirects(self.client.get(self.url), reverse("users:account"))
        self.assert_logged_in()


class TestBackupTokens(TestCase):
    # The last one is the path of the view in the two factor library.
    urls = (reverse("users:backup_tokens"), reverse("two_factor:backup_tokens"))

    def setUp(self):
        self.user = UserFactory()
        login_with_2fa(self.client, self.user, enable_2fa(self.user))

    def test_requires_elevated_session(self):
        # Logging in elevates the session, without the cookie it no longer is.
        del self.client.cookies["elevate"]
        for url in self.urls:
            for method in (self.client.get, self.client.post):
                with self.subTest(url=url, method=method.__name__):
                    response = method(url)
                    self.assertEqual(response.status_code, 302)
                    self.assertIn(reverse("users:elevate"), response["Location"])


class TestTwoFactorDisable(TestCase):
    url = reverse("two_factor:disable")
    account_url = reverse("users:account")

    def setUp(self):
        self.user = UserFactory()
        self.device = enable_2fa(self.user)

    def has_device(self):
        return self.user.totpdevice_set.exists()

    def test_requires_elevated_session(self):
        login_with_2fa(self.client, self.user, self.device)
        # Logging in elevates the session, without the cookie it no longer is.
        del self.client.cookies["elevate"]
        for method in (self.client.get, self.client.post):
            with self.subTest(method=method.__name__):
                response = method(self.url, {"confirmation_text": "disable"})
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("users:elevate"), response["Location"])
        self.assertTrue(self.has_device())

    def test_requires_verified_session(self):
        self.client.force_login(self.user)
        elevate_session(self)
        response = self.client.post(self.url, {"confirmation_text": "disable"})
        self.assertRedirects(response, self.account_url)
        self.assertTrue(self.has_device())

    def test_disables_2fa_after_confirmation(self):
        login_with_2fa(self.client, self.user, self.device)
        response = self.client.post(self.url, {"confirmation_text": "yes"})
        self.assertContains(response, "Incorrect input.")
        self.assertTrue(self.has_device())

        response = self.client.post(self.url, {"confirmation_text": "disable"})
        self.assertRedirects(response, self.account_url)
        self.assertFalse(self.has_device())


class TestSetPassword(TestCase):
    """Users without a password set one through a link sent by email."""

    send_url = reverse("users:set_user_password")
    form_url = reverse("users:activate_password")
    form_data = {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD}

    def login(self, user):
        # force_login() sets no elevate cookie, so the session is not elevated.
        self.client.force_login(user, backend=settings.CUSTOM_AUTH_BACKEND)
        return user

    def test_emailed_link_leads_to_form_and_sets_password(self):
        user = self.login(OAuthUserFactory())
        self.assertContains(self.client.get(reverse("users:account")), self.send_url)
        self.assertEqual(self.client.post(self.send_url).status_code, 200)
        link = get_emailed_path(mail.outbox[0], "/account/activate/")

        # The user already has an account, so the page is not about creating one.
        self.client.logout()
        response = self.client.get(link)
        self.assertContains(response, "Set your password")
        self.assertNotContains(response, "Create my account")

        # Confirming logs the user in, which also elevates the session.
        response = self.client.post(link)
        self.assertRedirects(response, self.form_url)
        response = self.client.get(self.form_url)
        # In the browser title and in the heading.
        self.assertContains(response, "Set password", count=2)
        self.assertNotContains(response, "Change password")

        response = self.client.post(self.form_url, self.form_data)
        self.assertRedirects(response, reverse("users:account"))
        user.refresh_from_db()
        self.assertTrue(user.check_password(NEW_PASSWORD))

    def get_link_for_user_with_2fa(self):
        user = self.login(OAuthUserFactory())
        device = enable_2fa(user)
        self.assertEqual(self.client.post(self.send_url).status_code, 200)
        link = get_emailed_path(mail.outbox[0], "/account/activate/")
        return user, device, link

    def test_emailed_link_does_not_replace_2fa_code(self):
        user, device, link = self.get_link_for_user_with_2fa()
        self.client.logout()

        response = self.client.post(link)
        self.assertNotIn("_auth_user_id", self.client.session)
        login_link = response["Location"]
        self.assertIn(f"next={self.form_url}", login_link)

        response = self.client.post(login_link)
        self.assertContains(response, "Two factor verification")
        self.assertNotIn("_auth_user_id", self.client.session)

        # Logging in with the code leads to the form, in an elevated session.
        response = self.client.post(
            login_link,
            {
                "passwordless_login_view-current_step": "token",
                "token-otp_token": f"{totp(device.bin_key):06d}",
            },
        )
        self.assertRedirects(response, self.form_url)
        self.assertEqual(self.client.session["otp_device_id"], device.persistent_id)
        response = self.client.post(self.form_url, self.form_data)
        self.assertRedirects(response, reverse("users:account"))
        user.refresh_from_db()
        self.assertTrue(user.check_password(NEW_PASSWORD))

    def test_emailed_link_with_2fa_logs_out_other_user(self):
        _, _, link = self.get_link_for_user_with_2fa()
        self.login(UserFactory())
        response = self.client.post(link)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(self.client.get(response["Location"]), "Log in")

    def test_emailed_link_with_2fa_elevates_own_session(self):
        user, _, link = self.get_link_for_user_with_2fa()
        self.assertRedirects(self.client.post(link), self.form_url)
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))

    def test_change_form_is_not_about_setting_a_password(self):
        self.login(UserFactory())
        response = self.client.get(reverse("users:password_change"))
        self.assertContains(response, "Change password")
        self.assertNotContains(response, "Set password")

    def test_form_requires_elevated_session(self):
        user = self.login(OAuthUserFactory())
        for method in (self.client.get, self.client.post):
            with self.subTest(method=method.__name__):
                response = method(self.form_url, self.form_data)
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("users:elevate"), response["Location"])
        user.refresh_from_db()
        self.assertFalse(user.has_usable_password())

    def test_user_with_password_must_use_change_form(self):
        user = self.login(UserFactory())
        response = self.client.post(self.form_url, self.form_data)
        self.assertRedirects(response, reverse("users:password_change"))
        user.refresh_from_db()
        self.assertFalse(user.check_password(NEW_PASSWORD))

        self.assertEqual(self.client.post(self.send_url).status_code, 400)
        self.assertEqual(len(mail.outbox), 0)

    def test_oauth_user_can_not_set_password(self):
        user = self.login(OAuthUserFactory())
        user.social_auth.create(provider="google-oauth2", uid=user.email)
        self.assertNotContains(self.client.get(reverse("users:account")), self.send_url)

        response = self.client.post(self.form_url, self.form_data)
        self.assertRedirects(response, reverse("users:account"))
        user.refresh_from_db()
        self.assertFalse(user.has_usable_password())

        self.assertEqual(self.client.post(self.send_url).status_code, 400)
        self.assertEqual(len(mail.outbox), 0)


class TestBecome(TestCase):
    def setUp(self):
        self.staff = StaffFactory()
        self.user = UserFactory()
        self.superuser = SuperUserFactory()

    def become_request(self, user, target):
        self.client.force_login(user)
        url = reverse("hijack-become")
        response = self.client.post(
            url, {"user_pk": target.pk}, follow=True, secure=True
        )
        return response

    def test_only_superuser_can_become_non_superuser(self):
        cases = [
            (self.superuser, self.staff, 200),
            (self.superuser, SuperUserFactory(), 403),
            (self.staff, self.user, 403),
            (self.staff, self.superuser, 403),
            (self.user, self.staff, 403),
            (self.user, UserFactory(), 403),
            (self.user, self.superuser, 403),
        ]
        for user, target, status in cases:
            with self.subTest(user=user, target=target):
                response = self.become_request(user, target)
                self.assertEqual(response.status_code, status)
                self.client.logout()


class TestPasswordResetConfirm(BaseViewTestCase):
    user_factory = UserFactory
    url_name = "users:{}"
    base_view_name = "password_reset_confirm"

    def _get_reset_url(self, user, token):
        uidb64 = make_uid(user)
        return reverse(
            "users:password_reset_confirm",
            kwargs={"uidb64": uidb64, "token": token},
        )

    def test_valid_token_shows_form(self):
        token_generator = PasswordResetLinkTokenGenerator()
        token = token_generator.make_token(self.user)
        response = self.client.get(self._get_reset_url(self.user, token))
        self.assertRedirects(
            response,
            reverse(
                "users:password_reset_confirm",
                kwargs={"uidb64": make_uid(self.user), "token": "set-password"},
            ),
        )
        # After redirect, validlink should be True
        session = self.client.session
        self.assertIn(INTERNAL_RESET_SESSION_TOKEN, session)

    def test_invalid_token_shows_invalid_link(self):
        response = self.client.get(self._get_reset_url(self.user, "bogus-token"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["validlink"])

    def test_next_parameter_preserved(self):
        token_generator = PasswordResetLinkTokenGenerator()
        token = token_generator.make_token(self.user)
        response = self.client.get(
            self._get_reset_url(self.user, token) + "?next=/apply/"
        )
        self.assertRedirects(
            response,
            reverse(
                "users:password_reset_confirm",
                kwargs={"uidb64": make_uid(self.user), "token": "set-password"},
            )
            + "?next=/apply/",
        )

    @override_settings(PASSWORD_RESET_TIMEOUT=-1)
    def test_expired_link(self):
        token_generator = PasswordResetLinkTokenGenerator()
        token = token_generator.make_token(self.user)
        response = self.client.get(self._get_reset_url(self.user, token))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["validlink"])

    def test_used_link_is_invalid(self):
        token_generator = PasswordResetLinkTokenGenerator()
        token = token_generator.make_token(self.user)
        # First visit to store token in session
        self.client.get(self._get_reset_url(self.user, token), follow=False)
        # POST to the session-based URL
        new_password = "ThisIsMyT0t@llyR@nd0mP@ssw0rd"
        response = self.client.post(
            self._get_reset_url(self.user, "set-password"),
            {"new_password1": new_password, "new_password2": new_password},
            follow=True,
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        self.assertRedirects(response, reverse("users:account"))

        # Should be invalid after use
        response = self.client.get(self._get_reset_url(self.user, token), follow=False)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["validlink"])


class TestActivationView(TestCase):
    def setUp(self):
        self.user = UserFactory()
        self.token_generator = ActivationTokenGenerator()
        self.uid = make_uid(self.user)
        self.token = self.token_generator.make_token(self.user)
        self.url = reverse(
            "users:activate",
            kwargs={"uidb64": self.uid, "token": self.token},
        )

    def test_get_valid_token_shows_confirmation_page(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Create my account")
        self.assertNotContains(response, "Set your password")
        self.assertTemplateUsed(response, "users/activation/confirm.html")

    def test_get_invalid_token_shows_invalid_page(self):
        url = reverse(
            "users:activate",
            kwargs={"uidb64": self.uid, "token": "invalid-token"},
        )
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "users/activation/invalid.html")

    def test_get_invalid_uid_shows_invalid_page(self):
        url = reverse(
            "users:activate",
            kwargs={"uidb64": "aaaaaa", "token": self.token},
        )
        response = self.client.get(url)
        self.assertTemplateUsed(response, "users/activation/invalid.html")

    def test_post_valid_token_logs_user_in_and_redirects(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            reverse("dashboard:dashboard"),
            fetch_redirect_response=False,
        )
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    @override_settings(ENFORCE_TWO_FACTOR=True)
    def test_post_valid_token_redirects_to_two_factor_setup(self):
        response = self.client.post(self.url)
        self.assertIn(reverse("two_factor:setup"), response["Location"])

    def test_post_valid_token_with_next_includes_redirect(self):
        url = self.url + "?next=/apply/submissions/"
        response = self.client.post(url)
        self.assertIn("/apply/submissions/", response["Location"])


class TestPasswordlessLoginView(TestCase):
    def setUp(self):
        self.user = UserFactory()
        self.token_generator = PasswordlessLoginTokenGenerator()
        self.uid = make_uid(self.user)
        self.token = self.token_generator.make_token(self.user)
        self.url = reverse(
            "users:do_passwordless_login",
            kwargs={"uidb64": self.uid, "token": self.token},
        )

    def test_get_valid_token_shows_confirmation_page(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "users/activation/confirm.html")

    def test_get_invalid_token_shows_invalid_page(self):
        url = reverse(
            "users:do_passwordless_login",
            kwargs={"uidb64": self.uid, "token": "bad-token"},
        )
        response = self.client.get(url)
        self.assertTemplateUsed(response, "users/activation/invalid.html")

    def test_get_invalid_uid_shows_invalid_page(self):
        url = reverse(
            "users:do_passwordless_login",
            kwargs={"uidb64": "notvalid", "token": self.token},
        )
        response = self.client.get(url)
        self.assertTemplateUsed(response, "users/activation/invalid.html")

    def test_post_valid_token_logs_user_in_and_redirects(self):
        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            reverse("dashboard:dashboard"),
            fetch_redirect_response=False,
        )
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_post_with_redirect_url_follows_next(self):
        url = self.url + "?next=/apply/submissions/"
        response = self.client.post(url, {"next": "/apply/submissions/"})
        self.assertRedirects(
            response, "/apply/submissions/", fetch_redirect_response=False
        )


class TestPasswordlessSignupView(TestCase):
    def setUp(self):
        self.pending = PendingSignup.objects.create(
            email="newuser@example.com", token="randomtoken123456"
        )
        self.token_generator = PasswordlessSignupTokenGenerator()
        self.uid = make_uid(self.pending)
        self.token = self.token_generator.make_token(self.pending)
        self.url = reverse(
            "users:do_passwordless_signup",
            kwargs={"uidb64": self.uid, "token": self.token},
        )

    def test_get_valid_token_shows_confirmation_page(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "users/activation/confirm.html")

    def test_get_invalid_token_shows_invalid_page(self):
        url = reverse(
            "users:do_passwordless_signup",
            kwargs={"uidb64": self.uid, "token": "bad-token"},
        )
        response = self.client.get(url)
        self.assertTemplateUsed(response, "users/activation/invalid.html")

    def test_get_invalid_uid_shows_invalid_page(self):
        url = reverse(
            "users:do_passwordless_signup",
            kwargs={"uidb64": "notvalid", "token": self.token},
        )
        response = self.client.get(url)
        self.assertTemplateUsed(response, "users/activation/invalid.html")

    def test_post_valid_token_creates_user_and_logs_in(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()

        response = self.client.post(self.url)
        self.assertRedirects(
            response,
            reverse("dashboard:dashboard"),
            fetch_redirect_response=False,
        )
        self.assertTrue(response.wsgi_request.user.is_authenticated)
        self.assertTrue(User.objects.filter(email="newuser@example.com").exists())
        self.assertFalse(PendingSignup.objects.filter(pk=self.pending.pk).exists())


class TestLogoutOtherSessions(TestCase):
    url = reverse("users:logout_other_sessions")

    def setUp(self):
        self.user = UserFactory()
        self.other_client = self.client_class()
        self.other_client.force_login(self.user)
        self.client.force_login(self.user)

    def is_logged_in(self, client):
        response = client.get(reverse("users:account"))
        return response.status_code == 200

    def test_logs_out_other_sessions_only(self):
        other_user_client = self.client_class()
        other_user_client.force_login(UserFactory())
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse("users:account"))
        self.assertTrue(self.is_logged_in(self.client))
        self.assertFalse(self.is_logged_in(self.other_client))
        self.assertTrue(self.is_logged_in(other_user_client))

    def test_get_is_not_allowed(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 405)
        self.assertTrue(self.is_logged_in(self.other_client))


class TestWagtailUserIndexView(TestCase):
    def setUp(self):
        self.superuser = SuperUserFactory()
        self.staff = StaffFactory()
        self.inactive_user = UserFactory(is_active=False)
        self.client.force_login(self.superuser)
        self.url = reverse("wagtailusers_users:index")

    def get_users(self, **params):
        response = self.client.get(self.url, params, secure=True)
        self.assertEqual(response.status_code, 200)
        return list(response.context["object_list"])

    def test_index_lists_users(self):
        self.assertCountEqual(
            self.get_users(), [self.superuser, self.staff, self.inactive_user]
        )

    def test_results_view(self):
        response = self.client.get(
            reverse("wagtailusers_users:index_results"), secure=True
        )
        self.assertEqual(response.status_code, 200)

    def test_search(self):
        self.assertEqual(self.get_users(q=self.staff.email), [self.staff])

    def test_filter_by_role(self):
        role = self.staff.groups.first()
        self.assertIn(self.staff, self.get_users(roles=role.pk))
        self.assertNotIn(self.inactive_user, self.get_users(roles=role.pk))

    def test_filter_by_status(self):
        self.assertEqual(self.get_users(status="inactive"), [self.inactive_user])

    def test_search_and_filter_by_role(self):
        role = self.staff.groups.first()
        self.assertEqual(
            self.get_users(q=self.staff.email, roles=role.pk), [self.staff]
        )

    def test_csv_export(self):
        response = self.client.get(self.url, {"export": "csv"}, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.staff.email, response.getvalue().decode())


class TestThirdPartyLoginViewsRedirect(TestCase):
    """Third party login views lack 2FA or rate limiting, they must redirect to ours."""

    def setUp(self):
        self.login_url = resolve_url(settings.LOGIN_URL)

    def test_login_views_redirect_to_login_url(self):
        for url in [
            "/_util/login/?next=/foo/",
            "/admin/login/?next=/admin/",
            "/account/login/?next=/foo/",
            "/django-admin/login/?next=/django-admin/",
        ]:
            with self.subTest(url=url):
                response = self.client.get(url)
                next_url = url.split("?next=")[1]
                self.assertRedirects(
                    response,
                    f"{self.login_url}?next={next_url}",
                    fetch_redirect_response=False,
                )

    def test_login_redirect_drops_unsafe_next_and_other_params(self):
        for url in [
            "/_util/login/?next=https://evil.example/",
            "/_util/login/?next=//evil.example/",
            "/_util/login/?foo=bar",
        ]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertRedirects(
                    response, self.login_url, fetch_redirect_response=False
                )

    def test_third_party_login_routes_resolve_to_redirect_view(self):
        # Catches upstream packages moving their login routes away from our redirects.
        for name in [
            "wagtailadmin_login",
            "wagtailcore_login",
            "admin:login",
            "two_factor:login",
        ]:
            with self.subTest(name=name):
                self.assertIs(resolve(reverse(name)).func, login_redirect_view)

    def test_login_redirect_is_not_cached(self):
        response = self.client.get("/admin/login/")
        self.assertIn("no-cache", response["Cache-Control"])

    def test_login_views_do_not_authenticate(self):
        # Staff with a usable password, the replaced login views would accept them.
        user = UserFactory(is_staff=True, is_superuser=True)
        credentials = {
            # Wagtail and Django admin login forms.
            "username": user.email,
            "password": "defaultpassword",
            # two_factor login wizard.
            "login_view-current_step": "auth",
            "auth-username": user.email,
            "auth-password": "defaultpassword",
        }
        for url in [
            "/_util/login/",
            "/admin/login/",
            "/account/login/",
            "/django-admin/login/",
        ]:
            with self.subTest(url=url):
                response = self.client.post(url, credentials)
                self.assertRedirects(
                    response, self.login_url, fetch_redirect_response=False
                )
                self.assertNotIn("_auth_user_id", self.client.session)

    def test_admins_redirect_anonymous_to_login_url(self):
        for url in ["/admin/", "/django-admin/"]:
            with self.subTest(url=url):
                response = self.client.get(url, follow=True)
                self.assertEqual(
                    response.redirect_chain[-1][0],
                    f"{self.login_url}?next={url}",
                )
                self.assertEqual(response.status_code, 200)

    def test_wagtail_admin_redirects_anonymous_directly_to_login_url(self):
        response = self.client.get("/admin/")
        self.assertRedirects(
            response,
            f"{self.login_url}?next=/admin/",
            fetch_redirect_response=False,
        )

    def test_admins_redirect_authenticated_without_access_to_dashboard(self):
        self.client.force_login(ApplicantFactory())
        dashboard_url = reverse("dashboard:dashboard")
        for url in ["/admin/", "/django-admin/"]:
            with self.subTest(url=url):
                response = self.client.get(url, follow=True)
                self.assertEqual(response.redirect_chain[-1][0], dashboard_url)
                self.assertEqual(response.status_code, 200)
