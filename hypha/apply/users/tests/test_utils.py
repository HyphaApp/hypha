from django.core import mail
from django.test import RequestFactory, TestCase, override_settings

from ..utils import (
    ascii_email,
    email_ratelimit_key,
    emails_match,
    get_redirect_url,
    get_user_by_email,
    humanize_timeout,
    is_user_already_registered,
    send_activation_email,
    send_confirmation_email,
    strip_html_and_nerf_urls,
    update_is_staff,
)
from .factories import StaffFactory, UserFactory


class TestHumanizeTimeout(TestCase):
    def test_minutes(self):
        assert humanize_timeout(900) == "15 minutes"

    def test_day(self):
        assert humanize_timeout(86400) == "1 day"

    def test_day_and_hour(self):
        assert humanize_timeout(90000) == "1 day, 1 hour"


class TestActivationEmail(TestCase):
    @override_settings(PASSWORD_ACTIVATION_TIMEOUT=86400)
    def test_activation_email_shows_humanized_timeout(self):
        send_activation_email(UserFactory())
        email_body = mail.outbox[0].body
        assert "remain active for 1 day," in email_body

    def test_activation_email_includes_link(self):
        send_activation_email(UserFactory())
        assert len(mail.outbox) == 1
        email_body = mail.outbox[0].body
        assert "https://primary-test-host.org/account/activate/" in email_body

    def test_activation_email_points_to_passwordless_login(self):
        send_activation_email(UserFactory())
        email_body = mail.outbox[0].body
        assert "log in at: https://primary-test-host.org/auth/" in email_body
        assert "no password needed" in email_body

    def test_activation_email_is_not_html_escaped(self):
        send_activation_email(
            UserFactory(full_name="Anna O'Brien"), redirect_url="/apply/?a=1&b=2"
        )
        email_body = mail.outbox[0].body
        assert "Dear Anna O'Brien," in email_body
        assert "?next=/apply/?a=1&b=2" in email_body

    def test_set_password_email_is_not_html_escaped(self):
        send_activation_email(
            UserFactory(full_name="Anna O'Brien"),
            email_template="users/emails/set_password.txt",
            email_subject_template="users/emails/set_password_subject.txt",
            redirect_url="/apply/?a=1&b=2",
        )
        email_body = mail.outbox[0].body
        assert "Dear Anna O'Brien," in email_body
        assert "?next=/apply/?a=1&b=2" in email_body


class TestEmailsMatch(TestCase):
    def test_ignores_case(self):
        assert emails_match("Bob@Example.com", "bob@EXAMPLE.com")

    def test_ignores_surrounding_whitespace(self):
        assert emails_match(" bill@gmail.com\n", "bill@gmail.com")

    def test_different_addresses(self):
        assert not emails_match("bob@example.com", "bill@example.com")
        assert not emails_match("bob@example.com", None)


class TestAsciiEmail(TestCase):
    def test_ascii_unchanged(self):
        assert ascii_email("Bob@Gmail.com") == "Bob@Gmail.com"
        assert ascii_email("bob@xn--gmal-nza.com") == "bob@xn--gmal-nza.com"

    def test_non_ascii_domain_to_punycode(self):
        assert ascii_email("kalle@sj\u00f6boda.se") == "kalle@xn--sjboda-xxa.se"
        assert (
            ascii_email("kalle@mail.SJ\u00d6BODA.se") == "kalle@mail.xn--sjboda-xxa.se"
        )
        # A lookalike domain gets its own punycode, not the one it imitates.
        assert ascii_email("bob@gma\u0131l.com") == "bob@xn--gmal-nza.com"

    def test_idna_2008(self):
        # Like browsers, not "strasse.de" as IDNA 2003 would make it.
        assert ascii_email("kalle@stra\u00dfe.de") == "kalle@xn--strae-oqa.de"

    def test_non_ascii_local_part(self):
        assert ascii_email("b\u0131ll@gmail.com") is None

    def test_domain_that_folds_to_ascii(self):
        # Fullwidth "gmail" and the Kelvin sign become plain ASCII in IDNA.
        assert ascii_email("bob@\uff47\uff4d\uff41\uff49\uff4c.com") is None
        assert ascii_email("kate@\u212aample.com") is None
        # A fullwidth full stop would hide a second label inside this one.
        assert ascii_email("kalle@sj\u00f6boda\uff0ese") is None


