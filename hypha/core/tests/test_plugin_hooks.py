import djp
from django.test import TestCase

from hypha.apply.funds.blocks import TitleBlock
from hypha.apply.funds.tests.factories import (
    ApplicationSubmissionFactory,
    LabFactory,
    RoundFactory,
)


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


def title_field_id(fields):
    return next(field.id for field in fields if isinstance(field.block, TitleBlock))


class TestPluginHooks(TestCase):
    def register(self):
        plugin = TitlePlugin()
        djp.pm.register(plugin)
        self.addCleanup(djp.pm.unregister, plugin)
        return plugin

    def test_no_plugin_changes_nothing(self):
        round_page = RoundFactory()
        fields = round_page.get_form_fields()
        self.assertIn(title_field_id(round_page.get_defined_fields()), fields)

        submission = ApplicationSubmissionFactory(form_data__title="My title")
        submission.refresh_from_db()
        self.assertEqual(submission.title, "My title")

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

    def test_submission_clean_on_create(self):
        self.register()
        submission = ApplicationSubmissionFactory(form_data__title="My title")
        submission.refresh_from_db()
        self.assertEqual(submission.title, "Set by plugin")
        self.assertEqual(submission.live_revision.form_data["title"], "Set by plugin")

    def test_submission_clean_on_revision(self):
        plugin = self.register()
        submission = ApplicationSubmissionFactory()
        plugin.title = "Changed by plugin"
        submission.create_revision(by=submission.user)
        submission.refresh_from_db()
        self.assertEqual(submission.title, "Changed by plugin")
        self.assertEqual(
            submission.live_revision.form_data["title"], "Changed by plugin"
        )
