"""Chat history page: search, open, rename and delete conversations."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..components.confirm_dialog import ConfirmDialog
from ..components.empty_state import EmptyState
from ..components.input_dialog import TextInputDialog
from ..icons import apply_button_icon, make_icon
from ..stores import UIConversation, StoreInterface
from ..themes.manager import ThemeManager


def _preview_text(conversation: UIConversation) -> str:
    if not conversation.messages:
        return "No messages yet."
    text = " ".join(conversation.messages[-1].content.split())
    if len(text) > 110:
        text = text[:109].rstrip() + "…"
    return text


def _format_when(dt) -> str:
    """Format datetime for display: 'Today, 14:32' / 'Yesterday, 20:15' / 'Dec 13, 09:40'."""
    from datetime import datetime, timedelta
    now = datetime.now()
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace('Z', '+00:00'))
    if dt.date() == now.date():
        return f"Today, {dt.strftime('%H:%M')}"
    if dt.date() == (now - timedelta(days=1)).date():
        return f"Yesterday, {dt.strftime('%H:%M')}"
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    return f"{months[dt.month - 1]} {dt.day}, {dt.strftime('%H:%M')}"


class HistoryPage(QWidget):
    open_requested = Signal(str)
    new_conversation_requested = Signal()

    def __init__(self, theme: ThemeManager, store: StoreInterface, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._store = store
        self._cards: list[QWidget] = []

        self._build_ui()
        store.conversations_changed.connect(self.refresh)
        theme.theme_changed.connect(self._refresh_icons)
        self.refresh()

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 18, 28, 16)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(12)

        self._search = QLineEdit(self)
        self._search.setPlaceholderText("Search conversations…")
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(420)
        self._search.setMinimumWidth(260)
        self._search.setAccessibleName("Search conversations")
        self._search.addAction(
            make_icon("search", self._theme.palette.text_secondary, 16),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self._search.textChanged.connect(self._on_search_changed)
        toolbar.addWidget(self._search, 1)
        toolbar.addStretch(0)

        self._count = QLabel("", self)
        self._count.setObjectName("Caption")
        toolbar.addWidget(self._count)
        layout.addLayout(toolbar)

        scroll = QScrollArea(self)
        scroll.setObjectName("ScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)

        content = QWidget(scroll)
        content.setObjectName("ScrollContent")
        outer = QHBoxLayout(content)
        outer.setContentsMargins(0, 0, 6, 0)
        outer.setSpacing(0)

        column = QWidget(content)
        column.setObjectName("ChatColumn")
        column.setMaximumWidth(920)
        self._list_layout = QVBoxLayout(column)
        self._list_layout.setContentsMargins(0, 2, 0, 12)
        self._list_layout.setSpacing(10)

        self._empty_no_conversations = EmptyState(
            self._theme,
            "chat",
            "No conversations yet",
            "Start a chat and your conversations will be listed here.",
            action_text="New conversation",
            parent=column,
        )
        self._empty_no_conversations.action_clicked.connect(self.new_conversation_requested)
        self._empty_no_conversations.setVisible(False)
        self._list_layout.addWidget(self._empty_no_conversations)

        self._empty_no_results = EmptyState(
            self._theme,
            "search",
            "No conversations found",
            "Try a different search term, or clear the search box to see every conversation.",
            parent=column,
        )
        self._empty_no_results.setVisible(False)
        self._list_layout.addWidget(self._empty_no_results)
        self._list_layout.addStretch(1)

        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

    # ------------------------------------------------------------ public API
    def refresh(self) -> None:
        for card in self._cards:
            self._list_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self._cards.clear()

        query = self._search.text().strip().lower()
        filtered: list[UIConversation] = []
        for conversation in self._store.conversations:
            if not query:
                filtered.append(conversation)
                continue
            haystack = " ".join(
                [conversation.title] + [message.content for message in conversation.messages]
            ).lower()
            if query in haystack:
                filtered.append(conversation)

        for index, conversation in enumerate(filtered):
            card = self._build_card(conversation)
            self._list_layout.insertWidget(index, card)
            self._cards.append(card)

        total = len(self._store.conversations)
        if total == 0:
            self._count.setText("No conversations")
        elif query:
            self._count.setText(f"{len(filtered)} of {total} conversations")
        else:
            self._count.setText(f"{total} conversation" + ("" if total == 1 else "s"))

        self._empty_no_conversations.setVisible(total == 0)
        self._empty_no_results.setVisible(total > 0 and not filtered)
        self._refresh_icons()

    def search_box(self) -> QLineEdit:
        return self._search

    def cards(self) -> list[QWidget]:
        return list(self._cards)

    # -------------------------------------------------------------- internals
    def _build_card(self, conversation: UIConversation) -> QFrame:
        card = QFrame(self)
        card.setProperty("card", "true")

        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 12, 12)
        row.setSpacing(10)

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(4)

        title = QLabel(conversation.title, card)
        title.setObjectName("CardTitle")
        title.setWordWrap(True)
        texts.addWidget(title)

        preview = QLabel(_preview_text(conversation), card)
        preview.setObjectName("Caption")
        preview.setWordWrap(True)
        texts.addWidget(preview)

        message_count = len(conversation.messages)
        meta = QLabel(
            f"{_format_when(conversation.updated_at)}  ·  {message_count} message"
            + ("" if message_count == 1 else "s"),
            card,
        )
        meta.setObjectName("Caption")
        texts.addWidget(meta)
        row.addLayout(texts, 1)

        open_btn = QPushButton("Open", card)
        open_btn.setProperty("variant", "secondary")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setToolTip("Open this conversation in Chat")
        open_btn.clicked.connect(lambda _checked=False, cid=conversation.id: self.open_requested.emit(cid))
        row.addWidget(open_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        rename_btn = QPushButton(card)
        rename_btn.setProperty("variant", "icon")
        rename_btn.setFixedSize(32, 32)
        rename_btn.setIconSize(QSize(16, 16))
        rename_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        rename_btn.setToolTip("Rename conversation")
        rename_btn.clicked.connect(lambda _checked=False, cid=conversation.id: self._rename(cid))
        apply_button_icon(rename_btn, "edit", "secondary", self._theme, 16)
        row.addWidget(rename_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        delete_btn = QPushButton(card)
        delete_btn.setProperty("variant", "icon")
        delete_btn.setFixedSize(32, 32)
        delete_btn.setIconSize(QSize(16, 16))
        delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_btn.setToolTip("Delete conversation")
        delete_btn.clicked.connect(lambda _checked=False, cid=conversation.id: self._delete(cid))
        apply_button_icon(delete_btn, "trash", "secondary", self._theme, 16)
        row.addWidget(delete_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        return card

    def _on_search_changed(self, _text: str) -> None:
        self.refresh()

    def _rename(self, conversation_id: str) -> None:
        conversation = self._store.get_conversation(conversation_id)
        if conversation is None:
            return
        new_title = TextInputDialog.get_text(
            self,
            "Rename conversation",
            "Enter a new title for this conversation.",
            initial=conversation.title,
            save_text="Rename",
        )
        if new_title and new_title != conversation.title:
            self._store.rename_conversation(conversation_id, new_title)

    def _delete(self, conversation_id: str) -> None:
        conversation = self._store.get_conversation(conversation_id)
        if conversation is None:
            return
        confirmed = ConfirmDialog.ask(
            self,
            "Delete conversation?",
            f"“{conversation.title}” will be removed. This cannot be undone.",
            confirm_text="Delete",
        )
        if confirmed:
            self._store.delete_conversation(conversation_id)

    def _refresh_icons(self, *_args) -> None:
        self._search.actions()[0].setIcon(make_icon("search", self._theme.palette.text_secondary, 16))
        for button in self.findChildren(QPushButton):
            name = button.property("_icon_name")
            if name:
                role = str(button.property("_icon_role") or "secondary")
                apply_button_icon(button, name, role, self._theme, int(button.property("_icon_px") or 16))