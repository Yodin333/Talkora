"""Typed voice-engine errors with user-safe messages (PySide6-free)."""

from __future__ import annotations


class VoiceError(Exception):
    """Base class for voice pipeline failures (message is safe to display)."""


class AudioError(VoiceError):
    """Microphone / speaker / audio-file problem."""


class MicrophoneError(AudioError):
    """The microphone could not be opened or stopped delivering audio."""


class PlaybackError(AudioError):
    """Audio playback through the speaker failed."""


class SpeechToTextError(VoiceError):
    """Faster-Whisper failed to load or transcribe."""


class TTSError(VoiceError):
    """Kokoro speech generation failed."""


class TTSCancelled(VoiceError):
    """A speech request was cancelled before it finished."""


class WakeWordError(VoiceError):
    """The local wake-word engine could not load or score audio."""
