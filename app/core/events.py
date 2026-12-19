"""Plain-Python events and state ids shared between the core engine and the UI.

PySide6-free: the Qt layer (``app.interface.bridge``) translates these events
into signals. State ids match the keys used by the interface (``VOICE_STATES``).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Union


class AssistantState(str, Enum):
    IDLE = "idle"
    AWAITING_WAKE = "awaiting_wake"
    LISTENING = "listening"
    SPEECH_DETECTED = "speech_detected"
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"
    GENERATING_SPEECH = "generating_speech"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"
    ERROR = "error"
    OFFLINE = "offline"


@dataclass(frozen=True)
class StateChanged:
    state: AssistantState
    detail: str = ""


@dataclass(frozen=True)
class UserUtterance:
    """A user message recognised by speech-to-text (voice mode)."""

    text: str
    language: str = ""
    source: str = "voice"


@dataclass(frozen=True)
class ReplyStarted:
    """The assistant started generating a reply (placeholder may be shown)."""


@dataclass(frozen=True)
class ReplyDelta:
    """Incremental reply text. Stage 3 sends one delta with the full reply."""

    text: str


@dataclass(frozen=True)
class ReplyFinished:
    """End of a reply. ``text`` is empty when cancelled or failed."""

    text: str
    cancelled: bool = False


@dataclass(frozen=True)
class ErrorOccurred:
    """User-facing error message (already safe to display)."""

    message: str
    recoverable: bool = True


@dataclass(frozen=True)
class TimingEvent:
    """Per-turn latency/memory instrumentation (Stage 4).

    Durations are seconds relative to the start of the turn's provider request
    (``None`` when the stage did not happen, e.g. speech on a text-only turn).
    ``ram_mb`` and ``cpu_percent`` are process samples for the same turn;
    ``cpu_percent`` is an average percentage of one core. ``turn_id`` is
    monotonic across the engine's lifetime.
    """

    turn_id: int
    capture_s: float | None = None
    stt_s: float | None = None
    first_token_s: float | None = None
    text_complete_s: float | None = None
    first_audio_s: float | None = None
    total_s: float | None = None
    ram_mb: float | None = None
    cpu_percent: float | None = None
    cancelled: bool = False


@dataclass(frozen=True)
class WakeWordDetected:
    """The local wake-word engine recognized the configured phrase."""

    phrase: str
    score: float = 0.0


@dataclass(frozen=True)
class WakeStateChanged:
    """Wake-word feature state for the UI (Stage 5)."""

    enabled: bool
    phrase: str  # phrase key, e.g. "hey_jarvis"
    label: str = ""  # human-readable label, e.g. "Hey Jarvis"
    available: bool = True
    detail: str = ""


@dataclass(frozen=True)
class MicStatusChanged:
    """Live microphone hardware indicator (active/muted) for the UI."""

    active: bool
    muted: bool = False
    detail: str = ""


@dataclass(frozen=True)
class BackupFallbackUsed:
    """Emitted when the AI service falls back to a configured backup connection."""

    primary_label: str
    backup_label: str
    reason: str = ""


AssistantEvent = Union[
    StateChanged,
    UserUtterance,
    ReplyStarted,
    ReplyDelta,
    ReplyFinished,
    ErrorOccurred,
    TimingEvent,
    WakeWordDetected,
    WakeStateChanged,
    MicStatusChanged,
    BackupFallbackUsed,
]
