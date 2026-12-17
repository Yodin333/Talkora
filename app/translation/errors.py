"""Typed, user-safe errors for offline translation (PySide6-free)."""

from __future__ import annotations


class TranslationError(Exception):
    """Base class for translation errors whose message is safe to show in the UI."""


class EmptyTextError(TranslationError):
    """Raised when there is no text to detect or translate."""


class TextTooLongError(TranslationError):
    """Raised when input exceeds the supported single-request length."""


class UnsupportedLanguageError(TranslationError):
    """Raised for unsupported languages/scripts or ambiguous auto-detection."""


class SameLanguageError(TranslationError):
    """Raised when source and target language are the same."""


class ModelNotInstalledError(TranslationError):
    """Raised when the requested translation direction has no usable model."""

    def __init__(self, from_code: str, to_code: str, *, broken: bool = False) -> None:
        from .language_detector import pair_label

        self.from_code = from_code
        self.to_code = to_code
        self.broken = bool(broken)
        label = pair_label(from_code, to_code)
        if broken:
            message = (
                f"The {label} offline translation model is incomplete. "
                "Remove it in Offline models and install it again."
            )
        else:
            message = (
                f"The {label} offline translation model is not installed. "
                "Install it once in Offline models below; after that this "
                "direction works without internet."
            )
        super().__init__(message)


class ModelOperationError(TranslationError):
    """Raised when installing or removing a translation model fails."""


class ModelOperationCancelled(TranslationError):
    """Raised when a model installation is cancelled by the user or shutdown."""


class TranslationFailedError(TranslationError):
    """Raised when the local translation engine fails to translate text."""


__all__ = [
    "EmptyTextError",
    "ModelNotInstalledError",
    "ModelOperationCancelled",
    "ModelOperationError",
    "SameLanguageError",
    "TextTooLongError",
    "TranslationError",
    "TranslationFailedError",
    "UnsupportedLanguageError",
]
