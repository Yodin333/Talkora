"""Qt adapter between the PySide6-free :class:`Assistant` and the widgets.

The bridge is a ``QObject`` living in the GUI thread. It converts Assistant
events (emitted on the worker thread) into Qt signals — Qt queues them to the
GUI thread automatically — and forwards UI commands to the Assistant. It also
owns the conversation history snapshot the engine reads for voice turns
(thread-safe, so the worker can take a snapshot at any time).
"""

from __future__ import annotations

import threading
from typing import Sequence

from PySide6.QtCore import QObject, Signal

from app.core.events import (
    AssistantEvent,
    ErrorOccurred,
    ReplyDelta,
    ReplyFinished,
    ReplyStarted,
    StateChanged,
    UserUtterance,
)


class EngineBridge(QObject):
    state_changed = Signal(str, str)  # state key, detail
    user_utterance = Signal(str, str, str)  # text, language, source
    reply_started = Signal()
    reply_delta = Signal(str)
    reply_finished = Signal(str, bool)  # text, cancelled
    error_occurred = Signal(str)

    def __init__(self, assistant, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._assistant = assistant
        self._history_lock = threading.Lock()
        self._history: list[dict[str, str]] = []

        assistant.add_listener(self._on_event)
        setter = getattr(assistant, "set_history_provider", None)
        if callable(setter):
            setter(self.snapshot_history)

    # ---------------------------------------------------- engine -> Qt signals
    def _on_event(self, event: AssistantEvent) -> None:
        if isinstance(event, StateChanged):
            state = event.state.value if hasattr(event.state, "value") else str(event.state)
            self.state_changed.emit(state, event.detail)
        elif isinstance(event, UserUtterance):
            self.user_utterance.emit(event.text, event.language, event.source)
        elif isinstance(event, ReplyStarted):
            self.reply_started.emit()
        elif isinstance(event, ReplyDelta):
            self.reply_delta.emit(event.text)
        elif isinstance(event, ReplyFinished):
            self.reply_finished.emit(event.text, bool(event.cancelled))
        elif isinstance(event, ErrorOccurred):
            self.error_occurred.emit(event.message)

    # ------------------------------------------------------------- history
    def set_history(self, history: Sequence[dict]) -> None:
        cleaned = [
            {"role": str(item.get("role", "")), "content": str(item.get("content", ""))}
            for item in history
            if isinstance(item, dict)
        ]
        with self._history_lock:
            self._history = cleaned

    def snapshot_history(self) -> list[dict[str, str]]:
        with self._history_lock:
            return [dict(item) for item in self._history]

    # -------------------------------------------------------------- commands
    def start_session(self) -> None:
        self._assistant.start_session()

    def stop_session(self) -> None:
        self._assistant.stop_session()

    def restart_session(self) -> None:
        self._assistant.restart_session()

    def send_text(self, text: str, history: Sequence[dict] | None = None, *, speak: bool = False) -> None:
        data = self.snapshot_history() if history is None else list(history)
        self._assistant.send_text(text, data, speak=bool(speak))

    def regenerate(self, history: Sequence[dict] | None = None, *, speak: bool = False) -> None:
        data = self.snapshot_history() if history is None else list(history)
        self._assistant.regenerate(data, speak=bool(speak))

    def warmup_tts(self) -> None:
        self._assistant.warmup_tts()

    def stop_response(self) -> None:
        self._assistant.stop_response()

    def set_muted(self, muted: bool) -> None:
        self._assistant.set_muted(bool(muted))

    def shutdown(self) -> None:
        remover = getattr(self._assistant, "remove_listener", None)
        if callable(remover):
            try:
                remover(self._on_event)
            except Exception:
                pass
        self._assistant.shutdown()
