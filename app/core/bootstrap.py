"""Wire the real voice/AI services into an :class:`Assistant` (PySide6-free).

Called once by the desktop entry point (``app.interface.main_window.run``).
Tests build fakes instead and never call this function.

Offline English ↔ Japanese translation shares the same ``AudioManager`` and
``TTSManager`` instances so there is one audio owner and one persistent speech
worker for chat, voice and translation.

Stage 6: SQLite-backed conversation history and personal memory stores are
created here and passed to the Assistant via history_provider.
Stage 7: Persistent settings store with validation and defaults.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from app.ai.providers.base import ChatProvider
from app.ai.providers.groq_provider import GroqProvider
from app.core.settings import create_settings_store
from app.storage import create_database, create_history_store, create_memory_store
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
    * Stage 6: Creates/opens SQLite database and initializes history/memory stores.
    * Stage 7: Creates/opens persistent settings store, applies settings to engine.
    """
    paths = get_paths(data_dir=data_dir).ensure()
    load_env(env_file if env_file is not None else paths.env_file)

    # Stage 6: SQLite database + history/memory stores
    db = create_database(paths)
    history_store = create_history_store(db)
    memory_store = create_memory_store(db)

    # Stage 7: Settings store
    settings_store = create_settings_store(db)

    audio = AudioManager()
    tts = TTSManager(paths.audio_cache_dir)
    wake = OpenWakeWordEngine(paths.wakeword_models_dir, phrase=DEFAULT_WAKE_PHRASE)

    # Read voice settings for Assistant constructor
    voice = settings_store.get("voice.tts_voice")
    speed = settings_store.get("voice.tts_speed")
    tts_lang = settings_store.get("voice.tts_lang")

    # Select provider based on settings
    provider = _create_provider(settings_store)

    # Default history provider reads from the most recent conversation
    def default_history_provider() -> Sequence[dict]:
        convs = history_store.list_conversations()
        if not convs:
            return []
        return history_store.get_history_for_provider(convs[0].id, max_messages=20)

    effective_history_provider = history_provider or default_history_provider

    # Build system prompt with custom instructions
    from .assistant import DEFAULT_SYSTEM_PROMPT
    custom_instructions = settings_store.get("ai.custom_instructions")
    reply_language = settings_store.get("ai.reply_language")
    system_prompt = _build_system_prompt(DEFAULT_SYSTEM_PROMPT, custom_instructions, reply_language)

    assistant = Assistant(
        audio=audio,
        vad=SileroVadModel(),
        stt=SpeechToText(),
        tts=tts,
        provider=provider,
        history_provider=effective_history_provider,
        memory_provider=memory_store.get_all_memories_text,
        wake=wake,
        wake_enabled=settings_store.get("voice.wake_enabled"),
        wake_phrase=settings_store.get("voice.wake_phrase"),
        system_prompt=system_prompt,
        voice=voice,
        speed=speed,
        tts_lang=tts_lang,
    )
    translation = TranslationManager(
        translator=ArgosTranslator(paths.translation_dir),
        audio=audio,
        tts=tts,
        stop_other_speech=assistant.stop_speech_if_active,
    )
    assistant.attach_translation(translation)

    # Attach stores for UI access (EngineBridge will expose them)
    assistant._history_store = history_store
    assistant._memory_store = memory_store
    assistant._settings_store = settings_store
    assistant._db = db

    return assistant


def _create_provider(settings_store) -> ChatProvider:
    """Create the AI provider based on settings."""
    provider_type = settings_store.get("ai.provider")
    if provider_type == "custom":
        base_url = settings_store.get("ai.custom_base_url")
        model = settings_store.get("ai.custom_model")
        api_key = settings_store.get("ai.custom_api_key")
        if base_url and model:
            from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
            return OpenAICompatibleProvider(base_url=base_url, model=model, api_key=api_key)
        # Fall back to Groq if custom not fully configured
    # Default: Groq
    from app.ai.providers.groq_provider import GroqProvider
    return GroqProvider()


def _apply_settings_to_engine(paths, settings_store) -> None:
    """Apply settings that affect engine initialization (theme handled by UI)."""
    # Voice settings that affect AudioManager/VAD initialization
    # These will be applied when the voice session starts via Assistant.set_*
    pass


def _build_system_prompt(base_prompt: str, custom_instructions: str, reply_language: str) -> str:
    """Build the final system prompt with custom instructions and reply language."""
    parts = [base_prompt]

    # Add reply language instruction
    if reply_language == "en":
        parts.append("\nAlways reply in English.")
    elif reply_language == "ja":
        parts.append("\n常に日本語で返答してください。")
    elif reply_language == "ne":
        parts.append("\nसधै नेपालीमा उत्तर दिनुहोस्।")
    elif reply_language == "custom":
        # Custom rule is stored in custom_instructions
        pass
    # "auto" means no explicit language instruction

    # Add custom instructions (after identity line, per D-022)
    if custom_instructions and custom_instructions.strip():
        parts.append(f"\nAdditional instructions: {custom_instructions.strip()}")

    return "".join(parts)
