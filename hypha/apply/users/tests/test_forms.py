import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.forms.models import model_to_dict
from django.test import RequestFactory, TestCase

from ..forms import (
    BecomeUserForm,
    CustomAuthenticationForm,
    CustomUserEditForm,
    ProfileForm,
)
from .factories import StaffFactory, UserFactory

User = get_user_model()


class BaseTestProfileForm(TestCase):
    def form_data(self, user, **values):
        fields = ProfileForm.Meta.fields
        data = model_to_dict(user, fields)
        data.update(**values)
        return data

    def submit_form(self, instance, request=None, **extra_data):
        form = ProfileForm(
            instance=instance,
            data=self.form_data(instance, **extra_data),
            request=request,
        )
        if form.is_valid():
            form.save()

        return form


class TestProfileForm(BaseTestProfileForm):
    def setUp(self):
        self.user = UserFactory()

    def test_email_in_use_does_not_reveal_it(self):
        other_user = UserFactory()
        form = ProfileForm(
            instance=self.user, data=self.form_data(self.user, email=other_user.email)
        )
        # No "already exists" error, that would reveal the address is registered.
        # The address is checked in the email change flow instead.
        self.assertTrue(form.is_valid())

    def test_can_change_email(self):
        new_email = "me@another.com"
        self.submit_form(instance=self.user, email=new_email)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, new_email)

    def test_case_only_change_keeps_stored_email(self):
        self.user.email = "Bob@example.com"
        self.user.save()
        form = self.submit_form(instance=self.user, email="bob@example.com")
        self.assertEqual(form.cleaned_data["email"], "Bob@example.com")
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "Bob@example.com")

    def test_unchanged_legacy_non_ascii_email_can_save(self):
        self.user.email = "b\u0131ll@example.com"
        self.user.save()
        form = self.submit_form(instance=self.user, email="b\u0131ll@example.com")
        self.assertTrue(form.is_valid(), form.errors)

    def test_cant_set_slack_name(self):
        slack_name = "@foobar"
        self.submit_form(instance=self.user, slack=slack_name)
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.slack, slack_name)


class TestStaffProfileForm(BaseTestProfileForm):
    def setUp(self):
        self.staff = StaffFactory()

    def test_cant_change_email_oauth(self):
        new_email = "me@this.com"
        request = RequestFactory().get("/")
        request.session = {
            "_auth_user_backend": "social_core.backends.google.GoogleOAuth2"
        }
        self.submit_form(instance=self.staff, request=request, email=new_email)
        self.staff.refresh_from_db()
        self.assertNotEqual(new_email, self.staff.email)

    def test_can_set_slack_name(self):
        slack_name = "@foobar"
        self.submit_form(instance=self.staff, slack=slack_name)

        self.staff.refresh_from_db()
        self.assertEqual(self.staff.slack, slack_name)

    def test_can_set_slack_name_with_trailing_space(self):
        self.submit_form(instance=self.staff, slack="@foobar ")

        self.staff.refresh_from_db()
        self.assertEqual(self.staff.slack, "@foobar")

    def test_cant_set_slack_name_with_space(self):
        slack_name = "@ foobar"
        form = self.submit_form(instance=self.staff, slack=slack_name)
        self.assertFalse(form.is_valid())

        self.staff.refresh_from_db()
        self.assertNotEqual(self.staff.slack, slack_name)

    def test_auto_prepend_at(self):
        slack_name = "foobar"
        self.submit_form(instance=self.staff, slack=slack_name)

        self.staff.refresh_from_db()
        self.assertEqual(self.staff.slack, "@" + slack_name)

    def test_can_clear_slack_name(self):
        slack_name = ""
        self.submit_form(instance=self.staff, slack=slack_name)

        self.staff.refresh_from_db()
        self.assertEqual(self.staff.slack, slack_name)


@pytest.mark.django_db
def test_become_user_form_query_count(django_assert_num_queries):
    # create a three user
    UserFactory(is_superuser=False)
    UserFactory(is_superuser=False)
    UserFactory(is_superuser=False)

    # Enable query counting and verify only 2 queries are made
    with django_assert_num_queries(2):
        # This should trigger 2 queries:
        # 1. Get active non-superusers
        # 2. Prefetch related groups
        form = BecomeUserForm()
        # Access choices to trigger query execution
        list(form.fields["user_pk"].choices)


class TestCustomUserAdminFormEmail(TestCase):
    def clean_email(self, email, instance=None):
        form = CustomUserEditForm(instance=instance or User())
        form.cleaned_data = {"email": email}
        return form.clean_email()

    def test_rejects_duplicate_in_other_case(self):
        UserFactory(email="taken@example.com")
        with self.assertRaises(ValidationError):
            self.clean_email("Taken@Example.com")

    def test_allows_own_email(self):
        user = UserFactory(email="mine@example.com")
        self.assertEqual(
            self.clean_email("Mine@example.com", instance=user), "Mine@example.com"
        )

    def test_unchanged_email_of_case_duplicate_is_allowed(self):
        UserFactory(email="Bob@example.com")
        user = UserFactory(email="bob@example.com")
        self.assertEqual(
            self.clean_email("bob@example.com", instance=user), "bob@example.com"
        )

    def test_rejects_non_ascii_local_part(self):
        with self.assertRaises(ValidationError):
            self.clean_email("b\u0131ll@gmail.com")

    def test_non_ascii_domain_to_punycode(self):
        self.assertEqual(
            self.clean_email("kalle@sj\u00f6boda.se"), "kalle@xn--sjboda-xxa.se"
        )


class TestCustomAuthenticationForm(TestCase):
    def test_username_is_an_email_input(self):
        form = CustomAuthenticationForm(request=RequestFactory().get("/"))
        html = str(form["username"])
        assert 'type="email"' in html
        assert 'autocomplete="username webauthn"' in html
        assert "autofocus" in html
        assert 'maxlength="254"' in html
