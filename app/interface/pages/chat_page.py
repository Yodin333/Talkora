"""Chat page: message timeline + composer wired to the live engine.

Text messages go through ``EngineBridge.send_text``; voice utterances and
replies arrive as bridge events, so text and voice conversations share one
timeline. The page never calls AI, audio or storage services directly.
Stage 6: Uses SQLite-backed stores via unified StoreInterface.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..bridge import EngineBridge
from ..components.chat_composer import ChatComposer
from ..components.empty_state import EmptyState
from ..components.message_bubble import MessageBubble
from ..stores import UIConversation, UIMessage, StoreInterface
from ..themes.manager import ThemeManager


def _format_clock(dt) -> str:
    """Format datetime as HH:MM."""
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace('Z', '+00:00'))
    if dt is None:
        return ""
    return dt.strftime("%H:%M")

_TITLE_LIMIT = 34


def _short_title(text: str) -> str:
    single_line = " ".join(text.split())
    if len(single_line) <= _TITLE_LIMIT:
        return single_line
    return single_line[: _TITLE_LIMIT - 1].rstrip() + "…"


def _format_clock(dt) -> str:
    """Format datetime as HH:MM."""
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace('Z', '+00:00'))
    return dt.strftime("%H:%M")


class ChatPage(QWidget):
    voice_mode_requested = Signal()
    history_changed = Signal(list)
    speak_replies_changed = Signal(bool)

    # Engine states that mean a spoken typed reply is no longer in progress.
    _SPEECH_END_STATES = ("idle", "interrupted", "error", "listening")

    def __init__(
        self,
        theme: ThemeManager,
        store: StoreInterface,
        bridge: EngineBridge,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._store = store
        self._bridge = bridge

        self._entries: list[tuple[UIMessage, MessageBubble]] = []
        self._conversation_id: str | None = None
        self._busy = False
        self._save_conversations = True

        # In-flight assistant reply (placeholder created on ReplyStarted).
        self._stream_bubble: MessageBubble | None = None
        self._stream_message: UIMessage | None = None
        self._stream_error_text = ""
        # True while a text+voice turn waits for the engine to finish speaking.
        self._speech_after_reply = False

        self._build_ui()
        self._store.conversations_changed.connect(self._on_store_changed)
        self._load_settings()
        self.new_conversation()

    def _load_settings(self) -> None:
        """Load settings that affect chat behavior."""
        store = self._bridge.settings_store()
        if store:
            self._save_conversations = store.get("privacy.save_conversations")
            # Re-read on settings change
            self._bridge.settings_changed.connect(self._on_settings_changed)

    def _on_settings_changed(self) -> None:
        store = self._bridge.settings_store()
        if store:
            self._save_conversations = store.get("privacy.save_conversations")

    def restore_last_conversation(self) -> None:
        """Restore the most recent conversation on startup if save_conversations is enabled."""
        if not self._save_conversations:
            self.new_conversation()
            return
        conversations = self._store.conversations
        if conversations:
            # Load the most recent conversation (first in list = most recent)
            self.load_conversation(conversations[0].id)
        else:
            self.new_conversation()

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("ScrollArea")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.viewport().setAutoFillBackground(False)

        content = QWidget(self._scroll)
        content.setObjectName("ScrollContent")
        outer = QHBoxLayout(content)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        column = QWidget(content)
        column.setObjectName("ChatColumn")
        column.setMaximumWidth(860)
        column.setSizePolicy(
            column.sizePolicy().horizontalPolicy().Expanding,
            column.sizePolicy().verticalPolicy().Preferred
        )
        self._messages_layout = QVBoxLayout(column)
        self._messages_layout.setContentsMargins(12, 22, 12, 16)
        self._messages_layout.setSpacing(14)

        self._empty = EmptyState(
            self._theme,
            "sparkles",
            "How can I help you today?",
            "Ask anything in Japanese, English or Nepali. Type a message below, "
            "or open Voice mode to talk hands-free.",
            parent=column,
        )
        self._empty_wrap = QWidget(column)
        empty_layout = QVBoxLayout(self._empty_wrap)
        empty_layout.setContentsMargins(0, 64, 0, 24)
        empty_layout.addWidget(self._empty, 0, Qt.AlignmentFlag.AlignHCenter)
        self._messages_layout.addWidget(self._empty_wrap)
        self._messages_layout.addStretch(1)

        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        self._scroll.setWidget(content)
        layout.addWidget(self._scroll, 1)

        composer_row = QHBoxLayout()
        composer_row.setContentsMargins(12, 6, 12, 16)
        composer_row.setSpacing(0)
        self._composer = ChatComposer(self._theme, self)
        self._composer.setMaximumWidth(860)
        self._composer.send_requested.connect(self._on_send_requested)
        self._composer.stop_requested.connect(self.stop_generation)
        self._composer.voice_mode_requested.connect(self.voice_mode_requested)
        self._composer.speak_replies_changed.connect(self.speak_replies_changed)
        composer_row.addStretch(1)
        composer_row.addWidget(self._composer, 100)
        composer_row.addStretch(1)
        layout.addLayout(composer_row, 0)

    # ------------------------------------------------------------ public API
    def composer(self) -> ChatComposer:
        return self._composer

    def history(self) -> list[dict[str, str]]:
        """Conversation history in provider format (visible, non-empty turns only)."""
        result: list[dict[str, str]] = []
        for message, _bubble in self._entries:
            if message.role not in ("user", "assistant"):
                continue
            if not message.content.strip():
                continue
            result.append({"role": message.role, "content": message.content})
        return result

    def new_conversation(self) -> None:
        """Start a fresh, unsaved conversation (empty state)."""
        self._cancel_generation_silently()
        self._clear_bubbles()
        self._conversation_id = None
        self._empty_wrap.setVisible(True)
        self._composer.clear()
        self._composer.focus_input()
        self._emit_history()
        QTimer.singleShot(0, self._scroll_to_top)

    def load_conversation(self, conversation_id: str) -> None:
        conversation = self._store.get_conversation(conversation_id)
        if conversation is None:
            self.new_conversation()
            return

        self._cancel_generation_silently()
        self._clear_bubbles()
        self._conversation_id = conversation.id

        last_assistant_index = -1
        if conversation.messages and conversation.messages[-1].role == "assistant":
            last_assistant_index = len(conversation.messages) - 1

        for index, message in enumerate(conversation.messages):
            self._insert_bubble(message, show_retry=(index == last_assistant_index))

        self._empty_wrap.setVisible(not conversation.messages)
        self._composer.clear()
        self._emit_history()
        QTimer.singleShot(0, self._scroll_to_bottom)

    def stop_generation(self) -> None:
        """Ask the engine to cancel the in-flight reply; ReplyFinished clears the busy state."""
        if not self._busy:
            return
        self._bridge.stop_response()

    # ---------------------------------------------------- engine -> UI events
    def on_user_utterance(self, text: str, language: str = "", source: str = "voice") -> None:  # noqa: ARG002
        cleaned = (text or "").strip()
        if not cleaned:
            return
        conversation = self._current_conversation()
        if conversation is None:
            conversation = self._store.create_conversation(_short_title(cleaned))
            self._conversation_id = conversation.id
        for _message, bubble in self._entries:
            bubble.set_retry_visible(False)
        user_message = UIMessage(role="user", content=cleaned, timestamp=datetime.now())
        # Add to store
        stored_message = self._store.add_message(conversation.id, user_message)
        if stored_message and stored_message.id:
            user_message.id = stored_message.id
        self._insert_bubble(user_message)
        self._emit_history()
        self._scroll_to_bottom()

    def on_reply_started(self) -> None:
        if self._stream_message is not None:
            return
        conversation = self._current_conversation()
        if conversation is None:
            conversation = self._store.create_conversation("New conversation")
            self._conversation_id = conversation.id
        for _message, bubble in self._entries:
            bubble.set_retry_visible(False)
        message = UIMessage(role="assistant", content="", timestamp=datetime.now())
        # Add placeholder to store
        stored_message = self._store.add_message(conversation.id, message)
        if stored_message and stored_message.id:
            message.id = stored_message.id
        bubble = self._insert_bubble(message, show_retry=False)
        bubble.setVisible(False)
        self._stream_message = message
        self._stream_bubble = bubble
        self._stream_error_text = ""
        self._set_busy(True)
        self._scroll_to_bottom()

    def on_reply_delta(self, text: str) -> None:
        if self._stream_message is None or self._stream_bubble is None:
            return
        self._stream_message.content = (self._stream_message.content or "") + text
        self._stream_bubble.set_content(self._stream_message.content)
        self._stream_bubble.setVisible(True)
        self._scroll_to_bottom()

    def on_reply_finished(self, text: str, cancelled: bool = False) -> None:
        bubble = self._stream_bubble
        message = self._stream_message
        error_text = self._stream_error_text
        self._stream_bubble = None
        self._stream_message = None
        self._stream_error_text = ""
        if bubble is None or message is None:
            self._speech_after_reply = False
            self._set_busy(False)
            return

        final_text = (text or "").strip()
        conversation = self._current_conversation()
        if final_text:
            message.content = final_text
            bubble.set_content(final_text)
            bubble.setVisible(True)
            bubble.set_retry_visible(True)
            if conversation is not None:
                # Update message in store
                self._store.update_message(conversation.id, message)
            self._emit_history()
            if self._speech_after_reply and not cancelled:
                # The text reply is final; the engine now speaks it (GENERATING_SPEECH
                # -> SPEAKING). Keep the composer busy with Stop until it returns to a
                # resting state (see on_engine_state), so a new message can't race it.
                self._scroll_to_bottom()
                return
            self._speech_after_reply = False
        elif error_text:
            # Keep the error message visible, but never send it back as assistant history.
            # Remove the placeholder from store if it was added
            if conversation is not None and message.id:
                self._store.delete_message(conversation.id, message.id)
            message.content = ""
            bubble.set_content(error_text)
            bubble.setVisible(True)
            bubble.set_retry_visible(True)
            self._speech_after_reply = False
        else:
            self._remove_entry(bubble)
            if conversation is not None and message.id:
                self._store.delete_message(conversation.id, message.id)
            self._speech_after_reply = False
        self._set_busy(False)
        self._scroll_to_bottom()

    def on_engine_state(self, state: str, detail: str = "") -> None:  # noqa: ARG002
        """Release the composer once a text+voice reply finished speaking."""
        if self._speech_after_reply and state in self._SPEECH_END_STATES:
            self._speech_after_reply = False
            self._set_busy(False)

    def on_error_occurred(self, message: str) -> None:
        if self._stream_message is None or self._stream_bubble is None:
            # No pending reply bubble (e.g. voice session error shown on the Voice page).
            return
        self._stream_error_text = (message or "").strip() or "Something went wrong."
        self._stream_message.content = ""
        self._stream_bubble.set_content(self._stream_error_text)
        self._stream_bubble.setVisible(True)
        self._scroll_to_bottom()

    # -------------------------------------------------------------- internals
    def _current_conversation(self) -> UIConversation | None:
        if self._conversation_id is None:
            return None
        return self._store.get_conversation(self._conversation_id)

    def _emit_history(self) -> None:
        self.history_changed.emit(self.history())

    def _insert_bubble(self, message: UIMessage, show_retry: bool = False) -> MessageBubble:
        bubble = MessageBubble(
            self._theme,
            message.role,
            message.content,
            _format_clock(message.timestamp),
            show_retry=show_retry,
            parent=self,
        )
        bubble.retry_requested.connect(lambda b=bubble: self._on_retry(b))
        self._messages_layout.insertWidget(self._messages_layout.count() - 1, bubble)
        self._entries.append((message, bubble))
        self._empty_wrap.setVisible(False)
        return bubble

    def _remove_entry(self, bubble: MessageBubble) -> None:
        for index, (message, widget) in enumerate(self._entries):
            if widget is bubble:
                self._entries.pop(index)
                break
        self._messages_layout.removeWidget(bubble)
        bubble.setParent(None)
        bubble.deleteLater()

    def _clear_bubbles(self) -> None:
        for _message, bubble in self._entries:
            self._messages_layout.removeWidget(bubble)
            bubble.setParent(None)
            bubble.deleteLater()
        self._entries.clear()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._composer.set_busy(busy)

    def _cancel_generation_silently(self) -> None:
        if self._busy:
            self._bridge.stop_response()
        self._stream_bubble = None
        self._stream_message = None
        self._stream_error_text = ""
        self._speech_after_reply = False
        self._set_busy(False)

    def _on_send_requested(self, text: str) -> None:
        if self._busy:
            return
        history_before = self.history()
        conversation = self._current_conversation()
        if conversation is None:
            conversation = self._store.create_conversation(_short_title(text))
            self._conversation_id = conversation.id

        user_message = UIMessage(role="user", content=text, timestamp=datetime.now())
        stored_message = self._store.add_message(conversation.id, user_message)
        if stored_message and stored_message.id:
            user_message.id = stored_message.id
        self._insert_bubble(user_message)
        self._composer.clear()
        self._emit_history()
        self._scroll_to_bottom()
        speak = self._composer.speak_replies()
        self._speech_after_reply = speak
        self._set_busy(True)
        self._bridge.send_text(text, history_before, speak=speak)

    def _on_retry(self, bubble: MessageBubble) -> None:
        if self._busy:
            return
        if not self._entries or self._entries[-1][1] is not bubble:
            return
        message, widget = self._entries[-1]
        if message.role != "assistant":
            return
        conversation = self._current_conversation()
        if conversation is None:
            return
        # Remove from store
        if message.id:
            self._store.delete_message(conversation.id, message.id)
        self._remove_entry(widget)
        self._emit_history()
        history_before = self.history()
        speak = self._composer.speak_replies()
        self._speech_after_reply = speak
        self._set_busy(True)
        self._bridge.regenerate(history_before, speak=speak)

    def _on_store_changed(self) -> None:
        if self._conversation_id is not None and self._store.get_conversation(self._conversation_id) is None:
            self.new_conversation()

    def _scroll_to_bottom(self) -> None:
        def _do() -> None:
            bar = self._scroll.verticalScrollBar()
            bar.setValue(bar.maximum())

        QTimer.singleShot(0, _do)

    def _scroll_to_top(self) -> None:
        self._scroll.verticalScrollBar().setValue(0)