class TestGetUserByEmail(TestCase):
    def test_no_account(self):
        assert get_user_by_email(email="abc@gmail.com") is None

    def test_single_same_email(self):
        user1 = UserFactory(email="abc@gmail.com")

        assert get_user_by_email(email="abc@gmail.com").id == user1.id
        assert get_user_by_email(email="ABC@gmail.com").id == user1.id
        assert get_user_by_email(email="ABC@GMAIL.COM").id == user1.id

    def test_surrounding_whitespace(self):
        user1 = UserFactory(email="bill@gmail.com")

        assert get_user_by_email(email=" bill@gmail.com").id == user1.id

    def test_non_ascii_matches_nothing(self):
        # Even where `iexact` treats "\u0131" as "i", see ascii_email().
        UserFactory(email="bob@gmail.com")

        assert get_user_by_email(email="bob@gma\u0131l.com") is None
        assert get_user_by_email(email="b\u0131b@gmail.com") is None

    def test_non_ascii_domain_finds_punycode_account(self):
        user = UserFactory(email="kalle@xn--sjboda-xxa.se")

        assert get_user_by_email(email="Kalle@Sj\u00f6boda.se").id == user.id
        assert is_user_already_registered(email="kalle@sj\u00f6boda.se")[0]

    def test_multiple_accounts_same_email(self):
        user1 = UserFactory(email="abc@gmail.com")
        user2 = UserFactory(email="Abc@gmail.com")

        assert get_user_by_email(email="abc@gmail.com").id == user1.id
        assert get_user_by_email(email="Abc@gmail.com").id == user2.id


class TestUserAlreadyRegistered(TestCase):
    def test_no_account(self):
        assert is_user_already_registered(email="abc@gmail.com") == (False, "")

    def test_case_sensitive_email(self):
        UserFactory(email="abc@gmail.com")

        assert is_user_already_registered(email="abc@gmail.com") == (
            True,
            "Email is already in use.",
        )
        assert is_user_already_registered(email="ABc@gmail.com") == (
            True,
            "Email is already in use.",
        )

    def test_surrounding_whitespace(self):
        UserFactory(email="bill@gmail.com")

        assert is_user_already_registered(email=" bill@gmail.com")[0]


class TestEmailRatelimitKey(TestCase):
    def test_case_and_whitespace_variants_share_a_key(self):
        factory = RequestFactory()
        keys = {
            email_ratelimit_key("email")(None, factory.post("/", {"email": email}))
            for email in ("bob@example.com", " Bob@Example.com", "BOB@EXAMPLE.COM\n")
        }

        assert keys == {"bob@example.com"}

    def test_unicode_domain_variants_share_a_key(self):
        factory = RequestFactory()
        keys = {
            email_ratelimit_key("email")(None, factory.post("/", {"email": email}))
            for email in (
                "kalle@sj\u00f6boda.se",
                "kalle@sjo\u0308boda.se",
                "KALLE@xn--sjboda-xxa.se",
            )
        }

        assert keys == {"kalle@xn--sjboda-xxa.se"}

    def test_long_input_is_cheap(self):
        # Many short non-ASCII labels would each go through IDNA.
        email = "a@" + ".".join(["\u00f6"] * 100_000)
        request = RequestFactory().post("/", {"email": email})

        assert email_ratelimit_key("email")(None, request) == email

    def test_falls_back_to_ip(self):
        request = RequestFactory().post("/", {}, REMOTE_ADDR="10.0.0.1")

        assert email_ratelimit_key("email")(None, request) == "ip:10.0.0.1"


