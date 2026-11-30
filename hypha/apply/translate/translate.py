"""Thin wrapper around argostranslate.

This is the only module that imports argostranslate, so the rest of Hypha can
import it lazily and run without the optional "translate" dependencies.
"""

import argostranslate.package
import argostranslate.translate
from argostranslate.translate import ITranslation


def get_translation(from_code: str, to_code: str) -> ITranslation:
    """Get the installed translation between two languages.

    Args:
        from_code: the ISO 639 code of the original language
        to_code: the ISO 639 code of the language to translate to

    Returns:
        An argostranslate translation, call `.translate(text)` on it.

    Raises:
        ValueError: if no package for the requested languages is installed
    """
    if from_code != to_code:
        from_lang = argostranslate.translate.get_language_from_code(from_code)
        to_lang = argostranslate.translate.get_language_from_code(to_code)
        if (
            from_lang
            and to_lang
            and (translation := from_lang.get_translation(to_lang))
        ):
            return translation
    raise ValueError(f"No translation installed for {from_code} -> {to_code}")


def get_language_pairs() -> list[tuple[str, str]]:
    """List the installed translation packages as choices.

    Returns:
        A list of `("<from code>_<to code>", "<from name> → <to name>")`, sorted by name.
    """
    return sorted(
        (
            (
                f"{package.from_code}_{package.to_code}",
                f"{package.from_name} → {package.to_name}",
            )
            for package in argostranslate.package.get_installed_packages()
        ),
        key=lambda pair: pair[1],
    )


def get_lang_name(code: str) -> str | None:
    """Get the human readable name of an installed language."""
    if language := argostranslate.translate.get_language_from_code(code):
        return language.name
    return None
