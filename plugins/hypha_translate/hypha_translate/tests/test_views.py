import json
from unittest.mock import Mock, patch

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from hypha.apply.funds.tests.factories import ApplicationSubmissionFactory
from hypha.apply.users.tests.factories import ApplicantFactory, StaffFactory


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
            patch("hypha_translate.utils.get_translation", side_effect=get_translation),
            patch("hypha_translate.utils.get_lang_name", side_effect=str.upper),
            patch(
                "hypha_translate.views.get_language_pairs",
                return_value=[("fr_en", "French → English")],
            ),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def answers_url(self):
        return reverse("hypha_translate:answers", args=[self.submission.pk])

    def test_modal_lists_installed_pairs_and_preselects_current(self):
        response = self.client.get(
            reverse("hypha_translate:modal", args=[self.submission.pk]),
            headers={"Hx-Current-Url": "http://testserver/x/?fl=fr&tl=en"},
        )
        self.assertContains(
            response, '<option value="fr_en" selected>French → English</option>'
        )

    def test_answers_translated(self):
        response = self.client.get(
            self.answers_url(),
            {"lang": "fr_en"},
            headers={"Hx-Current-Url": "http://testserver/x/?tab=1"},
        )
        self.assertContains(response, "translated from FR to EN")
        self.assertContains(response, "Proposal Information")
        self.assertEqual(
            response["HX-Replace-Url"],
            f"{self.submission.get_absolute_url()}?tab=1&fl=fr&tl=en",
        )
        trigger = json.loads(response["HX-Trigger"])
        self.assertEqual(
            trigger["translatedSubmission"]["appTitle"], "EN: Original title"
        )
        self.assertIn("showMessage", trigger)

    def test_answers_initial_load_has_no_message(self):
        response = self.client.get(self.answers_url(), {"lang": "fr_en", "initial": 1})
        self.assertNotIn("showMessage", json.loads(response["HX-Trigger"]))

    def test_answers_translation_cleared(self):
        response = self.client.get(
            self.answers_url(),
            headers={"Hx-Current-Url": "http://testserver/x/?fl=fr&tl=en"},
        )
        self.assertNotContains(response, "translated from")
        self.assertEqual(response["HX-Replace-Url"], self.submission.get_absolute_url())

    def test_answers_invalid_language(self):
        response = self.client.get(self.answers_url(), {"lang": "de_en"})
        self.assertEqual(response.status_code, 400)

    def test_applicant_is_denied(self):
        self.client.force_login(ApplicantFactory())
        response = self.client.get(self.answers_url(), {"lang": "fr_en"})
        self.assertEqual(response.status_code, 403)


class TestTemplateHooks(TestCase):
    def setUp(self):
        self.submission = ApplicationSubmissionFactory()
        self.modal_url = reverse("hypha_translate:modal", args=[self.submission.pk])
        self.answers_url = reverse("hypha_translate:answers", args=[self.submission.pk])

    def test_staff_get_translate_button_and_indicator(self):
        self.client.force_login(StaffFactory())
        response = self.client.get(self.submission.get_absolute_url())
        self.assertContains(response, self.modal_url)
        self.assertContains(response, 'id="translate-card-loading"')
        self.assertNotContains(response, self.answers_url)

    def test_translation_in_url_is_loaded(self):
        self.client.force_login(StaffFactory())
        response = self.client.get(
            self.submission.get_absolute_url(), {"fl": "fr", "tl": "en"}
        )
        self.assertContains(response, f"{self.answers_url}?lang=fr_en&amp;initial=1")

    def test_applicant_gets_nothing(self):
        applicant = ApplicantFactory()
        submission = ApplicationSubmissionFactory(user=applicant)
        self.client.force_login(applicant)
        response = self.client.get(submission.get_absolute_url())
        self.assertNotContains(response, "translate-card-loading")
        self.assertNotContains(
            response, reverse("hypha_translate:modal", args=[submission.pk])
        )
