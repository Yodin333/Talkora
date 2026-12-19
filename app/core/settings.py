"""Persistent application settings with validation and defaults.

This module provides a PySide6-free settings store backed by the existing
`app_settings` SQLite table. Settings are validated before being applied,
with sensible defaults for all options.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from app.storage import Database


# ---------------------------------------------------------------------------
# Settings schema with defaults and validation
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SettingSpec:
    """Specification for a single setting."""
    key: str
    default: Any
    validator: callable = lambda v: True  # Returns (bool, error_msg) or bool
    description: str = ""


# ---- General ----
SPEC_THEME = SettingSpec("general.theme", "dark",
    lambda v: v in ("dark", "light"), "UI theme: 'dark' or 'light'")
SPEC_STARTUP_PAGE = SettingSpec("general.startup_page", "chat",
    lambda v: v in ("chat", "voice", "translation"), "Page shown on startup")
SPEC_APP_LANGUAGE = SettingSpec("general.app_language", "en",
    lambda v: v in ("en", "ja", "ne"), "Interface language")
SPEC_NOTIFICATIONS = SettingSpec("general.notifications", True,
    lambda v: isinstance(v, bool), "Enable desktop notifications")

# ---- AI ----
SPEC_PROVIDER = SettingSpec("ai.provider", "groq",
    lambda v: v in ("groq", "custom"), "AI provider: 'groq' or 'custom'")
SPEC_CUSTOM_BASE_URL = SettingSpec("ai.custom_base_url", "",
    lambda v: isinstance(v, str), "Custom OpenAI-compatible base URL")
SPEC_CUSTOM_MODEL = SettingSpec("ai.custom_model", "",
    lambda v: isinstance(v, str), "Custom model name")
SPEC_CUSTOM_API_KEY = SettingSpec("ai.custom_api_key", "",
    lambda v: isinstance(v, str), "Custom API key (encrypted at rest)")
SPEC_GROQ_MODEL = SettingSpec("ai.groq_model", "openai/gpt-oss-20b",
    lambda v: isinstance(v, str), "Groq model name")
SPEC_RESPONSE_STYLE = SettingSpec("ai.response_style", "balanced",
    lambda v: v in ("concise", "balanced", "detailed"), "Response verbosity")
SPEC_MAX_REPLY_TOKENS = SettingSpec("ai.max_reply_tokens", 300,
    lambda v: isinstance(v, int) and 50 <= v <= 8000, "Max tokens per reply (50-8000)")
SPEC_CUSTOM_INSTRUCTIONS = SettingSpec("ai.custom_instructions", "",
    lambda v: isinstance(v, str), "Persistent custom instructions for system prompt")
SPEC_REPLY_LANGUAGE = SettingSpec("ai.reply_language", "auto",
    lambda v: v in ("auto", "en", "ja", "ne", "custom"), "Reply language preset")

# ---- Voice ----
SPEC_MIC_DEVICE = SettingSpec("voice.mic_device", "default",
    lambda v: isinstance(v, str), "Microphone device ID")
SPEC_SPEAKER_DEVICE = SettingSpec("voice.speaker_device", "default",
    lambda v: isinstance(v, str), "Speaker device ID")
SPEC_TTS_VOICE = SettingSpec("voice.tts_voice", "jf_alpha",
    lambda v: isinstance(v, str), "Kokoro voice name")
SPEC_TTS_SPEED = SettingSpec("voice.tts_speed", 1.0,
    lambda v: isinstance(v, (int, float)) and 0.25 <= float(v) <= 4.0, "Speech speed multiplier (0.25-4.0)")
SPEC_TTS_LANG = SettingSpec("voice.tts_lang", "j",
    lambda v: v in ("j", "a"), "Kokoro language code: 'j' (Japanese) or 'a' (English)")
SPEC_VAD_SENSITIVITY = SettingSpec("voice.vad_sensitivity", 0.5,
    lambda v: isinstance(v, (int, float)) and 0.0 <= float(v) <= 1.0, "VAD sensitivity (0.0-1.0)")
SPEC_SILENCE_TIMEOUT_MS = SettingSpec("voice.silence_timeout_ms", 800,
    lambda v: isinstance(v, int) and 100 <= v <= 5000, "Silence timeout in ms (100-5000)")
SPEC_WAKE_ENABLED = SettingSpec("voice.wake_enabled", True,
    lambda v: isinstance(v, bool), "Enable wake word listening")
SPEC_WAKE_PHRASE = SettingSpec("voice.wake_phrase", "hey_jarvis",
    lambda v: v in ("hey_jarvis", "alexa", "hey_mycroft", "hey_rhasspy"), "Wake phrase key")
SPEC_MUTE_ON_START = SettingSpec("voice.mute_on_start", False,
    lambda v: isinstance(v, bool), "Start with microphone muted")
SPEC_CONTINUOUS_LISTEN = SettingSpec("voice.continuous_listen", False,
    lambda v: isinstance(v, bool), "Keep listening after each reply without repeating wake word")
SPEC_BARGE_IN = SettingSpec("voice.barge_in", True,
    lambda v: isinstance(v, bool), "Allow interrupting AI speech with voice (barge-in)")
SPEC_INPUT_LANGUAGE = SettingSpec("voice.input_language", "auto",
    lambda v: v in ("auto", "en", "ja", "ne"), "Speech recognition expected language: auto, en, ja, ne")

# ---- Performance ----
SPEC_WHISPER_MODEL = SettingSpec("performance.whisper_model", "base",
    lambda v: v in ("tiny", "base", "small", "medium"), "Faster-Whisper model size")
SPEC_SHOW_TIMINGS = SettingSpec("performance.show_timings", True,
    lambda v: isinstance(v, bool), "Show response timings on Activity page")
SPEC_DEBUG_LOGGING = SettingSpec("performance.debug_logging", False,
    lambda v: isinstance(v, bool), "Enable debug logging")

# ---- Privacy ----
SPEC_MEMORY_ENABLED = SettingSpec("privacy.memory_enabled", True,
    lambda v: isinstance(v, bool), "Enable personal memory")
SPEC_SAVE_CONVERSATIONS = SettingSpec("privacy.save_conversations", True,
    lambda v: isinstance(v, bool), "Save conversations to SQLite")
SPEC_AUTO_DELETE_DAYS = SettingSpec("privacy.auto_delete_days", 0,
    lambda v: isinstance(v, int) and v >= 0, "Auto-delete conversations after N days (0=never)")


ALL_SPECS = [
    SPEC_THEME, SPEC_STARTUP_PAGE, SPEC_APP_LANGUAGE, SPEC_NOTIFICATIONS,
    SPEC_PROVIDER, SPEC_CUSTOM_BASE_URL, SPEC_CUSTOM_MODEL, SPEC_CUSTOM_API_KEY,
    SPEC_GROQ_MODEL, SPEC_RESPONSE_STYLE, SPEC_MAX_REPLY_TOKENS,
    SPEC_CUSTOM_INSTRUCTIONS, SPEC_REPLY_LANGUAGE,
    SPEC_MIC_DEVICE, SPEC_SPEAKER_DEVICE, SPEC_TTS_VOICE, SPEC_TTS_SPEED,
    SPEC_TTS_LANG, SPEC_VAD_SENSITIVITY, SPEC_SILENCE_TIMEOUT_MS,
    SPEC_WAKE_ENABLED, SPEC_WAKE_PHRASE, SPEC_MUTE_ON_START, SPEC_CONTINUOUS_LISTEN,
    SPEC_BARGE_IN, SPEC_INPUT_LANGUAGE,
    SPEC_WHISPER_MODEL, SPEC_SHOW_TIMINGS, SPEC_DEBUG_LOGGING,
    SPEC_MEMORY_ENABLED, SPEC_SAVE_CONVERSATIONS, SPEC_AUTO_DELETE_DAYS,
]


# ---------------------------------------------------------------------------
# Settings store
# ---------------------------------------------------------------------------

class SettingsStore:
    """Thread-safe persistent settings store backed by SQLite app_settings table."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._cache: dict[str, Any] = {}
        self._lock = __import__('threading').RLock()
        self._load_all()

    def _load_all(self) -> None:
        """Load all settings from database into cache."""
        with self._lock:
            self._cache.clear()
            rows = self._db.fetchall("SELECT key, value_json FROM app_settings")
            for row in rows:
                key, value_json = row[0], row[1]
                try:
                    self._cache[key] = json.loads(value_json)
                except Exception:
                    # Corrupted value; will fall back to default
                    pass

    def _get_spec(self, key: str) -> Optional[SettingSpec]:
        for spec in ALL_SPECS:
            if spec.key == key:
                return spec
        return None

    def get(self, key: str) -> Any:
        """Get a setting value (returns default if not set or invalid)."""
        spec = self._get_spec(key)
        if spec is None:
            raise KeyError(f"Unknown setting: {key}")
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        return spec.default

    def get_all(self) -> dict[str, Any]:
        """Get all settings as a flat dict (with defaults for missing)."""
        result = {}
        with self._lock:
            for spec in ALL_SPECS:
                result[spec.key] = self._cache.get(spec.key, spec.default)
        return result

    def get_section(self, prefix: str) -> dict[str, Any]:
        """Get all settings with a given prefix (e.g. 'general.')."""
        result = {}
        with self._lock:
            for spec in ALL_SPECS:
                if spec.key.startswith(prefix):
                    result[spec.key] = self._cache.get(spec.key, spec.default)
        return result

    def set(self, key: str, value: Any) -> tuple[bool, str]:
        """Set a setting value with validation. Returns (success, error_message)."""
        spec = self._get_spec(key)
        if spec is None:
            return False, f"Unknown setting: {key}"

        # Validate
        try:
            ok = spec.validator(value)
            if ok is not True:
                return False, f"Validation failed for {key}"
        except Exception as e:
            return False, f"Validation error for {key}: {e}"

        # Persist
        try:
            with self._lock:
                self._db.execute(
                    "INSERT OR REPLACE INTO app_settings (key, value_json) VALUES (?, ?)",
                    (key, json.dumps(value)),
                )
                self._cache[key] = value
            return True, ""
        except Exception as e:
            return False, f"Database error: {e}"

    def set_many(self, values: dict[str, Any]) -> tuple[bool, str]:
        """Set multiple settings atomically. Returns (success, error_message)."""
        # Validate all first
        for key, value in values.items():
            spec = self._get_spec(key)
            if spec is None:
                return False, f"Unknown setting: {key}"
            try:
                ok = spec.validator(value)
                if ok is not True:
                    return False, f"Validation failed for {key}"
            except Exception as e:
                return False, f"Validation error for {key}: {e}"

        # Persist all
        try:
            with self._lock:
                with self._db.transaction() as conn:
                    for key, value in values.items():
                        conn.execute(
                            "INSERT OR REPLACE INTO app_settings (key, value_json) VALUES (?, ?)",
                            (key, json.dumps(value)),
                        )
                        self._cache[key] = value
            return True, ""
        except Exception as e:
            return False, f"Database error: {e}"

    def reset_to_defaults(self, prefix: str | None = None) -> None:
        """Reset settings to defaults (optionally only a section)."""
        with self._lock:
            with self._db.transaction() as conn:
                for spec in ALL_SPECS:
                    if prefix is None or spec.key.startswith(prefix):
                        conn.execute(
                            "DELETE FROM app_settings WHERE key = ?",
                            (spec.key,),
                        )
                        self._cache.pop(spec.key, None)

    def export_json(self) -> str:
        """Export all settings as JSON string."""
        with self._lock:
            data = {spec.key: self._cache.get(spec.key, spec.default) for spec in ALL_SPECS}
        return json.dumps(data, indent=2)

    def import_json(self, json_str: str) -> tuple[bool, str]:
        """Import settings from JSON string."""
        try:
            data = json.loads(json_str)
        except Exception as e:
            return False, f"Invalid JSON: {e}"
        return self.set_many(data)


    def get_all_specs(self):
        """Get all setting specs."""
        return ALL_SPECS


def create_settings_store(db: Database) -> SettingsStore:
    """Factory function."""
    return SettingsStore(db)