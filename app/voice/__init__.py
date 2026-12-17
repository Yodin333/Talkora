"""Voice engine: microphone, Silero VAD, Faster-Whisper, Kokoro TTS, wake word.

Stage 3 provides microphone capture, Silero VAD, Faster-Whisper STT, the
persistent Kokoro worker + manager and the single-owner ``AudioManager``.
Stage 4 adds sentence-level speech streaming and wake word arrives in Stage 5.
All modules here are PySide6-free.
"""
