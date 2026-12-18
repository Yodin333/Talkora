"""Offline English ↔ Japanese translation page.

The page is UI-only: it renders events forwarded by the ``EngineBridge`` and
forwards user actions back through the bridge (translation request, click-only
speech, model management). It never imports audio, AI or translation engine
code directly.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..bridge import EngineBridge
from ..components.confirm_dialog import ConfirmDialog
from ..components.status_pill import StatusPill
from ..icons import apply_button_icon
from ..style_utils import repolish
from ..themes.manager import ThemeManager

_SOURCE_LABELS = ("Auto-detect",)
_FALLBACK_LANG_LABELS = {"en": "English", "ja": "日本語"}
_FALLBACK_PAIRS = (("en", "ja"), ("ja", "en"))
# Catalog rows are expensive widgets; build them lazily in small pages.
_CATALOG_PAGE_SIZE = 25

_SPEECH_GENERATING = "generating"
_SPEECH_SPEAKING = "speaking"
_SPEECH_ERROR = "error"

_MODEL_INSTALLED = "installed"
_MODEL_BROKEN = "broken"

_MB = 1024 * 1024


def _short_label(code: str, label: str) -> str:
    if code == "ja":
        return "日本語"
    return str(label).split(" (")[0] or str(label)


class TranslationInput(QTextEdit):
    """Multiline input that submits on Ctrl+Enter and keeps plain text only."""

    submit_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TranslationInput")
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setPlaceholderText("Enter English or Japanese text…")
        self.setMinimumHeight(108)
        self.setMaximumHeight(160)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        ):
            self.submit_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _ModelRow(QFrame):
    """One offline model direction row (status, progress, install/cancel/remove)."""

    install_requested = Signal(str, str)
    cancel_requested = Signal(str, str)
    remove_requested = Signal(str, str)

    def __init__(
        self,
        theme: ThemeManager,
        from_code: str,
        to_code: str,
        direction_label: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self.from_code = from_code
        self.to_code = to_code
        self._status = "missing"
        self._version = ""
        self._mode = "idle"  # idle | installing | removing
        self._cancelling = False
        self._other_busy = False
        self._configured = False

        self.setProperty("inset", "true")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(10)
        self._direction_label = QLabel(direction_label, self)
        self._direction_label.setObjectName("RowTitle")
        self._status_pill = StatusPill(theme, "Not installed", "neutral", self)
        self._action_btn = QPushButton("Install", self)
        self._action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action_btn.setIconSize(QSize(15, 15))
        self._action_btn.clicked.connect(self._on_action_clicked)
        top.addWidget(self._direction_label)
        top.addWidget(self._status_pill)
        top.addStretch(1)
        top.addWidget(self._action_btn)
        layout.addLayout(top)

        self._stage_label = QLabel("", self)
        self._stage_label.setObjectName("ModelStage")
        self._stage_label.setWordWrap(True)
        layout.addWidget(self._stage_label)

        self._progress = QProgressBar(self)
        self._progress.setObjectName("ModelProgress")
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(6)
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        self.apply_status("missing")

    # ------------------------------------------------------------- public API
    def apply_status(self, status: str, *, version: str = "") -> None:
        normalized = status if status in (_MODEL_INSTALLED, _MODEL_BROKEN) else "missing"
        # Model statuses refresh on every page activation; skip no-op rebuilds.
        if (
            self._configured
            and self._mode == "idle"
            and not self._cancelling
            and normalized == self._status
            and version == self._version
        ):
            return
        self._configured = True
        self._mode = "idle"
        self._cancelling = False
        self._status = normalized
        self._version = version
        self._progress.setVisible(False)
        if self._status == _MODEL_INSTALLED:
            self._status_pill.set_status("Installed", "success")
            stage = "Installed · works offline"
            if version:
                stage = f"Installed · version {version} · works offline"
            self._stage_label.setText(stage)
            self._configure_action(
                "Remove", "trash", "error", "secondary", "Remove this offline model"
            )
        elif self._status == _MODEL_BROKEN:
            self._status_pill.set_status("Incomplete", "warning")
            self._stage_label.setText("Model files are incomplete · reinstall to repair")
            self._configure_action(
                "Reinstall",
                "download",
                "on_accent",
                "primary",
                "Download and reinstall this offline model",
            )
        else:
            self._status_pill.set_status("Not installed", "neutral")
            self._stage_label.setText(
                "One-time download (~115 MB) · works offline after install"
            )
            self._configure_action(
                "Install",
                "download",
                "on_accent",
                "primary",
                "Download and install this offline model",
            )
        self._sync_enabled()

    def set_other_busy(self, busy: bool) -> None:
        self._other_busy = bool(busy)
        self._sync_enabled()

    def set_installing(self, progress=None, *, cancelling: bool = False) -> None:
        self._mode = "installing"
        self._cancelling = bool(cancelling)
        self._progress.setVisible(True)
        if self._cancelling:
            self._status_pill.set_status("Cancelling", "warning")
            self._stage_label.setText("Cancelling download…")
            self._configure_action("Cancel", "x", "error", "secondary", "")
            self._action_btn.setEnabled(False)
            return

        self._status_pill.set_status("Installing", "info")
        if progress is None:
            self._stage_label.setText("Starting download…")
            self._progress.setRange(0, 0)
            self._configure_action("Cancel", "x", "error", "secondary", "Cancel installation")
            self._action_btn.setEnabled(True)
            return

        stage = str(getattr(progress, "stage", "") or "")
        done = max(0, int(getattr(progress, "bytes_downloaded", 0) or 0))
        total = max(0, int(getattr(progress, "total_bytes", 0) or 0))
        if stage == "connecting":
            self._stage_label.setText("Connecting to model server…")
            self._progress.setRange(0, 0)
        elif stage == "downloading":
            if total > 0:
                pct = max(0, min(100, int(round(done * 100.0 / total))))
                self._progress.setRange(0, 100)
                self._progress.setValue(pct)
                self._stage_label.setText(
                    f"Downloading {pct}% · {done / _MB:.1f} / {total / _MB:.1f} MB"
                )
            else:
                self._progress.setRange(0, 0)
                self._stage_label.setText(f"Downloading · {done / _MB:.1f} MB")
        elif stage == "verifying":
            self._stage_label.setText("Verifying model archive…")
            self._progress.setRange(0, 100)
            self._progress.setValue(100)
        elif stage == "installing":
            self._stage_label.setText("Installing model files…")
            self._progress.setRange(0, 100)
            self._progress.setValue(100)
        elif stage == "done":
            self._stage_label.setText("Finishing installation…")
            self._progress.setRange(0, 100)
            self._progress.setValue(100)
        else:
            self._stage_label.setText("Preparing download…")
            self._progress.setRange(0, 0)
        self._configure_action("Cancel", "x", "error", "secondary", "Cancel installation")
        self._action_btn.setEnabled(True)

    def set_cancelling(self) -> None:
        if self._mode != "installing":
            return
        self._cancelling = True
        self._status_pill.set_status("Cancelling", "warning")
        self._stage_label.setText("Cancelling download…")
        self._configure_action("Cancel", "x", "error", "secondary", "")
        self._action_btn.setEnabled(False)

    def set_removing(self) -> None:
        self._mode = "removing"
        self._cancelling = False
        self._status_pill.set_status("Removing", "warning")
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)
        self._stage_label.setText("Removing model files…")
        self._configure_action("Removing…", "trash", "muted", "secondary", "")
        self._action_btn.setEnabled(False)

    def refresh_icon(self, theme: ThemeManager) -> None:
        self._theme = theme
        if self._mode == "installing":
            apply_button_icon(self._action_btn, "x", "error", theme, 15)
        elif self._mode == "removing":
            apply_button_icon(self._action_btn, "trash", "muted", theme, 15)
        elif self._status == _MODEL_INSTALLED:
            apply_button_icon(self._action_btn, "trash", "error", theme, 15)
        else:
            apply_button_icon(self._action_btn, "download", "on_accent", theme, 15)

    # -------------------------------------------------------------- internals
    def _sync_enabled(self) -> None:
        if self._mode != "idle":
            return
        self._action_btn.setEnabled(not self._other_busy)

    def _configure_action(
        self, text: str, icon_name: str, role: str, variant: str, tooltip: str
    ) -> None:
        self._action_btn.setText(text)
        self._action_btn.setProperty("variant", variant)
        repolish(self._action_btn)
        apply_button_icon(self._action_btn, icon_name, role, self._theme, 15)
        self._action_btn.setToolTip(tooltip)

    def _on_action_clicked(self) -> None:
        if self._mode == "installing":
            if not self._cancelling:
                self.cancel_requested.emit(self.from_code, self.to_code)
            return
        if self._mode != "idle" or self._other_busy:
            return
        if self._status == _MODEL_INSTALLED:
            self.remove_requested.emit(self.from_code, self.to_code)
        else:
            self.install_requested.emit(self.from_code, self.to_code)


class TranslationPage(QWidget):
    """Offline translation workspace wired to the ``EngineBridge``."""

    def __init__(
        self,
        theme: ThemeManager,
        bridge: EngineBridge,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._bridge = bridge
        self._available = bool(self._bridge.has_translation())
        self._max_chars = max(1, int(self._bridge.translation_max_chars() or 2000))

        languages = self._bridge.translation_languages() or ()
        labels: dict[str, str] = {}
        for item in languages:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                labels[str(item[0])] = _short_label(str(item[0]), str(item[1]))
        if not labels:
            labels = dict(_FALLBACK_LANG_LABELS)
        self._lang_labels = labels

        pairs = []
        for item in self._bridge.translation_pairs() or ():
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                pair = (str(item[0]), str(item[1]))
                if pair not in pairs:
                    pairs.append(pair)
        if not pairs:
            pairs = list(_FALLBACK_PAIRS)
        self._pairs = tuple(pairs)

        self._pending_request_id: str | None = None
        self._translating = False
        self._result_text = ""
        self._result_lang = ""
        self._result_from = ""
        self._result_to = ""
        self._speech_state = "idle"
        self._copy_feedback = False
        self._model_statuses: tuple = ()
        self._model_rows: dict[tuple[str, str], _ModelRow] = {}
        self._active_model_op: tuple[str, str, str] | None = None
        self._model_cancelling = False
        self._catalog_snapshot = None
        self._catalog_rows: dict[tuple[str, str], _ModelRow] = {}
        self._catalog_expanded = False
        self._catalog_visible_limit = _CATALOG_PAGE_SIZE
        self._catalog_built_key: tuple | None = None
        self._lang_options_key: tuple | None = None

        self._catalog_filter_timer = QTimer(self)
        self._catalog_filter_timer.setSingleShot(True)
        self._catalog_filter_timer.setInterval(180)

        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.setInterval(1200)

        self._build_ui()
        self._copy_timer.timeout.connect(self._reset_copy_feedback)
        self._catalog_filter_timer.timeout.connect(self._rebuild_catalog_rows)
        theme.theme_changed.connect(self._on_theme_changed)

        self._set_speech_controls()
        self._update_input_state()
        self._hide_status_row()
        if not self._available:
            self._set_unavailable("Offline translation is not available in this build.")
            self._apply_model_statuses(())
        else:
            self._apply_model_statuses(self._bridge.translation_model_statuses())
            snapshot = self._bridge.translation_catalog_snapshot()
            if snapshot is not None:
                self.on_catalog_changed(snapshot)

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
        column.setObjectName("TranslationColumn")
        column.setMaximumWidth(920)
        column.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        body = QVBoxLayout(column)
        body.setContentsMargins(20, 16, 20, 22)
        body.setSpacing(12)

        # Feature chips
        chips = QHBoxLayout()
        chips.setSpacing(8)
        chip_offline = QLabel("Offline · English ↔ 日本語", column)
        chip_offline.setProperty("chip", "accent")
        chip_text = QLabel("Text first · click Speak to hear it", column)
        chip_text.setProperty("chip", "neutral")
        chips.addWidget(chip_offline)
        chips.addWidget(chip_text)
        chips.addStretch(1)
        body.addLayout(chips)

        # Language selector card
        lang_card = QFrame(column)
        lang_card.setProperty("card", "true")
        lang_layout = QVBoxLayout(lang_card)
        lang_layout.setContentsMargins(18, 14, 18, 14)
        lang_layout.setSpacing(10)

        selectors = QHBoxLayout()
        selectors.setSpacing(12)

        source_box = QVBoxLayout()
        source_box.setSpacing(4)
        source_caption = QLabel("From", lang_card)
        source_caption.setObjectName("CaptionStrong")
        source_box.addWidget(source_caption)
        self._source_combo = QComboBox(lang_card)
        self._source_combo.setObjectName("TranslationSourceCombo")
        self._source_combo.addItem("Auto-detect", "auto")
        for code, label in self._lang_labels.items():
            self._source_combo.addItem(label, code)
        self._source_combo.setMinimumWidth(180)
        source_box.addWidget(self._source_combo)
        selectors.addLayout(source_box, 1)

        self._swap_btn = QPushButton("", lang_card)
        self._swap_btn.setProperty("variant", "secondary")
        self._swap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._swap_btn.setFixedSize(40, 40)
        self._swap_btn.setToolTip("Swap source and target languages")
        self._swap_btn.setAccessibleName("Swap languages")
        self._swap_btn.clicked.connect(self._on_swap_clicked)
        apply_button_icon(self._swap_btn, "arrow-left-right", "accent", self._theme, 18)
        selectors.addWidget(
            self._swap_btn, 0, Qt.AlignmentFlag.AlignBottom
        )

        target_box = QVBoxLayout()
        target_box.setSpacing(4)
        target_caption = QLabel("To", lang_card)
        target_caption.setObjectName("CaptionStrong")
        target_box.addWidget(target_caption)
        self._target_combo = QComboBox(lang_card)
        self._target_combo.setObjectName("TranslationTargetCombo")
        for code, label in self._lang_labels.items():
            self._target_combo.addItem(label, code)
        self._target_combo.setMinimumWidth(180)
        target_index = self._target_combo.findData("ja")
        if target_index >= 0:
            self._target_combo.setCurrentIndex(target_index)
        target_box.addWidget(self._target_combo)
        selectors.addLayout(target_box, 1)

        lang_layout.addLayout(selectors)
        body.addWidget(lang_card)

        # Input card
        input_card = QFrame(column)
        input_card.setProperty("card", "true")
        input_layout = QVBoxLayout(input_card)
        input_layout.setContentsMargins(18, 14, 18, 14)
        input_layout.setSpacing(8)

        input_header = QHBoxLayout()
        input_header.setSpacing(8)
        input_title = QLabel("Text to translate", input_card)
        input_title.setObjectName("CardTitle")
        input_hint = QLabel("Ctrl+Enter", input_card)
        input_hint.setObjectName("Caption")
        self._char_count = QLabel("", input_card)
        self._char_count.setObjectName("TranslationCounter")
        input_header.addWidget(input_title)
        input_header.addStretch(1)
        input_header.addWidget(input_hint)
        input_header.addWidget(self._char_count)
        input_layout.addLayout(input_header)

        self._input = TranslationInput(input_card)
        self._input.textChanged.connect(self._on_input_changed)
        self._input.submit_requested.connect(self._on_translate_clicked)
        input_layout.addWidget(self._input)

        input_actions = QHBoxLayout()
        input_actions.setSpacing(8)
        self._clear_btn = QPushButton("Clear", input_card)
        self._clear_btn.setProperty("variant", "ghost")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.setToolTip("Clear the text and translation result")
        self._clear_btn.clicked.connect(self._on_clear_clicked)
        self._translate_btn = QPushButton("Translate", input_card)
        self._translate_btn.setProperty("variant", "primary")
        self._translate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._translate_btn.setToolTip("Translate offline (Ctrl+Enter)")
        self._translate_btn.setIconSize(QSize(15, 15))
        self._translate_btn.clicked.connect(self._on_translate_clicked)
        apply_button_icon(self._translate_btn, "languages", "on_accent", self._theme, 15)
        input_actions.addWidget(self._clear_btn)
        input_actions.addStretch(1)
        input_actions.addWidget(self._translate_btn)
        input_layout.addLayout(input_actions)
        body.addWidget(input_card)

        # Loading / error row
        self._status_row = QFrame(column)
        self._status_row.setProperty("inset", "true")
        status_layout = QHBoxLayout(self._status_row)
        status_layout.setContentsMargins(12, 10, 12, 10)
        status_layout.setSpacing(10)
        self._status_progress = QProgressBar(self._status_row)
        self._status_progress.setObjectName("TranslationProgress")
        self._status_progress.setTextVisible(False)
        self._status_progress.setRange(0, 0)
        self._status_progress.setFixedWidth(132)
        self._status_progress.setFixedHeight(6)
        self._status_label = QLabel("", self._status_row)
        self._status_label.setWordWrap(True)
        status_layout.addWidget(self._status_progress, 0, Qt.AlignmentFlag.AlignVCenter)
        status_layout.addWidget(self._status_label, 1)
        body.addWidget(self._status_row)

        # Result card
        self._result_card = QFrame(column)
        self._result_card.setProperty("card", "true")
        result_layout = QVBoxLayout(self._result_card)
        result_layout.setContentsMargins(18, 14, 18, 14)
        result_layout.setSpacing(8)

        result_header = QHBoxLayout()
        result_header.setSpacing(8)
        self._direction_label = QLabel("", self._result_card)
        self._direction_label.setObjectName("TranslationDirection")
        self._direction_label.setVisible(False)
        self._copy_btn = QPushButton("Copy", self._result_card)
        self._copy_btn.setProperty("variant", "secondary")
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.setIconSize(QSize(15, 15))
        self._copy_btn.setToolTip("Copy the translation")
        self._copy_btn.clicked.connect(self._on_copy_clicked)
        apply_button_icon(self._copy_btn, "copy", "secondary", self._theme, 15)
        self._speak_btn = QPushButton("Speak", self._result_card)
        self._speak_btn.setProperty("variant", "secondary")
        self._speak_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._speak_btn.setIconSize(QSize(15, 15))
        self._speak_btn.setToolTip("Generate and play speech for this translation")
        self._speak_btn.clicked.connect(self._on_speak_clicked)
        apply_button_icon(self._speak_btn, "volume-2", "secondary", self._theme, 15)
        result_header.addWidget(self._direction_label)
        result_header.addStretch(1)
        result_header.addWidget(self._copy_btn)
        result_header.addWidget(self._speak_btn)
        result_layout.addLayout(result_header)

        self._result_edit = QTextEdit(self._result_card)
        self._result_edit.setObjectName("TranslationResult")
        self._result_edit.setReadOnly(True)
        self._result_edit.setAcceptRichText(False)
        self._result_edit.setPlaceholderText("Translation appears here.")
        self._result_edit.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self._result_edit.setMinimumHeight(92)
        self._result_edit.setMaximumHeight(180)
        result_layout.addWidget(self._result_edit)
        body.addWidget(self._result_card)

        # Offline models card
        self._models_card = QFrame(column)
        self._models_card.setProperty("card", "true")
        models_layout = QVBoxLayout(self._models_card)
        models_layout.setContentsMargins(18, 14, 18, 14)
        models_layout.setSpacing(10)

        models_header = QHBoxLayout()
        models_header.setSpacing(8)
        models_title = QLabel("Offline models", self._models_card)
        models_title.setObjectName("CardTitle")
        models_hint = QLabel("Download once · then works without internet", self._models_card)
        models_hint.setObjectName("Caption")
        models_header.addWidget(models_title)
        models_header.addStretch(1)
        models_header.addWidget(models_hint)
        models_layout.addLayout(models_header)

        self._model_unavailable = QLabel("", self._models_card)
        self._model_unavailable.setProperty("notice", "warning")
        self._model_unavailable.setWordWrap(True)
        self._model_unavailable.setVisible(False)
        models_layout.addWidget(self._model_unavailable)

        self._models_rows_container = QWidget(self._models_card)
        rows_layout = QVBoxLayout(self._models_rows_container)
        rows_layout.setContentsMargins(0, 0, 0, 0)
        rows_layout.setSpacing(8)
        for from_code, to_code in self._pairs:
            direction = (
                f"{self._lang_labels.get(from_code, from_code)} → "
                f"{self._lang_labels.get(to_code, to_code)}"
            )
            row = _ModelRow(
                self._theme,
                from_code,
                to_code,
                direction,
                self._models_rows_container,
            )
            row.install_requested.connect(self._on_install_requested)
            row.cancel_requested.connect(self._on_cancel_requested)
            row.remove_requested.connect(self._on_remove_requested)
            rows_layout.addWidget(row)
            self._model_rows[(from_code, to_code)] = row
        models_layout.addWidget(self._models_rows_container)

        self._model_notice = QLabel("", self._models_card)
        self._model_notice.setProperty("notice", "info")
        self._model_notice.setWordWrap(True)
        self._model_notice.setVisible(False)
        models_layout.addWidget(self._model_notice)
        body.addWidget(self._models_card)

        # Catalog card (lazy network refresh only on explicit user action)
        self._catalog_card = QFrame(column)
        self._catalog_card.setProperty("card", "true")
        catalog_layout = QVBoxLayout(self._catalog_card)
        catalog_layout.setContentsMargins(18, 14, 18, 14)
        catalog_layout.setSpacing(10)

        catalog_header = QHBoxLayout()
        catalog_header.setSpacing(8)
        catalog_title = QLabel("More models", self._catalog_card)
        catalog_title.setObjectName("CardTitle")
        self._catalog_toggle_btn = QPushButton("Browse models", self._catalog_card)
        self._catalog_toggle_btn.setProperty("variant", "secondary")
        self._catalog_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._catalog_toggle_btn.clicked.connect(self._on_toggle_catalog_clicked)
        self._catalog_refresh_btn = QPushButton("Refresh catalog", self._catalog_card)
        self._catalog_refresh_btn.setProperty("variant", "secondary")
        self._catalog_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._catalog_refresh_btn.setIconSize(QSize(15, 15))
        self._catalog_refresh_btn.clicked.connect(self._on_refresh_catalog_clicked)
        apply_button_icon(self._catalog_refresh_btn, "download", "secondary", self._theme, 15)
        catalog_header.addWidget(catalog_title)
        catalog_header.addStretch(1)
        catalog_header.addWidget(self._catalog_toggle_btn)
        catalog_header.addWidget(self._catalog_refresh_btn)
        catalog_layout.addLayout(catalog_header)

        catalog_hint = QLabel(
            "Browse the official Argos catalog when online. Downloaded models work offline. "
            "English ↔ Japanese stays available as the built-in fallback.",
            self._catalog_card,
        )
        catalog_hint.setObjectName("Caption")
        catalog_hint.setWordWrap(True)
        catalog_layout.addWidget(catalog_hint)

        self._catalog_search = QLineEdit(self._catalog_card)
        self._catalog_search.setPlaceholderText("Filter languages or codes (e.g. Spanish, en, zh)…")
        self._catalog_search.textChanged.connect(self._on_catalog_search_changed)
        catalog_layout.addWidget(self._catalog_search)

        self._catalog_status = QLabel(
            "Catalog not loaded yet. Click Refresh catalog to browse more languages.",
            self._catalog_card,
        )
        self._catalog_status.setObjectName("Caption")
        self._catalog_status.setWordWrap(True)
        catalog_layout.addWidget(self._catalog_status)

        self._catalog_rows_container = QWidget(self._catalog_card)
        self._catalog_rows_layout = QVBoxLayout(self._catalog_rows_container)
        self._catalog_rows_layout.setContentsMargins(0, 0, 0, 0)
        self._catalog_rows_layout.setSpacing(8)
        # Hidden until the user asks to browse; keeps page activation cheap.
        self._catalog_rows_container.setVisible(False)
        catalog_layout.addWidget(self._catalog_rows_container)
        body.addWidget(self._catalog_card)

        body.addStretch(1)

        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        self._scroll.setWidget(content)
        layout.addWidget(self._scroll, 1)

    # ------------------------------------------------------------- public API
    def refresh_models(self) -> None:
        if self._bridge.has_translation():
            self._bridge.refresh_translation_models()
            # Catalog rows are built lazily; activating the page must stay cheap.
            self._refresh_language_options()

    def is_translating(self) -> bool:
        return self._translating

    def result_text(self) -> str:
        return self._result_text

    def speech_state(self) -> str:
        return self._speech_state

    # ------------------------------------------------------ input/result logic
    def _on_input_changed(self) -> None:
        self._update_input_state()

    def _update_input_state(self) -> None:
        text = self._input.toPlainText()
        count = len(text)
        over = count > self._max_chars
        self._char_count.setText(f"{count:,} / {self._max_chars:,}")
        self._char_count.setProperty("over", "true" if over else "false")
        repolish(self._char_count)
        can_translate = (
            self._available
            and bool(text.strip())
            and not over
            and not self._translating
        )
        self._translate_btn.setEnabled(can_translate)
        self._swap_btn.setEnabled(not self._translating)
        self._input.setEnabled(not self._translating)

    def _direction_text(self, from_code: str, to_code: str) -> str:
        return (
            f"{self._lang_labels.get(from_code, from_code)} → "
            f"{self._lang_labels.get(to_code, to_code)}"
        )

    def _on_translate_clicked(self) -> None:
        if self._translating:
            return
        text = self._input.toPlainText().strip()
        if not text:
            self._show_status_error("Enter text to translate.")
            return
        if len(text) > self._max_chars:
            self._show_status_error(
                "Text is too long for offline translation. "
                f"The limit is {self._max_chars:,} characters."
            )
            return
        if not self._available:
            self._show_status_error("Offline translation is not available in this build.")
            return
        source = str(self._source_combo.currentData() or "auto")
        target = str(self._target_combo.currentData() or "ja")
        request_id = self._bridge.translate_text(text, source, target)
        if not request_id:
            self._set_speech_state_ui("idle", "")
            self._show_status_error("Offline translation is not available.")
            return
        self._pending_request_id = str(request_id)
        self._translating = True
        self._clear_result()
        self._set_speech_state_ui("idle", "", touch_status=False)
        self._show_status_loading("Translating…")
        self._update_input_state()

    def _on_clear_clicked(self) -> None:
        self._pending_request_id = None
        self._translating = False
        self._input.clear()
        self._clear_result()
        self._hide_status_row()
        self._update_input_state()
        self._bridge.discard_translation_speech()

    def _on_swap_clicked(self) -> None:
        if self._translating:
            return
        source = str(self._source_combo.currentData() or "auto")
        target = str(self._target_combo.currentData() or "ja")
        new_source = target
        if source in self._lang_labels:
            new_target = source
        else:
            new_target = "en" if target == "ja" else "ja"
        self._select_combo(self._source_combo, new_source)
        self._select_combo(self._target_combo, new_target)
        if self._result_text:
            moved = self._result_text
            self._bridge.discard_translation_speech()
            self._input.setPlainText(moved)
            self._clear_result()
            self._hide_status_row()
            self._update_input_state()

    @staticmethod
    def _select_combo(combo: QComboBox, code: str) -> None:
        index = combo.findData(code)
        if index >= 0:
            combo.setCurrentIndex(index)

    def _on_copy_clicked(self) -> None:
        if not self._result_text:
            return
        QApplication.clipboard().setText(self._result_text)
        self._copy_feedback = True
        self._copy_btn.setText("Copied")
        apply_button_icon(self._copy_btn, "check", "success", self._theme, 15)
        self._copy_timer.start()

    def _reset_copy_feedback(self) -> None:
        self._copy_timer.stop()
        self._copy_feedback = False
        self._copy_btn.setText("Copy")
        apply_button_icon(self._copy_btn, "copy", "secondary", self._theme, 15)

    def _on_speak_clicked(self) -> None:
        if (
            not self._available
            or not self._result_text
            or self._translating
            or self._speech_state in (_SPEECH_GENERATING, _SPEECH_SPEAKING)
        ):
            return
        self._bridge.speak_translation(self._result_text, self._result_lang)
        self._set_speech_state_ui(_SPEECH_GENERATING, "")

    # ----------------------------------------------------------- engine events
    def on_translation_started(
        self, request_id: str, from_code: str, to_code: str  # noqa: ARG002
    ) -> None:
        if request_id != self._pending_request_id:
            return
        self._show_status_loading("Translating…")

    def on_translation_completed(
        self,
        request_id: str,
        source_text: str,  # noqa: ARG002
        translated_text: str,
        from_code: str,
        to_code: str,
        elapsed_s: float = 0.0,  # noqa: ARG002
    ) -> None:
        if request_id != self._pending_request_id:
            return
        self._pending_request_id = None
        self._translating = False
        self._set_result(translated_text, from_code, to_code)
        self._hide_status_row()
        self._update_input_state()

    def on_translation_failed(
        self, request_id: str, message: str, code: str = "failed"  # noqa: ARG002
    ) -> None:
        if request_id != self._pending_request_id:
            return
        self._pending_request_id = None
        self._translating = False
        self._clear_result()
        self._show_status_error(message or "Offline translation failed. Please try again.")
        self._update_input_state()

    def on_speech_state(self, state: str, detail: str = "") -> None:
        self._set_speech_state_ui(state, detail)

    def on_models_changed(self, statuses) -> None:
        self._apply_model_statuses(statuses)

    def on_model_progress(self, progress) -> None:
        if self._model_cancelling:
            return
        active = self._active_model_op
        if active is None or active[0] != "install":
            return
        pair = (str(getattr(progress, "from_code", "")), str(getattr(progress, "to_code", "")))
        if (active[1], active[2]) != pair:
            return
        row = self._model_rows.get(pair) or self._catalog_rows.get(pair)
        if isinstance(row, _ModelRow):
            row.set_installing(progress)

    def on_model_operation(
        self,
        action: str,  # noqa: ARG002
        from_code: str,
        to_code: str,
        ok: bool,
        message: str,
        cancelled: bool = False,
        statuses=(),
    ) -> None:
        self._active_model_op = None
        self._model_cancelling = False
        if statuses:
            self._apply_model_statuses(statuses)
        else:
            self._apply_model_statuses(self._model_statuses)
        tone = "success" if ok else ("warning" if cancelled else "error")
        self._show_model_notice(message or "", tone)
        self._update_model_busy_flags()

    # ------------------------------------------------------------- catalog
    def _on_toggle_catalog_clicked(self) -> None:
        self._catalog_expanded = not self._catalog_expanded
        self._catalog_rows_container.setVisible(self._catalog_expanded)
        self._catalog_toggle_btn.setText(
            "Hide models" if self._catalog_expanded else "Browse models"
        )
        if self._catalog_expanded:
            self._rebuild_catalog_rows()

    def _on_catalog_search_changed(self, _text: str) -> None:
        # Typing implies browsing: expand once, then debounce the rebuild.
        if not self._catalog_expanded:
            self._catalog_expanded = True
            self._catalog_rows_container.setVisible(True)
            self._catalog_toggle_btn.setText("Hide models")
        self._catalog_visible_limit = _CATALOG_PAGE_SIZE
        self._catalog_filter_timer.start()

    def _on_refresh_catalog_clicked(self) -> None:
        if not self._available:
            return
        if not self._catalog_expanded:
            self._catalog_expanded = True
            self._catalog_rows_container.setVisible(True)
            self._catalog_toggle_btn.setText("Hide models")
        self._catalog_refresh_btn.setEnabled(False)
        self._catalog_status.setText("Loading catalog…")
        self._bridge.refresh_translation_catalog()

    def on_catalog_changed(self, snapshot) -> None:
        self._catalog_snapshot = snapshot
        self._catalog_refresh_btn.setEnabled(self._available)
        packages = (
            tuple(getattr(snapshot, "packages", ()) or ())
            if snapshot is not None
            else ()
        )
        if snapshot is None:
            message = "Catalog not loaded yet. Click Refresh catalog to browse more languages."
        else:
            message = str(getattr(snapshot, "message", "") or "")
            if not message:
                message = f"{len(packages)} translation packages available."
        self._catalog_status.setText(message)
        self._catalog_toggle_btn.setEnabled(self._available)
        self._refresh_language_options()
        if self._catalog_expanded:
            self._catalog_visible_limit = _CATALOG_PAGE_SIZE
            self._rebuild_catalog_rows()
        else:
            self._catalog_built_key = None

    def _refresh_language_options(self) -> None:
        languages = self._bridge.translation_languages() or ()
        labels: dict[str, str] = {}
        for item in languages:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                labels[str(item[0])] = _short_label(str(item[0]), str(item[1]))
        if not labels:
            labels = dict(self._lang_labels)
        # Keep any already-known labels.
        for code, label in self._lang_labels.items():
            labels.setdefault(code, label)
        self._lang_labels = labels

        # Refilling combo boxes is only needed when the language set changes.
        key = tuple(sorted(labels.items()))
        if key == self._lang_options_key:
            return
        self._lang_options_key = key

        def refill(combo: QComboBox, *, include_auto: bool) -> None:
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            if include_auto:
                combo.addItem("Auto-detect", "auto")
            for code, label in self._lang_labels.items():
                combo.addItem(label, code)
            index = combo.findData(current)
            if index < 0:
                index = combo.findData("ja" if not include_auto else "auto")
            if index < 0 and combo.count():
                index = 0
            if index >= 0:
                combo.setCurrentIndex(index)
            combo.blockSignals(False)

        refill(self._source_combo, include_auto=True)
        refill(self._target_combo, include_auto=False)

    def _clear_catalog_rows(self) -> None:
        while self._catalog_rows_layout.count():
            item = self._catalog_rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._catalog_rows.clear()

    def _on_catalog_show_more(self) -> None:
        self._catalog_visible_limit += _CATALOG_PAGE_SIZE
        self._rebuild_catalog_rows()

    def _rebuild_catalog_rows(self) -> None:
        # Never build catalog widgets while collapsed; page activation is cheap.
        if not self._catalog_expanded:
            self._catalog_built_key = None
            return
        snapshot = self._catalog_snapshot
        packages = list(getattr(snapshot, "packages", ()) or ()) if snapshot is not None else []
        query = str(self._catalog_search.text() or "").strip().lower()
        key = (
            str(getattr(snapshot, "fetched_at", "") or ""),
            len(packages),
            query,
            self._catalog_visible_limit,
        )
        if key == self._catalog_built_key:
            return
        self._catalog_built_key = key
        self._clear_catalog_rows()
        if query:
            filtered = []
            for pkg in packages:
                hay = " ".join(
                    [
                        str(getattr(pkg, "from_code", "")),
                        str(getattr(pkg, "to_code", "")),
                        str(getattr(pkg, "from_name", "")),
                        str(getattr(pkg, "to_name", "")),
                        str(getattr(pkg, "direction_label", "")),
                    ]
                ).lower()
                if query in hay:
                    filtered.append(pkg)
            packages = filtered
        # Show installed/pinned-relevant entries first, then others.
        statuses = {
            (str(getattr(item, "from_code", "")), str(getattr(item, "to_code", ""))): item
            for item in (self._model_statuses or ())
        }

        def sort_key(pkg):
            pair = (str(getattr(pkg, "from_code", "")), str(getattr(pkg, "to_code", "")))
            status = statuses.get(pair)
            installed = bool(status is not None and getattr(status, "installed", False))
            broken = bool(status is not None and getattr(status, "broken", False))
            pinned = bool(getattr(pkg, "pinned", False))
            return (0 if broken else 1 if installed else 2 if pinned else 3, str(getattr(pkg, "from_name", "")).casefold(), str(getattr(pkg, "to_name", "")).casefold())

        packages.sort(key=sort_key)
        shown = packages[: self._catalog_visible_limit]
        if not shown:
            empty = QLabel(
                "No catalog models match this filter." if query else "No catalog loaded yet.",
                self._catalog_rows_container,
            )
            empty.setObjectName("Caption")
            empty.setWordWrap(True)
            self._catalog_rows_layout.addWidget(empty)
            self._catalog_rows[("__empty__", "")] = empty  # type: ignore[assignment]
            return

        for pkg in shown:
            from_code = str(getattr(pkg, "from_code", ""))
            to_code = str(getattr(pkg, "to_code", ""))
            pair = (from_code, to_code)
            label = str(getattr(pkg, "direction_label", None) or f"{from_code} → {to_code}")
            size = int(getattr(pkg, "download_bytes", 0) or 0)
            version = str(getattr(pkg, "version", "") or "")
            meta = []
            if version:
                meta.append(f"v{version}")
            if size > 0:
                meta.append(f"{size / _MB:.1f} MB")
            if bool(getattr(pkg, "pinned", False)):
                meta.append("built-in fallback")
            if meta:
                label = f"{label}  ·  {' · '.join(meta)}"
            row = _ModelRow(self._theme, from_code, to_code, label, self._catalog_rows_container)
            row.install_requested.connect(self._on_catalog_install_requested)
            row.cancel_requested.connect(self._on_cancel_requested)
            row.remove_requested.connect(self._on_remove_requested)
            self._catalog_rows[pair] = row
            self._catalog_rows_layout.addWidget(row)
            status = statuses.get(pair)
            if status is None:
                row.apply_status("missing")
            else:
                row.apply_status(
                    str(getattr(status, "status", "missing")),
                    version=str(getattr(status, "version", "") or ""),
                )
            active = self._active_model_op
            if active is not None and pair != (active[1], active[2]):
                row.set_other_busy(True)

        remaining = len(packages) - len(shown)
        if remaining > 0:
            more = QPushButton(
                f"Show {min(remaining, _CATALOG_PAGE_SIZE)} more ({remaining} remaining)",
                self._catalog_rows_container,
            )
            more.setProperty("variant", "ghost")
            more.setCursor(Qt.CursorShape.PointingHandCursor)
            more.clicked.connect(self._on_catalog_show_more)
            self._catalog_rows_layout.addWidget(more)
        self._update_model_busy_flags()

    def _on_catalog_install_requested(self, from_code: str, to_code: str) -> None:
        if not self._available or self._active_model_op is not None:
            return
        snapshot = self._catalog_snapshot
        package = snapshot.find(from_code, to_code) if snapshot is not None else None
        pair = (from_code, to_code)
        row = self._catalog_rows.get(pair) or self._model_rows.get(pair)
        if row is None:
            return
        self._active_model_op = ("install", from_code, to_code)
        self._model_cancelling = False
        self._model_notice.setVisible(False)
        row.set_installing(None)
        self._update_model_busy_flags()
        self._bridge.install_translation_model(from_code, to_code, package)

    # ------------------------------------------------------------- model logic
    def _apply_model_statuses(self, statuses) -> None:
        statuses = tuple(statuses or ())
        self._model_statuses = statuses
        if not self._available:
            self._set_unavailable("Offline translation is not available in this build.")
            return
        if not statuses:
            self._set_unavailable(
                "Offline translation models are unavailable: model status could not be read."
            )
            return
        self._model_unavailable.setVisible(False)
        self._models_rows_container.setVisible(True)
        by_pair = {
            (str(getattr(item, "from_code", "")), str(getattr(item, "to_code", ""))): item
            for item in statuses
        }
        # Add rows for installed/broken catalog models not in the fixed list.
        for pair, item in by_pair.items():
            if pair in self._model_rows:
                continue
            status = str(getattr(item, "status", "missing"))
            if status not in (_MODEL_INSTALLED, _MODEL_BROKEN):
                continue
            from_code, to_code = pair
            direction = (
                f"{self._lang_labels.get(from_code, from_code)} → "
                f"{self._lang_labels.get(to_code, to_code)}"
            )
            row = _ModelRow(self._theme, from_code, to_code, direction, self._models_rows_container)
            row.install_requested.connect(self._on_install_requested)
            row.cancel_requested.connect(self._on_cancel_requested)
            row.remove_requested.connect(self._on_remove_requested)
            self._models_rows_container.layout().addWidget(row)
            self._model_rows[pair] = row
        active_target = None
        if self._active_model_op is not None:
            active_target = (self._active_model_op[1], self._active_model_op[2])
        for pair, row in self._model_rows.items():
            if active_target is not None and pair == active_target:
                continue
            item = by_pair.get(pair)
            if item is None:
                row.apply_status("missing")
            else:
                row.apply_status(
                    str(getattr(item, "status", "missing")),
                    version=str(getattr(item, "version", "") or ""),
                )
        # Keep catalog rows in sync with installed status.
        for pair, row in self._catalog_rows.items():
            if not isinstance(row, _ModelRow):
                continue
            if active_target is not None and pair == active_target:
                continue
            item = by_pair.get(pair)
            if item is None:
                row.apply_status("missing")
            else:
                row.apply_status(
                    str(getattr(item, "status", "missing")),
                    version=str(getattr(item, "version", "") or ""),
                )
        self._refresh_language_options()
        self._update_model_busy_flags()

    def _update_model_busy_flags(self) -> None:
        active = self._active_model_op
        for pair, row in list(self._model_rows.items()) + list(self._catalog_rows.items()):
            if not isinstance(row, _ModelRow):
                continue
            if active is None:
                row.set_other_busy(False)
            elif pair == (active[1], active[2]):
                row.set_other_busy(False)
            else:
                row.set_other_busy(True)

    def _set_unavailable(self, text: str) -> None:
        self._model_unavailable.setText(text)
        self._model_unavailable.setVisible(True)
        self._models_rows_container.setVisible(False)

    def _show_model_notice(self, text: str, tone: str) -> None:
        self._model_notice.setText(text)
        self._model_notice.setProperty("notice", tone)
        repolish(self._model_notice)
        self._model_notice.setVisible(bool(text))

    def _on_install_requested(self, from_code: str, to_code: str) -> None:
        if not self._available or self._active_model_op is not None:
            return
        pair = (from_code, to_code)
        row = self._model_rows.get(pair) or self._catalog_rows.get(pair)
        if row is None or not isinstance(row, _ModelRow):
            return
        self._active_model_op = ("install", from_code, to_code)
        self._model_cancelling = False
        self._model_notice.setVisible(False)
        row.set_installing(None)
        self._update_model_busy_flags()
        package = None
        snapshot = self._catalog_snapshot
        if snapshot is not None:
            package = snapshot.find(from_code, to_code)
        self._bridge.install_translation_model(from_code, to_code, package)

    def _on_cancel_requested(self, from_code: str, to_code: str) -> None:
        active = self._active_model_op
        if active != ("install", from_code, to_code):
            return
        self._model_cancelling = True
        row = self._model_rows.get((from_code, to_code))
        if row is not None:
            row.set_cancelling()
        self._bridge.cancel_translation_install(from_code, to_code)

    def _on_remove_requested(self, from_code: str, to_code: str) -> None:
        if not self._available or self._active_model_op is not None:
            return
        pair = (from_code, to_code)
        row = self._model_rows.get(pair) or self._catalog_rows.get(pair)
        if not isinstance(row, _ModelRow):
            return
        label = self._direction_text(from_code, to_code)
        confirmed = ConfirmDialog.ask(
            self,
            "Remove offline model",
            f"Remove the {label} offline translation model? "
            "You will need internet to download it again if you want it back.",
            confirm_text="Remove",
            cancel_text="Cancel",
            destructive=True,
        )
        if not confirmed:
            return
        self._active_model_op = ("remove", from_code, to_code)
        self._model_cancelling = False
        self._model_notice.setVisible(False)
        row.set_removing()
        self._update_model_busy_flags()
        self._bridge.remove_translation_model(from_code, to_code)

    # ---------------------------------------------------------- status helpers
    def _show_status_loading(self, text: str) -> None:
        self._status_progress.setRange(0, 0)
        self._status_progress.setVisible(True)
        self._status_label.setText(text)
        self._status_label.setProperty("status", "loading")
        self._status_label.setProperty("notice", "")
        repolish(self._status_label)
        self._status_row.setVisible(True)

    def _show_status_error(self, text: str) -> None:
        self._status_progress.setVisible(False)
        self._status_label.setText(text)
        self._status_label.setProperty("status", "")
        self._status_label.setProperty("notice", "error")
        repolish(self._status_label)
        self._status_row.setVisible(True)

    def _hide_status_row(self) -> None:
        self._status_row.setVisible(False)

    def _set_result(self, text: str, from_code: str, to_code: str) -> None:
        self._reset_copy_feedback()
        self._result_text = text or ""
        self._result_from = from_code
        self._result_to = to_code
        self._result_lang = to_code if self._result_text else ""
        self._result_edit.setPlainText(self._result_text)
        if self._result_text:
            self._direction_label.setText(self._direction_text(from_code, to_code))
            self._direction_label.setVisible(True)
        else:
            self._direction_label.setText("")
            self._direction_label.setVisible(False)
        self._speech_state = "idle"
        self._set_speech_controls()

    def _clear_result(self) -> None:
        self._set_result("", "", "")

    def _set_speech_state_ui(
        self, state: str, detail: str = "", *, touch_status: bool = True
    ) -> None:
        normalized = state if state in (_SPEECH_GENERATING, _SPEECH_SPEAKING, _SPEECH_ERROR) else "idle"
        self._speech_state = normalized
        if touch_status and not self._translating:
            if normalized == _SPEECH_GENERATING:
                self._show_status_loading("Generating speech…")
            elif normalized == _SPEECH_SPEAKING:
                self._show_status_loading("Playing audio…")
            elif normalized == _SPEECH_ERROR:
                self._show_status_error(
                    detail or "Could not generate speech. Please try again."
                )
            else:
                self._hide_status_row()
        self._set_speech_controls()

    def _set_speech_controls(self) -> None:
        has_result = bool(self._result_text)
        busy = self._speech_state in (_SPEECH_GENERATING, _SPEECH_SPEAKING)
        self._copy_btn.setEnabled(has_result and not self._translating)
        self._speak_btn.setEnabled(
            self._available and has_result and not busy and not self._translating
        )

    # ---------------------------------------------------------------- theme
    def _on_theme_changed(self, _mode: str) -> None:
        apply_button_icon(self._swap_btn, "arrow-left-right", "accent", self._theme, 18)
        apply_button_icon(self._translate_btn, "languages", "on_accent", self._theme, 15)
        apply_button_icon(self._speak_btn, "volume-2", "secondary", self._theme, 15)
        if self._copy_feedback:
            apply_button_icon(self._copy_btn, "check", "success", self._theme, 15)
        else:
            apply_button_icon(self._copy_btn, "copy", "secondary", self._theme, 15)
        if hasattr(self, "_catalog_refresh_btn"):
            apply_button_icon(self._catalog_refresh_btn, "download", "secondary", self._theme, 15)
        for row in self._model_rows.values():
            row.refresh_icon(self._theme)
        for row in getattr(self, "_catalog_rows", {}).values():
            if isinstance(row, _ModelRow):
                row.refresh_icon(self._theme)
