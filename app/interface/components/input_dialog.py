"""Small styled text-input dialog (rename conversation, edit/add memory)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


class TextInputDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        prompt: str,
        initial: str = "",
        multiline: bool = False,
        save_text: str = "Save",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        heading = QLabel(title, self)
        heading.setObjectName("SectionTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)

        if prompt:
            hint = QLabel(prompt, self)
            hint.setObjectName("Muted")
            hint.setWordWrap(True)
            layout.addWidget(hint)

        self._multiline = multiline
        if multiline:
            self._text = QTextEdit(self)
            self._text.setPlainText(initial)
            self._text.setFixedHeight(120)
            self._text.setPlaceholderText("Write the memory…")
            self._text.textChanged.connect(self._update_save_enabled)
        else:
            self._text = QLineEdit(self)
            self._text.setText(initial)
            self._text.setPlaceholderText("Title")
            self._text.selectAll()
            self._text.textChanged.connect(self._update_save_enabled)
            self._text.returnPressed.connect(self._try_accept)
        layout.addWidget(self._text)
        layout.addSpacing(6)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)

        cancel_btn = QPushButton("Cancel", self)
        cancel_btn.setProperty("variant", "secondary")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)

        self._save_btn = QPushButton(save_text, self)
        self._save_btn.setProperty("variant", "primary")
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.setDefault(True)
        self._save_btn.clicked.connect(self._try_accept)
        buttons.addWidget(self._save_btn)
        layout.addLayout(buttons)

        self._update_save_enabled()
        if not multiline:
            self._text.setFocus(Qt.FocusReason.OtherFocusReason)

    def _raw_text(self) -> str:
        if self._multiline:
            return self._text.toPlainText()
        return self._text.text()

    def _update_save_enabled(self) -> None:
        self._save_btn.setEnabled(bool(self._raw_text().strip()))

    def _try_accept(self) -> None:
        if self._raw_text().strip():
            self.accept()

    def value(self) -> str:
        return self._raw_text().strip()

    @classmethod
    def get_text(
        cls,
        parent: QWidget | None,
        title: str,
        prompt: str = "",
        initial: str = "",
        multiline: bool = False,
        save_text: str = "Save",
    ) -> str | None:
        dialog = cls(parent, title, prompt, initial, multiline, save_text)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            return dialog.value()
        return None
