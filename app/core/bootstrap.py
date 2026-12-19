"""Wire the real voice/AI services into an :class:`Assistant` (PySide6-free).

Called once by the desktop entry point (``app.interface.main_window.run``).
Tests build fakes instead and never call this function.

Offline English ↔ Japanese translation shares the same ``AudioManager`` and
``TTSManager`` instances so there is one audio owner and one persistent speech
worker for chat, voice and translation.

Stage 6: SQLite-backed conversation history and personal memory stores are
created here and passed to the Assistant via history_provider.
Stage 7: Persistent settings store with validation and defaults.
Stage 7.5: Provider-independent AI connection store (DPAPI secrets) and
UnifiedAIService wired for zero-restart runtime provider switching.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Sequence

from .config import configure_cpu_environment

# Must happen before torch/Whisper/kokoro-related modules are imported.
configure_cpu_environment()

from app.ai.service import ActiveConnectionManager, UnifiedAIService
from app.core.ai_connections import AIConnectionService
from app.core.settings import create_settings_store
from app.storage import (
    create_connection_store,
    create_database,
    create_history_store,
    create_memory_store,
)
from app.translation.catalog import PackageCatalog
from app.translation.translation_manager import TranslationManager
from app.translation.translator import ArgosTranslator
from app.voice.audio_manager import AudioManager
from app.voice.speech_to_text import SpeechToText
from app.voice.text_to_speech import TTSManager
from app.voice.vad import SileroVadModel
from app.voice.wake_word import DEFAULT_WAKE_PHRASE, OpenWakeWordEngine, parse_custom_wake_phrases

from .assistant import Assistant
from .config import get_paths, load_env


def _apply_torch_thread_limit() -> None:
    """Cap torch worker threads; safe to call even without torch installed."""
    try:
        import torch  # type: ignore

        threads = int(os.environ.get("PERSONAL_AI_TORCH_THREADS", "2"))
        torch.set_num_threads(max(1, threads))
        try:
            torch.set_num_interop_threads(1)
        except Exception:
            # Interop threads can only be configured before parallel work starts.
            pass
    except Exception:
        pass


def create_assistant(
    history_provider: Callable[[], Sequence[dict]] | None = None,
    *,
    env_file: Path | None = None,
    data_dir: Path | None = None,
) -> Assistant:
    """Create the production Assistant with real engines."""
    paths = get_paths(data_dir=data_dir).ensure()
    load_env(env_file if env_file is not None else paths.env_file)
    _apply_torch_thread_limit()

    # Stage 6: SQLite database + history/memory stores
    db = create_database(paths)
    history_store = create_history_store(db)
    memory_store = create_memory_store(db)

    # Stage 7: Settings store
    settings_store = create_settings_store(db)

    # Stage 7.5: Provider-independent AI connections + UnifiedAIService
    connection_store = create_connection_store(db)
    connection_store.migrate_legacy_if_needed(
        legacy_settings=settings_store.get_all(),
        env_groq_key=os.environ.get("GROQ_API_KEY", ""),
    )
    active_manager = ActiveConnectionManager()
    unified_provider = UnifiedAIService(active_manager)
    ai_service = AIConnectionService(connection_store, active_manager, unified_provider)
    ai_service.apply_runtime_connections()

    audio = AudioManager()
    tts = TTSManager(paths.audio_cache_dir)
    custom_wake_phrases = parse_custom_wake_phrases(settings_store.get("voice.custom_wake_phrases"))
    wake = OpenWakeWordEngine(
        paths.wakeword_models_dir,
        phrase=settings_store.get("voice.wake_phrase") or DEFAULT_WAKE_PHRASE,
        custom_phrases=custom_wake_phrases,
    )

    # Read voice settings for Assistant constructor
    voice = settings_store.get("voice.tts_voice")
    speed = settings_store.get("voice.tts_speed")
    tts_lang = settings_store.get("voice.tts_lang")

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
        provider=unified_provider,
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
        catalog=PackageCatalog(paths.translation_dir),
        stop_other_speech=assistant.stop_speech_if_active,
    )
    assistant.attach_translation(translation)

    # Attach stores & services for UI access (EngineBridge will expose them)
    assistant._history_store = history_store
    assistant._memory_store = memory_store
    assistant._settings_store = settings_store
    assistant._connection_store = connection_store
    assistant._ai_service = ai_service
    assistant._db = db

    return assistant


def _apply_settings_to_engine(paths, settings_store) -> None:
    """Apply settings that affect engine initialization (theme handled by UI)."""
    pass


def _build_system_prompt(base_prompt: str, custom_instructions: str, reply_language: str) -> str:
    """Build the final system prompt with custom instructions and reply language."""
    parts = [base_prompt]

    if reply_language == "en":
        parts.append("\nAlways reply in English.")
    elif reply_language == "ja":
        parts.append("\n常に日本語で返答してください。")
    elif reply_language == "ne":
        parts.append("\nसधै नेपालीमा उत्तर दिनुहोस्।")
    elif reply_language == "custom":
        pass

    if custom_instructions and custom_instructions.strip():
        parts.append(f"\nAdditional instructions: {custom_instructions.strip()}")

    return "".join(parts)
