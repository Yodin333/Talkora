"""Offline English ↔ Japanese translation module (PySide6-free).

Provides:
- :mod:`app.translation.language_detector` - supported languages and script detection
- :mod:`app.translation.translator` - lazy Argos Translate wrapper + model management
- :mod:`app.translation.translation_manager` - queued translation, click-only speech
  and model operations behind a plain-Python event API
- :mod:`app.translation.errors` - typed, user-safe errors

This package never imports PySide6 and never calls the AI conversation provider.
"""
