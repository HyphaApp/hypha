import os
import subprocess
import sys
from unittest.mock import patch

import djp
from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from hypha.apply.funds.blocks import (
    EmailBlock,
    FullNameBlock,
    TitleBlock,
    ValueBlock,
)
from hypha.apply.funds.models import Round
from hypha.apply.funds.tests.factories import (
    ApplicationSubmissionFactory,
    LabFactory,
    RoundFactory,
)
from hypha.apply.funds.tests.test_views import prepare_form_data
from hypha.apply.review.tests.factories import ReviewFactory
from hypha.apply.stream_forms.blocks import UploadableMediaBlock
from hypha.apply.users.tests.factories import ApplicantFactory, StaffFactory


class TitlePlugin:
    """Hides the title field and sets the title server side."""

    title = "Set by plugin"

    @djp.hookimpl
    def form_field_hidden(self, form, block, struct_value):
        if isinstance(block, TitleBlock):
            return True

    @djp.hookimpl
    def submission_clean(self, submission):
        submission.form_data["title"] = self.title


class PublicIdTitlePlugin:
    """Sets the title from the submission's public id."""

    @djp.hookimpl
    def submission_clean(self, submission):
        submission.form_data["title"] = f"Application {submission.public_id}"


class CountingPlugin:
    """Counts submission_clean calls."""

    def __init__(self):
        self.calls = 0

    @djp.hookimpl
    def submission_clean(self, submission):
        self.calls += 1


class HideAllPlugin:
    """Tries to hide every field."""

    @djp.hookimpl
    def form_field_hidden(self, form, block, struct_value):
        return True


def register(test, plugin_class):
    plugin = plugin_class()
    djp.pm.register(plugin)
    test.addCleanup(djp.pm.unregister, plugin)
    return plugin


def field_id(fields, block_class):
    return next(field.id for field in fields if isinstance(field.block, block_class))


def title_field_id(fields):
    return field_id(fields, TitleBlock)


class TestPluginHooks(TestCase):
    def register(self, plugin_class=TitlePlugin):
        return register(self, plugin_class)

    def test_field_hidden_on_apply_page(self):
        self.register()
        for page in (RoundFactory(), LabFactory()):
            with self.subTest(page=page):
                fields = page.get_form_fields()
                self.assertNotIn(title_field_id(page.get_defined_fields()), fields)
                self.assertTrue(fields)

    def test_field_hidden_on_submission_edit(self):
        submission = ApplicationSubmissionFactory()
        self.register()
        fields = submission.get_form_fields()
        self.assertNotIn(title_field_id(submission.form_fields), fields)
        self.assertTrue(fields)

    def test_submission_clean_on_create_and_revision(self):
        plugin = self.register()
        submission = ApplicationSubmissionFactory(form_data__title="My title")
        submission.refresh_from_db()
        self.assertEqual(submission.title, "Set by plugin")
        self.assertEqual(submission.live_revision.form_data["title"], "Set by plugin")

        plugin.title = "Changed by plugin"
        submission.create_revision(by=submission.user)
        submission.refresh_from_db()
        self.assertEqual(submission.title, "Changed by plugin")
        self.assertEqual(
            submission.live_revision.form_data["title"], "Changed by plugin"
        )

    def test_submission_clean_on_create_sees_public_id(self):
        self.register(PublicIdTitlePlugin)
        submission = ApplicationSubmissionFactory()
        submission.refresh_from_db()
        self.assertTrue(submission.public_id)
        expected = f"Application {submission.public_id}"
        self.assertEqual(submission.title, expected)
        self.assertEqual(submission.live_revision.form_data["title"], expected)

    def test_submission_clean_not_called_on_plain_save(self):
        submission = ApplicationSubmissionFactory()
        submission.refresh_from_db()
        form_data = submission.raw_data
        plugin = self.register(CountingPlugin)
        submission.lead = StaffFactory()
        submission.save()
        self.assertEqual(plugin.calls, 0)
        submission.refresh_from_db()
        self.assertEqual(submission.raw_data.keys(), form_data.keys())
        self.assertEqual(
            submission.title, form_data[title_field_id(submission.form_fields)]
        )

    def test_never_hidden_blocks_kept(self):
        round_page = RoundFactory()
        defined = round_page.get_defined_fields()
        self.register(HideAllPlugin)
        fields = round_page.get_form_fields()
        self.assertIn(field_id(defined, FullNameBlock), fields)
        self.assertIn(field_id(defined, EmailBlock), fields)
        file_field_ids = [
            field.id
            for field in defined
            if isinstance(field.block, UploadableMediaBlock)
        ]
        self.assertTrue(file_field_ids)
        for file_field_id in file_field_ids:
            self.assertIn(file_field_id, fields)
        self.assertNotIn(title_field_id(defined), fields)

    def test_non_application_forms_unaffected(self):
        review = ReviewFactory()
        fields = list(review.get_form_fields())
        self.assertTrue(fields)
        self.register(HideAllPlugin)
        self.assertEqual(list(review.get_form_fields()), fields)


