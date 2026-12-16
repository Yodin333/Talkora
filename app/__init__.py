"""Personal AI application package.

Layers:
- ``app.core``       — configuration, events, logging, orchestration (no UI imports)
- ``app.voice``      — microphone, VAD, speech-to-text, text-to-speech, wake word
- ``app.ai``         — provider-independent AI interface and conversation logic
- ``app.storage``    — SQLite conversation history and personal memory
- ``app.interface``  — PySide6 desktop interface (depends on core, never the reverse)
"""

__version__ = "0.1.0.dev0"
