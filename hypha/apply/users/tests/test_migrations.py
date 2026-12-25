from importlib import import_module
from io import StringIO
from unittest.mock import patch

from django.apps import apps
from django.test import TestCase

from .factories import UserFactory

convert_email_domains = import_module(
    "hypha.apply.users.migrations.0031_convert_non_ascii_email_domains"
).convert_email_domains


class TestConvertEmailDomains(TestCase):
    def migrate(self, *users):
        """Return the addresses of `users` after the migration, and its output."""
        with patch("sys.stdout", new_callable=StringIO) as stdout:
            convert_email_domains(apps, None)
        for user in users:
            user.refresh_from_db()
        return [user.email for user in users], stdout.getvalue()

    def assertSkipped(self, *emails):
        emails = list(emails)
        users = [UserFactory(email=email) for email in emails]
        migrated, output = self.migrate(*users)
        self.assertEqual(migrated, emails)
        self.assertIn(f"{len(emails)} account(s)", output)
        self.assertIn(", ".join(str(user.pk) for user in users), output)

    def test_converts_domain(self):
        users = [UserFactory(email=e) for e in ("Kalle@sj\u00f6boda.se", "Bob@a.com")]
        migrated, output = self.migrate(*users)
        self.assertEqual(migrated, ["Kalle@xn--sjboda-xxa.se", "Bob@a.com"])
        self.assertEqual(output, "")

    def test_skips_domain_mail_did_not_go_to(self):
        self.assertSkipped("kalle@stra\u00dfe.de")

    def test_skips_address_of_another_account(self):
        UserFactory(email="KALLE@xn--sjboda-xxa.se")
        self.assertSkipped("kalle@sj\u00f6boda.se")

    def test_skips_all_accounts_that_would_get_the_same_address(self):
        self.assertSkipped("kalle@sj\u00f6boda.se", "Kalle@sj\u00f6boda.se")
