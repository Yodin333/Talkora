"""Voice waveform widget and the shared voice-state descriptions.

Lightweight: the animation timer runs at ~30 fps only while the widget is
visible AND the current state is animated. Idle/static states cost nothing.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from ..themes.manager import ThemeManager

# Shared state metadata for the voice page (keys are snake_case state ids).
VOICE_STATES: dict[str, dict] = {
    "idle": {
        "label": "Idle",
        "title": "Ready when you are",
        "description": "Voice mode is not listening right now. Open the Voice mode page to start a hands-free conversation.",
        "tone": "neutral",
        "color": "text_muted",
        "animated": False,
        "intensity": 0.20,
        "speed": 1.0,
    },
    "awaiting_wake": {
        "label": "Awaiting wake word",
        "title": "Say the wake phrase",
        "description": "Listening only for the wake word. Speech stays on this device and is not transcribed until the phrase is detected.",
        "tone": "info",
        "color": "accent_blue",
        "animated": True,
        "intensity": 0.30,
        "speed": 0.65,
    },
    "listening": {
        "label": "Listening",
        "title": "Listening…",
        "description": "Speak naturally — silence detection decides when you're done. Your voice stays on this device.",
        "tone": "info",
        "color": "accent_blue",
        "animated": True,
        "intensity": 0.58,
        "speed": 1.0,
    },
    "speech_detected": {
        "label": "Speech detected",
        "title": "Hearing you…",
        "description": "Speech is being captured. Keep talking — I'll wait for a short pause before transcribing.",
        "tone": "info",
        "color": "info",
        "animated": True,
        "intensity": 0.90,
        "speed": 1.5,
    },
    "transcribing": {
        "label": "Transcribing",
        "title": "Transcribing…",
        "description": "Faster-Whisper is turning your speech into text and detecting the language.",
        "tone": "info",
        "color": "info",
        "animated": True,
        "intensity": 0.36,
        "speed": 1.25,
    },
    "thinking": {
        "label": "Thinking",
        "title": "Thinking…",
        "description": "The AI is generating a reply. When it's ready, the TTS engine turns it into speech.",
        "tone": "accent",
        "color": "accent",
        "animated": True,
        "intensity": 0.44,
        "speed": 1.4,
    },
    "generating_speech": {
        "label": "Generating speech",
        "title": "Preparing voice…",
        "description": "The TTS engine is converting the reply into speech before playback starts.",
        "tone": "accent",
        "color": "generating",
        "animated": True,
        "intensity": 0.52,
        "speed": 1.1,
    },
    "speaking": {
        "label": "Speaking",
        "title": "Speaking",
        "description": "Playback is running. Talk at any time to interrupt — I'll stop and listen to your new request.",
        "tone": "success",
        "color": "success",
        "animated": True,
        "intensity": 1.0,
        "speed": 1.3,
    },
    "interrupted": {
        "label": "Interrupted",
        "title": "Interrupted",
        "description": "Playback stopped as soon as your speech was detected. The new utterance is captured from its start.",
        "tone": "warning",
        "color": "warning",
        "animated": False,
        "intensity": 0.32,
        "speed": 1.0,
    },
    "error": {
        "label": "Error",
        "title": "Something went wrong",
        "description": "A microphone, network or speech error occurred. Read the message above, then try again.",
        "tone": "error",
        "color": "error",
        "animated": False,
        "intensity": 0.14,
        "speed": 1.0,
    },
    "offline": {
        "label": "Offline",
        "title": "You're offline",
        "description": "AI responses need an internet connection. Speech recognition and voice activity detection keep working locally.",
        "tone": "neutral",
        "color": "text_muted",
        "animated": False,
        "intensity": 0.10,
        "speed": 1.0,
    },
}

STATE_ORDER: tuple[str, ...] = tuple(VOICE_STATES.keys())


class Waveform(QWidget):
    """Symmetric rounded-bar waveform driven by synthetic oscillation."""

    def __init__(self, theme: ThemeManager, state: str = "idle", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._state = state if state in VOICE_STATES else "idle"
        self._phase = 0.6
        self._active = False

        self.setMinimumHeight(150)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 fps, only while animated + visible
        self._timer.timeout.connect(self._tick)

        # Bound method (not a lambda) so Qt auto-disconnects if this widget is deleted.
        theme.theme_changed.connect(self._on_theme_changed)
        self._sync_timer()

    def _on_theme_changed(self, _mode: str) -> None:
        self.update()

    @property
    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        if state not in VOICE_STATES:
            raise ValueError(f"Unknown voice state: {state!r}")
        self._state = state
        self._sync_timer()
        self.update()

    def is_animating(self) -> bool:
        return self._timer.isActive()

    def _sync_timer(self) -> None:
        info = VOICE_STATES[self._state]
        should_run = bool(info["animated"]) and self.isVisible()
        if should_run and not self._timer.isActive():
            self._timer.start()
        elif not should_run and self._timer.isActive():
            self._timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()

    def _tick(self) -> None:
        info = VOICE_STATES[self._state]
        self._phase += 0.085 * float(info.get("speed", 1.0))
        self.update()

    def _color(self) -> QColor:
        attr = VOICE_STATES[self._state]["color"]
        return QColor(getattr(self._theme.palette, attr))

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        width = float(self.width())
        height = float(self.height())
        if width < 20 or height < 20:
            painter.end()
            return

        info = VOICE_STATES[self._state]
        intensity = float(info["intensity"])
        speed = float(info.get("speed", 1.0))

        bar_count = max(28, min(52, int(width / 13)))
        side_padding = 28.0
        usable = width - side_padding * 2.0
        slot = usable / bar_count
        bar_width = max(2.6, min(4.6, slot * 0.42))
        max_height = height - 32.0
        center_y = height / 2.0

        color = self._color()
        if not self.isEnabled():
            color.setAlpha(110)

        phase = self._phase
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(bar_count):
            # Envelope: short at the edges, tall in the middle.
            x_norm = (i + 0.5) / bar_count
            envelope = math.sin(math.pi * x_norm) ** 0.65

            # Organic deterministic oscillation (no RNG needed).
            a = math.sin(phase * speed + i * 0.55)
            b = math.sin(phase * 0.63 * speed + i * 0.21 + 1.3)
            c = math.cos(phase * 0.37 * speed + i * 0.11 + 0.4)
            wave = abs(a * b) * 0.65 + abs(c) * 0.35

            level = intensity * envelope * (0.28 + 0.72 * wave)
            bar_height = max(5.0, level * max_height)

            x = side_padding + i * slot + (slot - bar_width) / 2.0
            rect = QRectF(x, center_y - bar_height / 2.0, bar_width, bar_height)

            alpha = 0.55 + 0.45 * envelope
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), int(255 * alpha)))
            painter.drawRoundedRect(rect, bar_width / 2.0, bar_width / 2.0)
        painter.end()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(560, 180)
