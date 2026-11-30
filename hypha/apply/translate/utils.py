import hashlib
import json

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from django.core.cache import cache

from hypha.apply.funds.blocks import TitleBlock
from hypha.apply.stream_forms.blocks import CharFieldBlock, TextFieldBlock

from .translate import get_lang_name, get_translation

# Translated answers are cached, keyed on the source text, so edits invalidate them.
CACHE_TIMEOUT = 60 * 60 * 24 * 7

# Only free text answers are translated, not names, e-mails, numbers, dates etc.
TRANSLATABLE_BLOCKS = (TitleBlock, CharFieldBlock, TextFieldBlock)

# Elements whose text content is translated as one unit, to give the model full context.
TEXT_BLOCKS = [
    "p",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "td",
    "th",
    "dt",
    "dd",
    "caption",
    "figcaption",
]


def _has_text(text: str) -> bool:
    return bool(text.strip(" -\n\t"))


def _single_wrapper(element: Tag) -> Tag:
    """Descend into elements that wrap all the content, e.g. `<p><strong>text</strong></p>`."""
    while True:
        children = [
            child
            for child in element.contents
            if not (isinstance(child, NavigableString) and not child.strip())
        ]
        if len(children) != 1 or not isinstance(children[0], Tag):
            return element
        element = children[0]


def translate_html(html: str, translation) -> str:
    """Translate a plain text or HTML string.

    Each text block (paragraph, list item, heading etc.) is translated as a whole, so
    inline formatting mixed into a block is dropped to give the model the full sentence:
    `<p>Hey <strong>y'all</strong></p>` -> `<p>Hey y'all</p>` (but translated). Formatting
    wrapping the whole block, like `<p><strong>Hey y'all</strong></p>`, is kept.

    Args:
        html: the string to translate
        translation: an argostranslate translation, see `translate.get_translation()`

    Returns:
        The translated string
    """
    soup = BeautifulSoup(html, "html.parser")
    if not soup.find():
        return translation.translate(html.strip())

    for element in [soup, *soup.find_all(TEXT_BLOCKS)]:
        if element is soup or element.find(TEXT_BLOCKS):
            # Container with nested text blocks, only translate its own loose text.
            for string in element.find_all(string=True, recursive=False):
                if not isinstance(string, Comment) and _has_text(string):
                    string.replace_with(translation.translate(string.strip()))
        elif _has_text(text := element.get_text()):
            _single_wrapper(element).string = translation.translate(text.strip())

    return str(soup)


def get_translated_form_data(submission, from_code: str, to_code: str) -> dict:
    """Translate the free text answers of a submission.

    Args:
        submission: the submission to translate
        from_code: the ISO 639 code of the original language
        to_code: the ISO 639 code of the language to translate to

    Returns:
        A dict with the translated values, keyed like `submission.form_data`

    Raises:
        ValueError: if no package for the requested languages is installed
    """
    translation = get_translation(from_code, to_code)

    source = {}
    form_data = submission.form_data
    for field in submission.form_fields:
        block = field.block
        if not isinstance(block, TRANSLATABLE_BLOCKS):
            continue
        if isinstance(block, CharFieldBlock) and field.value.get("format") in (
            "email",
            "url",
        ):
            continue
        # The title is normally stored with its block name rather than the field id.
        key = field.id
        if isinstance(block, TitleBlock) and key not in form_data:
            key = block.name
        value = form_data.get(key)
        if isinstance(value, str) and _has_text(value):
            source[key] = value

    digest = hashlib.sha256(
        json.dumps([from_code, to_code, source], sort_keys=True).encode()
    ).hexdigest()

    return cache.get_or_set(
        f"submission_translation:{digest}",
        lambda: {
            key: translate_html(value, translation) for key, value in source.items()
        },
        CACHE_TIMEOUT,
    )


def translate_submission(submission, from_code: str, to_code: str) -> dict:
    """Replace the answers of a submission instance with translated ones, for display only.

    Returns:
        Template context describing the translation.

    Raises:
        ValueError: if no package for the requested languages is installed
    """
    translated = get_translated_form_data(submission, from_code, to_code)
    submission.form_data = {**submission.form_data, **translated}
    return {
        "from_lang_name": get_lang_name(from_code),
        "to_lang_name": get_lang_name(to_code),
    }