class TestCopyOpenCallSubmission(TestCase):
    def setUp(self):
        self.submission = ApplicationSubmissionFactory(
            status="com_open_call", form_data__title="My title"
        )
        self.title_id = title_field_id(self.submission.form_fields)

    def get_initial(self):
        # Load the round as a request does, the factory's one has a cached parent.
        round_page = Round.objects.get(id=self.submission.round_id)
        return round_page.get_initial_data_open_call_submission(self.submission.id)

    def test_title_copied(self):
        self.assertEqual(self.get_initial()[self.title_id], "My title (please edit)")

    def test_no_title(self):
        self.submission.form_data.pop("title")
        self.submission.save()
        self.submission.refresh_from_db()
        self.assertIsNone(self.submission.title)
        initial = self.get_initial()
        self.assertTrue(initial)
        self.assertNotIn(self.title_id, initial)


class TestSettingsError(SimpleTestCase):
    def test_settings_error_not_masked(self):
        """Django imports failing settings twice, hooks must only be added once."""
        result = subprocess.run(
            [sys.executable, "manage.py", "check"],
            cwd=settings.BASE_DIR,
            env={
                **os.environ,
                "DJANGO_SETTINGS_MODULE": "hypha.settings.test",
                "REVIEW_OTHERS_VISIBLE": "bogus",
            },
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("REVIEW_OTHERS_VISIBLE must be", result.stderr)
        self.assertNotIn("already registered", result.stderr)


class HideTitleAndValuePlugin:
    """Hides the title and value fields, without setting them server side."""

    @djp.hookimpl
    def form_field_hidden(self, form, block, struct_value):
        if isinstance(block, (TitleBlock, ValueBlock)):
            return True


@patch("hypha.apply.funds.views.submission_edit.messenger")
class TestHiddenFieldsOnEdit(TestCase):
    """Editing replaces form data with the posted fields, as documented in
    docs/references/plugins.md: a hidden field's stored value is dropped
    unless a submission_clean plugin sets it again. Only the title is kept."""

    def setUp(self):
        self.user = ApplicantFactory()
        self.client.force_login(self.user, backend=settings.CUSTOM_AUTH_BACKEND)
        self.submission = ApplicationSubmissionFactory(
            user=self.user, status="more_info", form_data__title="Stored title"
        )
        self.submission.refresh_from_db()

    def post_edit(self, action="submit"):
        data = prepare_form_data(self.submission)
        data.pop(title_field_id(self.submission.form_fields))
        response = self.client.post(
            reverse("funds:submissions:edit", args=(self.submission.id,)),
            {action: True, **data},
        )
        self.assertEqual(response.status_code, 302)
        self.submission.refresh_from_db()

    def test_hidden_value_dropped_but_title_kept(self, messenger):
        self.assertTrue(self.submission.form_data["value"])
        register(self, HideTitleAndValuePlugin)
        self.post_edit()
        form_data = self.submission.live_revision.form_data
        self.assertNotIn("value", form_data)
        self.assertNotIn(field_id(self.submission.form_fields, ValueBlock), form_data)
        self.assertEqual(form_data["title"], "Stored title")
        self.assertEqual(self.submission.title, "Stored title")

    def test_hidden_title_kept_in_draft(self, messenger):
        register(self, HideTitleAndValuePlugin)
        self.post_edit(action="save")
        draft = self.submission.draft_revision
        self.assertNotEqual(draft, self.submission.live_revision)
        self.assertEqual(draft.form_data["title"], "Stored title")

        # Submitting keeps the title of the open draft.
        draft.form_data["title"] = "Draft title"
        draft.save()
        self.post_edit()
        self.assertEqual(self.submission.title, "Draft title")

    def test_submission_clean_sets_hidden_value(self, messenger):
        register(self, TitlePlugin)
        self.post_edit()
        self.assertEqual(
            self.submission.live_revision.form_data["title"], "Set by plugin"
        )
        self.assertEqual(self.submission.title, "Set by plugin")
