"""Unit tests for offline source-language detection (English ↔ Japanese only)."""

from __future__ import annotations

import pytest

from app.translation.errors import EmptyTextError, UnsupportedLanguageError
from app.translation.language_detector import (
    LANGUAGES,
    SUPPORTED_CODES,
    SUPPORTED_PAIRS,
    detect_language,
    language_name,
    opposite,
    pair_key,
    pair_label,
)


def test_supported_languages_and_pairs():
    assert SUPPORTED_CODES == ("en", "ja")
    assert SUPPORTED_PAIRS == (("en", "ja"), ("ja", "en"))
    assert set(LANGUAGES) == {"en", "ja"}
    assert LANGUAGES["ja"].label == "日本語 (Japanese)"
    assert LANGUAGES["en"].label == "English"


def test_labels_and_helpers():
    assert language_name("en") == "English"
    assert language_name("ja") == "日本語 (Japanese)"
    assert language_name("fr") == "fr"
    assert pair_label("en", "ja") == "English → 日本語 (Japanese)"
    assert pair_key("ja", "en") == "ja_en"
    assert opposite("en") == "ja"
    assert opposite("ja") == "en"
    with pytest.raises(UnsupportedLanguageError):
        opposite("fr")


@pytest.mark.parametrize(
    "text",
    [
        "Hello world.",
        "Hello, 123!",
        "This is English with punctuation: yes?",
        "OK",
    ],
)
def test_detects_english(text):
    assert detect_language(text) == "en"


@pytest.mark.parametrize(
    "text",
    [
        "こんにちは",
        "コンピューター",
        "こんにちは世界",
        "カタカナと漢字",
        "ひらがなだけ",
        "こんにちは！",
        "Hello こんにちは",
    ],
)
def test_detects_japanese(text):
    assert detect_language(text) == "ja"


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_empty_text_raises(text):
    with pytest.raises(EmptyTextError):
        detect_language(text)


@pytest.mark.parametrize(
    "text",
    [
        "世界",  # Han-only: ambiguous Japanese/Chinese
        "日本語",  # Han-only
        "世界 hello",  # mixed Han + Latin without kana
    ],
)
def test_ambiguous_han_raises_unsupported(text):
    with pytest.raises(UnsupportedLanguageError) as excinfo:
        detect_language(text)
    assert "English" in str(excinfo.value) or "日本語" in str(excinfo.value) or "detect" in str(excinfo.value)


def test_nepali_devanagari_raises_explicit_unsupported_error():
    with pytest.raises(UnsupportedLanguageError) as excinfo:
        detect_language("नमस्ते संसार")
    message = str(excinfo.value)
    assert "Nepali" in message
    assert "English ↔ Japanese" in message


@pytest.mark.parametrize(
    ("text", "script_word"),
    [
        ("안녕하세요", "Korean"),
        ("Привет", "Cyrillic"),
        ("مرحبا", "Arabic"),
        ("Γεια σου", "Greek"),
        ("สวัสดี", "Thai"),
    ],
)
def test_other_scripts_raise_unsupported(text, script_word):
    with pytest.raises(UnsupportedLanguageError) as excinfo:
        detect_language(text)
    assert script_word in str(excinfo.value)


def test_non_letter_text_raises_unsupported():
    with pytest.raises(UnsupportedLanguageError):
        detect_language("123 !!! ...")