class TestSendConfirmationEmail(TestCase):
    def test_sends_email_to_updated_address(self):
        user = UserFactory(email="old@example.com")
        send_confirmation_email(
            user,
            updated_email="new@example.com",
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("new@example.com", mail.outbox[0].to)

    def test_email_subject_contains_new_address(self):
        user = UserFactory(email="old@example.com")
        send_confirmation_email(
            user,
            updated_email="new@example.com",
        )
        self.assertIn("new@example.com", mail.outbox[0].subject)


class TestGetRedirectUrl(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_safe_relative_url_from_get(self):
        request = self.factory.get("/login/", {"next": "/dashboard/"})
        result = get_redirect_url(request, "next")
        self.assertEqual(result, "/dashboard/")

    def test_safe_relative_url_from_post(self):
        request = self.factory.post("/login/", {"next": "/dashboard/"})
        result = get_redirect_url(request, "next")
        self.assertEqual(result, "/dashboard/")

    @override_settings(ALLOWED_HOSTS=["example.com"])
    def test_external_url_returns_empty_string(self):
        request = self.factory.get("/login/", {"next": "https://evil.com/steal"})
        request.META["HTTP_HOST"] = "example.com"
        result = get_redirect_url(request, "next")
        self.assertEqual(result, "")

    def test_missing_next_param_returns_empty_string(self):
        request = self.factory.get("/login/")
        result = get_redirect_url(request, "next")
        self.assertEqual(result, "")

    def test_post_takes_precedence_over_get(self):
        request = self.factory.post("/login/?next=/from-get/", {"next": "/from-post/"})
        result = get_redirect_url(request, "next")
        self.assertEqual(result, "/from-post/")


class TestUpdateIsStaff(TestCase):
    def test_sets_is_staff_when_staff_admin(self):
        user = StaffFactory()
        # Make user a staff admin (has TEAMADMIN group)
        from django.contrib.auth.models import Group

        from hypha.apply.users.roles import TEAMADMIN_GROUP_NAME

        admin_group, _ = Group.objects.get_or_create(name=TEAMADMIN_GROUP_NAME)
        user.groups.add(admin_group)
        # Clear cached properties
        if "is_apply_staff_admin" in user.__dict__:
            del user.__dict__["is_apply_staff_admin"]

        user.is_staff = False
        user.save()

        update_is_staff(None, user)
        user.refresh_from_db()
        self.assertTrue(user.is_staff)

    def test_clears_is_staff_when_not_staff_admin(self):
        user = UserFactory()
        user.is_staff = True
        user.save()

        update_is_staff(None, user)
        user.refresh_from_db()
        self.assertFalse(user.is_staff)


class TestStripHtmlAndNerfUrls(TestCase):
    def test_removes_html_tags(self):
        result = strip_html_and_nerf_urls("<b>Hello</b>")
        self.assertNotIn("<b>", result)
        self.assertNotIn("</b>", result)
        self.assertIn("Hello", result)

    def test_removes_colons(self):
        result = strip_html_and_nerf_urls("https://example.com")
        self.assertNotIn(":", result)

    def test_removes_slashes(self):
        result = strip_html_and_nerf_urls("https://example.com/path")
        self.assertNotIn("/", result)

    def test_nerfs_url_in_html_attribute(self):
        result = strip_html_and_nerf_urls('<a href="https://evil.com">click</a>')
        self.assertNotIn("https", result)
        self.assertNotIn("evil.com", result)

    def test_plain_text_unchanged(self):
        result = strip_html_and_nerf_urls("Just a plain name")
        self.assertEqual(result, "Just a plain name")

    def test_empty_string(self):
        result = strip_html_and_nerf_urls("")
        self.assertEqual(result, "")
