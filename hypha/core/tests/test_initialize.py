from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from wagtail.models import Site


class TestInitialize(TestCase):
    def initialize(self, email, password):
        answers = ["hypha.test", email, password, "9001"]
        with patch("click.prompt", side_effect=answers):
            call_command("initialize")

    def test_second_run_updates_the_password(self):
        # The command sets the domain of the site with this id.
        site = Site.objects.filter(pk=2).first()
        if not site:
            root_page = Site.objects.get(is_default_site=True).root_page
            Site.objects.create(pk=2, hostname="apply.test", root_page=root_page)
        for password in ("first-password", "second-password"):
            self.initialize("admin@sj\u00f6boda.se", password)
        user = get_user_model().objects.get(email="admin@xn--sjboda-xxa.se")
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.check_password("second-password"))
