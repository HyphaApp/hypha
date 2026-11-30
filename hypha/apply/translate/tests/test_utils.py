from unittest.mock import Mock, patch

import pytest
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from hypha.apply.funds.tests.factories import ApplicationSubmissionFactory
from hypha.apply.stream_forms.blocks import (
    CharFieldBlock,
    RadioButtonsFieldBlock,
    TextFieldBlock,
)
from hypha.apply.utils.blocks import RichTextFieldBlock

pytest.importorskip("argostranslate", reason="Optional translate dependencies")

from hypha.apply.translate.utils import (  # noqa: E402
    get_translated_form_data,
    translate_html,
    translate_submission,
)


def pig_latin(text: str) -> str:
    """Fake translation, e.g. 'hypha is cool' -> 'yphahay isway oolcay'."""
    return " ".join(
        f"{word}way" if word[0] in "aeiou" else f"{word[1:]}{word[0]}ay"
        for word in text.lower().split()
    )


def fake_translation():
    return Mock(translate=Mock(side_effect=pig_latin))


class TestTranslateHtml(SimpleTestCase):
    def setUp(self):
        self.translation = fake_translation()

    def assertTranslates(self, html, expected):
        self.assertEqual(translate_html(html, self.translation), expected)

    def test_plain_text(self):
        self.assertTranslates(
            "Just a plain text field", "ustjay away lainpay exttay ieldfay"
        )

    def test_mixed_formatting_is_translated_as_one_sentence(self):
        self.assertTranslates(
            "<p>Hello from a <em>Hyper Text</em> field</p>",
            "<p>ellohay romfay away yperhay exttay ieldfay</p>",
        )
        self.translation.translate.assert_called_once_with(
            "Hello from a Hyper Text field"
        )

    def test_wrapping_formatting_is_kept(self):
        self.assertTranslates(
            "<p><strong>Hypha rocks</strong></p><p>yeah</p>",
            "<p><strong>yphahay ocksray</strong></p><p>eahyay</p>",
        )

    def test_nested_blocks(self):
        self.assertTranslates(
            "<ul><li>Hello <ul><li>nested item</li></ul></li></ul>",
            "<ul><li>ellohay<ul><li>estednay itemway</li></ul></li></ul>",
        )

    def test_empty_blocks_and_comments_are_untouched(self):
        html = "<p> - </p><!-- a comment --><p><br/></p>"
        self.assertTranslates(html, html)
        self.translation.translate.assert_not_called()


class TestGetTranslatedFormData(TestCase):
    def setUp(self):
        cache.clear()
        self.submission = ApplicationSubmissionFactory()
        self.translation = fake_translation()
        patcher = patch(
            "hypha.apply.translate.utils.get_translation",
            return_value=self.translation,
        )
        self.get_translation = patcher.start()
        self.addCleanup(patcher.stop)

    def field_id(self, block_class):
        return next(
            field.id
            for field in self.submission.form_fields
            if isinstance(field.block, block_class)
        )

    def test_translates_only_free_text_fields(self):
        char_id = self.field_id(CharFieldBlock)
        text_id = self.field_id(TextFieldBlock)
        rich_text_id = self.field_id(RichTextFieldBlock)
        self.submission.form_data["title"] = "My great project"
        self.submission.form_data[char_id] = "Short answer"
        self.submission.form_data[text_id] = "Plain answer"
        self.submission.form_data[rich_text_id] = "<p>Long <em>answer</em></p>"

        translated = get_translated_form_data(self.submission, "en", "fr")

        self.assertEqual(
            translated,
            {
                "title": "ymay reatgay rojectpay",
                char_id: "hortsay answerway",
                text_id: "lainpay answerway",
                rich_text_id: "<p>onglay answerway</p>",
            },
        )
        self.assertNotIn(self.field_id(RadioButtonsFieldBlock), translated)

    def test_results_are_cached_until_the_answers_change(self):
        get_translated_form_data(self.submission, "en", "fr")
        calls = self.translation.translate.call_count
        get_translated_form_data(self.submission, "en", "fr")
        self.assertEqual(self.translation.translate.call_count, calls)

        self.submission.form_data["title"] = "A new title"
        get_translated_form_data(self.submission, "en", "fr")
        self.assertGreater(self.translation.translate.call_count, calls)

    def test_invalid_languages_raise_also_when_cached(self):
        get_translated_form_data(self.submission, "en", "fr")
        self.get_translation.side_effect = ValueError
        with self.assertRaises(ValueError):
            get_translated_form_data(self.submission, "en", "fr")

    def test_translate_submission_updates_instance(self):
        self.submission.form_data["title"] = "My great project"
        with patch("hypha.apply.translate.utils.get_lang_name", side_effect=str.upper):
            context = translate_submission(self.submission, "en", "fr")

        self.assertEqual(context, {"from_lang_name": "EN", "to_lang_name": "FR"})
        self.assertEqual(self.submission.title, "ymay reatgay rojectpay")
        self.assertEqual(self.submission.form_data["title"], "ymay reatgay rojectpay")
