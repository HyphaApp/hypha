import json
from unittest.mock import Mock, patch

import pytest
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from hypha.apply.funds.tests.factories import ApplicationSubmissionFactory
from hypha.apply.users.tests.factories import ApplicantFactory, StaffFactory

pytest.importorskip("argostranslate", reason="Optional translate dependencies")


@override_settings(APPLICATION_TRANSLATIONS_ENABLED=True)
class TestTranslateViews(TestCase):
    def setUp(self):
        cache.clear()
        self.submission = ApplicationSubmissionFactory()
        self.submission.form_data["title"] = "Original title"
        self.submission.save()
        self.client.force_login(StaffFactory())

        def get_translation(from_code, to_code):
            if (from_code, to_code) != ("fr", "en"):
                raise ValueError
            return Mock(translate=lambda text: f"EN: {text}")

        patches = [
            patch(
                "hypha.apply.translate.utils.get_translation",
                side_effect=get_translation,
            ),
            patch("hypha.apply.translate.utils.get_lang_name", side_effect=str.upper),
            patch(
                "hypha.apply.translate.translate.get_language_pairs",
                return_value=[("fr_en", "French → English")],
            ),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def partial_url(self):
        return reverse(
            "funds:submissions:partial-translate-answers", args=[self.submission.pk]
        )

    def test_modal_lists_installed_pairs_and_preselects_current(self):
        response = self.client.get(
            reverse("funds:submissions:translate", args=[self.submission.pk]),
            headers={"Hx-Current-Url": "http://testserver/x/?fl=fr&tl=en"},
        )
        self.assertContains(
            response, '<option value="fr_en" selected>French → English</option>'
        )

    def test_partial_translates_answers(self):
        response = self.client.get(
            self.partial_url(),
            {"lang": "fr_en"},
            headers={"Hx-Current-Url": "http://testserver/x/?tab=1"},
        )
        self.assertContains(response, "translated from FR to EN")
        self.assertEqual(
            response["HX-Replace-Url"],
            f"{self.submission.get_absolute_url()}?tab=1&fl=fr&tl=en",
        )
        trigger = json.loads(response["HX-Trigger"])
        self.assertEqual(
            trigger["translatedSubmission"]["appTitle"], "EN: Original title"
        )

    def test_partial_clears_translation(self):
        response = self.client.get(
            self.partial_url(),
            headers={"Hx-Current-Url": "http://testserver/x/?fl=fr&tl=en"},
        )
        self.assertNotContains(response, "translated from")
        self.assertEqual(response["HX-Replace-Url"], self.submission.get_absolute_url())

    def test_partial_invalid_language(self):
        response = self.client.get(self.partial_url(), {"lang": "de_en"})
        self.assertEqual(response.status_code, 400)

    def test_detail_view_with_translation_params(self):
        url = self.submission.get_absolute_url()
        response = self.client.get(url, {"fl": "fr", "tl": "en"})
        self.assertContains(response, "EN: Original title")

        response = self.client.get(url, {"fl": "de", "tl": "en"})
        self.assertRedirects(response, url)

    def test_applicant_is_denied(self):
        self.client.force_login(ApplicantFactory())
        response = self.client.get(self.partial_url(), {"lang": "fr_en"})
        self.assertEqual(response.status_code, 403)

    @override_settings(APPLICATION_TRANSLATIONS_ENABLED=False)
    def test_disabled(self):
        response = self.client.get(self.partial_url(), {"lang": "fr_en"})
        self.assertEqual(response.status_code, 404)
