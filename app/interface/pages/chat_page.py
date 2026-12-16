"""Chat page: message timeline + composer with an interactive demo reply.

UI preview (Stage 2): messages use in-memory mock data, and sending a message
produces a simulated (typed-out) demo reply so Stop / Copy / Retry can be
exercised. Real Groq streaming and Kokoro speech arrive in Stages 3–4.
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

from ..components.chat_composer import ChatComposer
from ..components.empty_state import EmptyState
from ..components.message_bubble import MessageBubble
from ..mock_data import MockConversation, MockMessage, MockStore, format_clock
from ..themes.manager import ThemeManager

_DEMO_REPLIES: tuple[str, ...] = (
    "これはUIプレビュー用のデモ応答です。実際のAI応答はステージ3でGroqに接続され、文ごとにKokoroで音声生成されます。コピーや停止、再試行のボタンも試してみてください。",
    "This is a demo response from the interface preview. Once connected in Stage 3, replies stream from Groq and are spoken sentence by sentence with Kokoro. Try Stop, Copy or Retry on this message.",
    "いい質問ですね！今はまだモックデータですが、会話の見た目と操作感を確認できます。チャット履歴、メモリー、設定ページもぜひ見てみてください。",
    "नमस्ते! यो UI पूर्वावलोकनको डेमो प्रतिक्रिया हो। स्टेज ३ मा वास्तविक एआई जडान हुनेछ र प्रतिक्रिया नेपालीमा पनि सुन्न सकिनेछ।",
)

_TITLE_LIMIT = 34


def _short_title(text: str) -> str:
    single_line = " ".join(text.split())
    if len(single_line) <= _TITLE_LIMIT:
        return single_line
    return single_line[: _TITLE_LIMIT - 1].rstrip() + "…"


class ChatPage(QWidget):
    voice_mode_requested = Signal()

    def __init__(self, theme: ThemeManager, store: MockStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._store = store

        self._entries: list[tuple[MockMessage, MessageBubble]] = []
        self._conversation_id: str | None = None
        self._busy = False
        self._turn = 0
        self._reply_index = 0

        self._stream_bubble: MessageBubble | None = None
        self._stream_message: MockMessage | None = None
        self._stream_text = ""
        self._stream_position = 0
        self._delay_turn = 0

        self._typing_timer = QTimer(self)
        self._typing_timer.setInterval(22)
        self._typing_timer.timeout.connect(self._typing_tick)

        self._delay_timer = QTimer(self)
        self._delay_timer.setSingleShot(True)
        self._delay_timer.setInterval(420)
        self._delay_timer.timeout.connect(self._begin_stream)

        self._build_ui()

        self._store.conversations_changed.connect(self._on_store_changed)

        if self._store.conversations:
            self.load_conversation(self._store.conversations[0].id)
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
        column.setSizePolicy(column.sizePolicy().horizontalPolicy().Expanding, column.sizePolicy().verticalPolicy().Preferred)
        self._messages_layout = QVBoxLayout(column)
        self._messages_layout.setContentsMargins(12, 22, 12, 16)
        self._messages_layout.setSpacing(14)

        self._empty = EmptyState(
            self._theme,
            "sparkles",
            "How can I help you today?",
            "Ask anything in Japanese, English or Nepali. Live voice and AI arrive in Stage 3 — "
            "for now this is an interactive UI preview with demo replies.",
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
        composer_row.addStretch(1)
        composer_row.addWidget(self._composer, 100)
        composer_row.addStretch(1)
        layout.addLayout(composer_row, 0)

    # ------------------------------------------------------------ public API
    def composer(self) -> ChatComposer:
        return self._composer

    def new_conversation(self) -> None:
        """Start a fresh, unsaved conversation (empty state)."""
        self._cancel_generation_silently()
        self._clear_bubbles()
        self._conversation_id = None
        self._empty_wrap.setVisible(True)
        self._composer.clear()
        self._composer.focus_input()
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
        QTimer.singleShot(0, self._scroll_to_bottom)

    def stop_generation(self) -> None:
        """Stop the simulated streaming reply and keep the partial text."""
        if not self._busy:
            return
        self._turn += 1
        self._typing_timer.stop()
        self._delay_timer.stop()

        bubble = self._stream_bubble
        message = self._stream_message
        if bubble is not None and message is not None:
            partial = bubble.content()
            if partial.strip():
                bubble.set_retry_visible(True)
                conversation = self._current_conversation()
                if conversation is not None:
                    conversation.updated_at = datetime.now()
                    self._store.notify_conversations_changed()
            else:
                self._remove_entry(bubble)
                conversation = self._current_conversation()
                if conversation is not None and conversation.messages and conversation.messages[-1] is message:
                    conversation.messages.pop()

        self._stream_bubble = None
        self._stream_message = None
        self._set_busy(False)

    # -------------------------------------------------------------- internals
    def _current_conversation(self) -> MockConversation | None:
        if self._conversation_id is None:
            return None
        return self._store.get_conversation(self._conversation_id)

    def _insert_bubble(self, message: MockMessage, show_retry: bool = False) -> MessageBubble:
        bubble = MessageBubble(
            self._theme,
            message.role,
            message.content,
            format_clock(message.timestamp),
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
        self._turn += 1
        self._typing_timer.stop()
        self._delay_timer.stop()
        self._stream_bubble = None
        self._stream_message = None
        self._stream_text = ""
        self._stream_position = 0
        self._set_busy(False)

    def _on_send_requested(self, text: str) -> None:
        if self._busy:
            return
        conversation = self._current_conversation()
        if conversation is None:
            conversation = self._store.create_conversation(_short_title(text))
            self._conversation_id = conversation.id

        user_message = MockMessage("user", text, datetime.now())
        conversation.messages.append(user_message)
        conversation.updated_at = user_message.timestamp
        self._insert_bubble(user_message)
        self._composer.clear()
        self._store.notify_conversations_changed()
        self._scroll_to_bottom()
        self._start_demo_reply()

    def _start_demo_reply(self) -> None:
        self._turn += 1
        self._delay_turn = self._turn
        self._set_busy(True)
        self._delay_timer.start()

    def _begin_stream(self) -> None:
        if not self._busy or self._delay_turn != self._turn:
            return
        conversation = self._current_conversation()
        if conversation is None:
            self._set_busy(False)
            return

        text = _DEMO_REPLIES[self._reply_index % len(_DEMO_REPLIES)]
        self._reply_index += 1

        for _message, bubble in self._entries:
            bubble.set_retry_visible(False)

        assistant_message = MockMessage("assistant", "", datetime.now())
        conversation.messages.append(assistant_message)
        bubble = self._insert_bubble(assistant_message, show_retry=False)

        self._stream_bubble = bubble
        self._stream_message = assistant_message
        self._stream_text = text
        self._stream_position = 0
        self._typing_timer.start()
        self._scroll_to_bottom()

    def _typing_tick(self) -> None:
        if not self._busy or self._stream_bubble is None or self._stream_message is None:
            self._typing_timer.stop()
            return
        step = 2 + (self._stream_position % 3)
        end = min(len(self._stream_text), self._stream_position + step)
        self._stream_position = end
        partial = self._stream_text[:end]
        self._stream_bubble.set_content(partial)
        self._stream_message.content = partial
        self._scroll_to_bottom()
        if end >= len(self._stream_text):
            self._finish_generation()

    def _finish_generation(self) -> None:
        self._typing_timer.stop()
        bubble = self._stream_bubble
        message = self._stream_message
        if bubble is not None and message is not None:
            message.content = self._stream_text
            bubble.set_content(self._stream_text)
            bubble.set_retry_visible(True)
            conversation = self._current_conversation()
            if conversation is not None:
                conversation.updated_at = datetime.now()
                self._store.notify_conversations_changed()
        self._stream_bubble = None
        self._stream_message = None
        self._set_busy(False)
        self._scroll_to_bottom()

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
        if conversation.messages and conversation.messages[-1] is message:
            conversation.messages.pop()
        self._remove_entry(widget)
        self._start_demo_reply()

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
