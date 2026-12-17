"""Wire the real voice/AI services into an :class:`Assistant` (PySide6-free).

Called once by the desktop entry point (``app.interface.main_window.run``).
Tests build fakes instead and never call this function.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from app.ai.providers.groq_provider import GroqProvider
from app.voice.audio_manager import AudioManager
from app.voice.speech_to_text import SpeechToText
from app.voice.text_to_speech import TTSManager
from app.voice.vad import SileroVadModel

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
    * Models are **not** loaded here: the Assistant warms VAD, Whisper and the
      Kokoro worker lazily on the first voice session.
    """
    paths = get_paths(data_dir=data_dir).ensure()
    load_env(env_file if env_file is not None else paths.env_file)
    return Assistant(
        audio=AudioManager(),
        vad=SileroVadModel(),
        stt=SpeechToText(),
        tts=TTSManager(paths.audio_cache_dir),
        provider=GroqProvider(),
        history_provider=history_provider,
    )
