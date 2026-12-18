"""Supported languages and offline source-language detection.

Only English (``en``) and Japanese (``ja``) are supported by design. Detection
uses lightweight Unicode script analysis — no model download, no network and no
PySide6. Unsupported or ambiguous scripts raise an explicit
:class:`UnsupportedLanguageError` instead of silently choosing a language.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from .errors import EmptyTextError, UnsupportedLanguageError


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    native_name: str

    @property
    def label(self) -> str:
        if self.native_name and self.native_name != self.name:
            return f"{self.native_name} ({self.name})"
        return self.name


LANGUAGES: dict[str, Language] = {
    "en": Language("en", "English", "English"),
    "ja": Language("ja", "Japanese", "日本語"),
}
SUPPORTED_CODES: tuple[str, ...] = ("en", "ja")
SUPPORTED_PAIRS: tuple[tuple[str, str], ...] = (("en", "ja"), ("ja", "en"))
# Auto-detect is deliberately narrower than the installable catalog: only
# scripts with reliable offline Unicode rules are detected automatically.
DETECTABLE_CODES: tuple[str, ...] = SUPPORTED_CODES

_KANA_RANGES: tuple[tuple[int, int], ...] = (
    (0x3041, 0x3096),  # Hiragana letters
    (0x309D, 0x309F),  # Hiragana iteration marks
    (0x30A1, 0x30FA),  # Katakana letters
    (0x30FC, 0x30FF),  # Katakana prolonged sound mark / iteration marks
    (0x31F0, 0x31FF),  # Katakana phonetic extensions
    (0xFF66, 0xFF9F),  # Halfwidth katakana
)
_HAN_RANGES: tuple[tuple[int, int], ...] = (
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0x20000, 0x2FA1F),
)
_DEVANAGARI_RANGES: tuple[tuple[int, int], ...] = (
    (0x0900, 0x097F),
    (0x1CD0, 0x1CFF),
    (0xA8E0, 0xA8FF),
)
_OTHER_SCRIPTS: tuple[tuple[str, tuple[tuple[int, int], ...]], ...] = (
    ("Korean (Hangul)", ((0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F), (0xAC00, 0xD7AF))),
    ("Cyrillic script", ((0x0400, 0x052F), (0x2DE0, 0x2DFF), (0xA640, 0xA69F))),
    ("Arabic script", ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))),
    ("Hebrew script", ((0x0590, 0x05FF),)),
    ("Greek script", ((0x0370, 0x03FF), (0x1F00, 0x1FFF))),
    ("Thai script", ((0x0E00, 0x0E7F),)),
)


def _in_ranges(codepoint: int, ranges: tuple[tuple[int, int], ...]) -> bool:
    for low, high in ranges:
        if low <= codepoint <= high:
            return True
    return False


def language_name(code: str) -> str:
    """Human-readable label for a supported language code."""
    language = LANGUAGES.get(code)
    return language.label if language is not None else code


def pair_label(from_code: str, to_code: str) -> str:
    """Human-readable direction label, e.g. ``English → 日本語 (Japanese)``."""
    return f"{language_name(from_code)} → {language_name(to_code)}"


def pair_key(from_code: str, to_code: str) -> str:
    """Stable key for a direction, e.g. ``en_ja``."""
    return f"{from_code}_{to_code}"


def is_detectable(code: str) -> bool:
    """Whether automatic script detection can produce this language code."""
    return str(code or "").strip().lower() in DETECTABLE_CODES


def opposite(code: str) -> str:
    """Return the other supported language code."""
    if code == "en":
        return "ja"
    if code == "ja":
        return "en"
    raise UnsupportedLanguageError(
        f"Language {code!r} is not supported. Only English ↔ Japanese translation is available."
    )


def detect_language(text: str) -> str:
    """Detect ``"en"`` or ``"ja"`` from Unicode script usage.

    Raises:
        EmptyTextError: there is no text.
        UnsupportedLanguageError: the text uses an unsupported script, contains
            no letters, or is Han-only (ambiguous between Japanese and Chinese).
    """
    if not isinstance(text, str) or not text.strip():
        raise EmptyTextError("Enter text to translate.")

    kana = 0
    han = 0
    latin = 0
    devanagari = 0
    other: dict[str, int] = {}

    for char in text:
        if not char.isalpha():
            continue
        codepoint = ord(char)
        if _in_ranges(codepoint, _KANA_RANGES):
            kana += 1
            continue
        if _in_ranges(codepoint, _HAN_RANGES):
            han += 1
            continue
        if _in_ranges(codepoint, _DEVANAGARI_RANGES):
            devanagari += 1
            continue
        name = unicodedata.name(char, "")
        if "LATIN" in name:
            latin += 1
            continue
        detected = None
        for script_name, ranges in _OTHER_SCRIPTS:
            if _in_ranges(codepoint, ranges):
                detected = script_name
                break
        if detected is None:
            detected = "an unsupported script"
        other[detected] = other.get(detected, 0) + 1

    if devanagari:
        raise UnsupportedLanguageError(
            "Nepali (Devanagari script) is not supported. Only English ↔ Japanese "
            "translation is available."
        )
    if other:
        script = max(other, key=other.get)  # type: ignore[arg-type]
        if script == "an unsupported script":
            raise UnsupportedLanguageError(
                "Unsupported text detected. Only English and Japanese are supported."
            )
        raise UnsupportedLanguageError(
            f"Detected {script}, which is not supported. Only English ↔ Japanese "
            "translation is available."
        )

    if kana > 0:
        return "ja"
    if han > 0:
        if latin == 0:
            raise UnsupportedLanguageError(
                "This looks like kanji-only text, which could be Japanese or Chinese. "
                "Chinese is not supported; select 日本語 (Japanese) as the source "
                "language manually if this is Japanese."
            )
        raise UnsupportedLanguageError(
            "Could not confidently detect the language. Use only English or Japanese, "
            "or select the source language manually."
        )
    if latin > 0:
        return "en"

    raise UnsupportedLanguageError(
        "No English or Japanese text was detected. Enter text in English or 日本語."
    )


__all__ = [
    "LANGUAGES",
    "SUPPORTED_CODES",
    "SUPPORTED_PAIRS",
    "DETECTABLE_CODES",
    "Language",
    "detect_language",
    "is_detectable",
    "language_name",
    "opposite",
    "pair_key",
    "pair_label",
]
