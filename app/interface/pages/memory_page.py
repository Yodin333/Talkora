"""Memory page: review, add, edit, delete and disable personal memories."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..components.confirm_dialog import ConfirmDialog
from ..components.empty_state import EmptyState
from ..components.input_dialog import TextInputDialog
from ..components.status_pill import StatusPill
from ..components.toggle_switch import ToggleSwitch
from ..icons import apply_button_icon
from ..stores import UIMemory, StoreInterface
from ..themes.manager import ThemeManager


def _format_day(dt) -> str:
    """Format datetime for display: 'Today' / 'Yesterday' / 'Dec 13'."""
    from datetime import datetime, timedelta
    now = datetime.now()
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace('Z', '+00:00'))
    if dt.date() == now.date():
        return "Today"
    if dt.date() == (now - timedelta(days=1)).date():
        return "Yesterday"
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
              "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    return f"{months[dt.month - 1]} {dt.day}"


class MemoryPage(QWidget):
    def __init__(self, theme: ThemeManager, store: StoreInterface, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._store = store
        self._cards: list[QWidget] = []

        self._build_ui()
        store.memories_changed.connect(self.refresh)
        store.memory_enabled_changed.connect(self._on_store_enabled_changed)
        theme.theme_changed.connect(self._refresh_icons)
        self._apply_enabled_state(self._store.memory_enabled)
        self.refresh()

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 18, 28, 16)
        layout.setSpacing(12)

        # Top card with the master toggle
        header = QFrame(self)
        header.setProperty("card", "true")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(18, 14, 16, 14)
        header_layout.setSpacing(16)

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(4)
        title = QLabel("Personal memory", header)
        title.setObjectName("CardTitle")
        texts.addWidget(title)
        description = QLabel(
            "Store useful preferences only when appropriate. Review, edit or delete anything saved here — "
            "conversation history is kept separate.",
            header,
        )
        description.setObjectName("Caption")
        description.setWordWrap(True)
        texts.addWidget(description)
        header_layout.addLayout(texts, 1)

        toggle_box = QVBoxLayout()
        toggle_box.setContentsMargins(0, 0, 0, 0)
        toggle_box.setSpacing(4)
        toggle_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._toggle = ToggleSwitch(self._theme, self._store.memory_enabled, header)
        self._toggle.setAccessibleName("Personal memory enabled")
        self._toggle.toggled.connect(self._on_toggle_clicked)
        self._toggle_label = QLabel("Enabled" if self._store.memory_enabled else "Disabled", header)
        self._toggle_label.setObjectName("CaptionStrong")
        self._toggle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        toggle_box.addWidget(self._toggle, 0, Qt.AlignmentFlag.AlignHCenter)
        toggle_box.addWidget(self._toggle_label)
        header_layout.addLayout(toggle_box)
        layout.addWidget(header)

        # List toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(10)
        self._count = QLabel("", self)
        self._count.setObjectName("Caption")
        toolbar.addWidget(self._count)
        toolbar.addStretch(1)
        self._add_btn = QPushButton("Add memory", self)
        self._add_btn.setProperty("variant", "secondary")
        self._add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_btn.setIconSize(QSize(15, 15))
        apply_button_icon(self._add_btn, "plus", "secondary", self._theme, 15)
        self._add_btn.clicked.connect(self._add_memory)
        toolbar.addWidget(self._add_btn)
        layout.addLayout(toolbar)

        # Off banner
        self._off_banner = QFrame(self)
        self._off_banner.setProperty("card", "flat")
        banner_layout = QHBoxLayout(self._off_banner)
        banner_layout.setContentsMargins(14, 10, 14, 10)
        banner_layout.setSpacing(10)
        banner_layout.addWidget(StatusPill(self._theme, "Memory off", "warning", self._off_banner))
        banner_text = QLabel(
            "New memories won't be saved. Existing memories are kept, but editing is locked until you turn memory back on.",
            self._off_banner,
        )
        banner_text.setObjectName("Caption")
        banner_text.setWordWrap(True)
        banner_layout.addWidget(banner_text, 1)
        layout.addWidget(self._off_banner)

        # Scrollable list
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("ScrollArea")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.viewport().setAutoFillBackground(False)

        content = QWidget(self._scroll)
        content.setObjectName("ScrollContent")
        outer = QHBoxLayout(content)
        outer.setContentsMargins(0, 0, 6, 0)
        outer.setSpacing(0)

        self._column = QWidget(content)
        self._column.setObjectName("ChatColumn")
        self._column.setMaximumWidth(920)
        self._list_layout = QVBoxLayout(self._column)
        self._list_layout.setContentsMargins(0, 2, 0, 12)
        self._list_layout.setSpacing(10)

        self._empty = EmptyState(
            self._theme,
            "bookmark",
            "No memories yet",
            "When you ask the assistant to remember a preference or useful fact, it will appear here for you to review.",
            parent=self._column,
        )
        self._empty.setVisible(False)
        self._list_layout.addWidget(self._empty)
        self._list_layout.addStretch(1)

        outer.addStretch(1)
        outer.addWidget(self._column, 100)
        outer.addStretch(1)
        self._scroll.setWidget(content)
        layout.addWidget(self._scroll, 1)

        self._opacity = QGraphicsOpacityEffect(self._column)
        self._opacity.setOpacity(1.0)
        self._column.setGraphicsEffect(self._opacity)

    # ------------------------------------------------------------ public API
    def refresh(self) -> None:
        for card in self._cards:
            self._list_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self._cards.clear()

        for index, memory in enumerate(self._store.memories):
            card = self._build_card(memory)
            self._list_layout.insertWidget(index, card)
            self._cards.append(card)

        count = len(self._store.memories)
        self._count.setText(f"Saved memories · {count}")
        self._empty.setVisible(count == 0)
        self._refresh_icons()

    def toggle_switch(self) -> ToggleSwitch:
        return self._toggle

    def memory_cards(self) -> list[QWidget]:
        return list(self._cards)

    # -------------------------------------------------------------- internals
    def _build_card(self, memory: UIMemory) -> QFrame:
        card = QFrame(self)
        card.setProperty("card", "true")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 10, 12)
        row.setSpacing(8)

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(5)
        content = QLabel(memory.content, card)
        content.setObjectName("MessageText")
        content.setWordWrap(True)
        content.setTextFormat(Qt.TextFormat.PlainText)
        content.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        texts.addWidget(content)

        updated = QLabel(f"Updated {_format_day(memory.updated_at)}", card)
        updated.setObjectName("Caption")
        texts.addWidget(updated)
        row.addLayout(texts, 1)

        edit_btn = QPushButton(card)
        edit_btn.setProperty("variant", "icon")
        edit_btn.setFixedSize(32, 32)
        edit_btn.setIconSize(QSize(16, 16))
        edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_btn.setToolTip("Edit memory")
        edit_btn.clicked.connect(lambda _checked=False, mid=memory.id: self._edit_memory(mid))
        apply_button_icon(edit_btn, "edit", "secondary", self._theme, 16)
        row.addWidget(edit_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        delete_btn = QPushButton(card)
        delete_btn.setProperty("variant", "icon")
        delete_btn.setFixedSize(32, 32)
        delete_btn.setIconSize(QSize(16, 16))
        delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_btn.setToolTip("Delete memory")
        delete_btn.clicked.connect(lambda _checked=False, mid=memory.id: self._delete_memory(mid))
        apply_button_icon(delete_btn, "trash", "secondary", self._theme, 16)
        row.addWidget(delete_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        return card

    def _apply_enabled_state(self, enabled: bool) -> None:
        self._toggle_label.setText("Enabled" if enabled else "Disabled")
        self._off_banner.setVisible(not enabled)
        self._column.setEnabled(enabled)
        self._opacity.setOpacity(1.0 if enabled else 0.55)
        self._add_btn.setEnabled(enabled)

    def _on_toggle_clicked(self, checked: bool) -> None:
        self._store.set_memory_enabled(checked)

    def _on_store_enabled_changed(self, enabled: bool) -> None:
        if self._toggle.isChecked() != enabled:
            self._toggle.set_checked_silently(enabled)
        self._apply_enabled_state(enabled)

    def _add_memory(self) -> None:
        if not self._store.memory_enabled:
            return
        text = TextInputDialog.get_text(
            self,
            "Add memory",
            "Save a preference or fact the assistant should remember.",
            multiline=True,
            save_text="Save memory",
        )
        if text:
            self._store.add_memory(text)

    def _edit_memory(self, memory_id: str) -> None:
        if not self._store.memory_enabled:
            return
        memory = next((m for m in self._store.memories if m.id == memory_id), None)
        if memory is None:
            return
        text = TextInputDialog.get_text(
            self,
            "Edit memory",
            "Update what the assistant remembers. Only save useful, durable preferences.",
            initial=memory.content,
            multiline=True,
            save_text="Save changes",
        )
        if text:
            self._store.update_memory(memory_id, text)

    def _delete_memory(self, memory_id: str) -> None:
        memory = next((m for m in self._store.memories if m.id == memory_id), None)
        if memory is None:
            return
        confirmed = ConfirmDialog.ask(
            self,
            "Delete memory?",
            "This saved memory will be permanently removed.",
            confirm_text="Delete",
        )
        if confirmed:
            self._store.delete_memory(memory_id)

    def _refresh_icons(self, *_args) -> None:
        apply_button_icon(self._add_btn, "plus", "secondary", self._theme, 15)
        for button in self.findChildren(QPushButton):
            name = button.property("_icon_name")
            if name and button is not self._add_btn:
                role = str(button.property("_icon_role") or "secondary")
                apply_button_icon(button, name, role, self._theme, int(button.property("_icon_px") or 16))