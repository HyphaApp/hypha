from unittest.mock import Mock, patch

import pytest
from django.test import SimpleTestCase

pytest.importorskip("argostranslate", reason="Optional translate dependencies")

from hypha.apply.translate.translate import (  # noqa: E402
    get_lang_name,
    get_language_pairs,
    get_translation,
)


def mock_language(code, translations_to=()):
    language = Mock(code=code)
    language.name = code.upper()
    language.get_translation = lambda to: (
        f"{code}->{to.code}" if to.code in translations_to else None
    )
    return language


LANGUAGES = {
    "ar": mock_language("ar", ["en"]),
    "fr": mock_language("fr", ["en"]),
    "en": mock_language("en", ["fr"]),
}


@patch(
    "argostranslate.translate.get_language_from_code",
    side_effect=LANGUAGES.get,
)
class TestGetTranslation(SimpleTestCase):
    def test_installed_translation(self, _mock):
        self.assertEqual(get_translation("ar", "en"), "ar->en")

    def test_missing_translation(self, _mock):
        for from_code, to_code in [("en", "ar"), ("de", "en"), ("en", "de")]:
            with self.assertRaises(ValueError):
                get_translation(from_code, to_code)

    def test_same_language(self, _mock):
        with self.assertRaises(ValueError):
            get_translation("en", "en")

    def test_get_lang_name(self, _mock):
        self.assertEqual(get_lang_name("ar"), "AR")
        self.assertIsNone(get_lang_name("de"))


class TestGetLanguagePairs(SimpleTestCase):
    def test_pairs_sorted_by_label(self):
        packages = [
            Mock(from_code="fr", to_code="en", from_name="French", to_name="English"),
            Mock(from_code="ar", to_code="en", from_name="Arabic", to_name="English"),
        ]
        with patch(
            "argostranslate.package.get_installed_packages", return_value=packages
        ):
            self.assertEqual(
                get_language_pairs(),
                [("ar_en", "Arabic → English"), ("fr_en", "French → English")],
            )
