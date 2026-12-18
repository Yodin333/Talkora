"""Wire the real voice/AI services into an :class:`Assistant` (PySide6-free).

Called once by the desktop entry point (``app.interface.main_window.run``).
Tests build fakes instead and never call this function.

Offline English ↔ Japanese translation shares the same ``AudioManager`` and
``TTSManager`` instances so there is one audio owner and one persistent speech
worker for chat, voice and translation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from app.ai.providers.groq_provider import GroqProvider
from app.translation.translation_manager import TranslationManager
from app.translation.translator import ArgosTranslator
from app.voice.audio_manager import AudioManager
from app.voice.speech_to_text import SpeechToText
from app.voice.text_to_speech import TTSManager
from app.voice.vad import SileroVadModel
from app.voice.wake_word import DEFAULT_WAKE_PHRASE, OpenWakeWordEngine

from .assistant import Assistant
from .config import get_paths, load_env


def create_assistant(
    history_provider: Callable[[], Sequence[dict]] | None = None,
    *,
    env_file: Path | None = None,
    data_dir: Path | None = None,
) -> Assistant:
    """Create the production Assistant with real engines.

    * Ensures the runtime data directories exist (``%LOCALAPPDATA%/PersonalAI``).
    * Loads the project ``.env`` (``GROQ_API_KEY``) without overriding real
      environment variables and without logging values.
    * Models are **not** loaded here: the Assistant warms VAD, Whisper, the
      local wake-word model and the speech worker lazily on the first voice
      session. Argos Translate is imported lazily on the first offline
      translation, never at startup.
    * Offline translation is attached to the Assistant and shares the single
      ``AudioManager`` and ``TTSManager``.
    """
    paths = get_paths(data_dir=data_dir).ensure()
    load_env(env_file if env_file is not None else paths.env_file)

    audio = AudioManager()
    tts = TTSManager(paths.audio_cache_dir)
    wake = OpenWakeWordEngine(paths.wakeword_models_dir, phrase=DEFAULT_WAKE_PHRASE)
    assistant = Assistant(
        audio=audio,
        vad=SileroVadModel(),
        stt=SpeechToText(),
        tts=tts,
        provider=GroqProvider(),
        history_provider=history_provider,
        wake=wake,
        wake_enabled=True,
        wake_phrase=DEFAULT_WAKE_PHRASE,
    )
    translation = TranslationManager(
        translator=ArgosTranslator(paths.translation_dir),
        audio=audio,
        tts=tts,
        stop_other_speech=assistant.stop_speech_if_active,
    )
    assistant.attach_translation(translation)
    return assistant
