"""Activity page: sample response timings, model status and recent errors.

All numbers here are clearly labelled sample/demo values for the Stage 2 UI.
Real measurements are added with the pipeline (Stage 4) and profiling (Stage 8).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..components.status_pill import StatusPill
from ..themes.manager import ThemeManager

_SAMPLE_METRICS: tuple[tuple[str, str, str, str], ...] = (
    ("Time to first spoken response", "1.65", "s", "End of speech → first audio out"),
    ("Speech-to-text", "0.86", "s", "Faster-Whisper base · CPU int8"),
    ("AI first token", "0.31", "s", "Groq · openai/gpt-oss-20b"),
    ("Kokoro first audio", "0.48", "s", "Sentence-level TTS"),
    ("Total response", "2.42", "s", "End of speech → playback finished"),
    ("Memory usage", "612", "MB", "App + models, sample value"),
)

_MODEL_STATUS: tuple[tuple[str, str, str, str], ...] = (
    ("Silero VAD", "Speech detection · local", "Ready", "success"),
    ("Faster-Whisper base", "Speech-to-text · CPU int8", "Ready", "success"),
    ("Kokoro worker", "Text-to-speech · jf_alpha", "Assigned to Stage 3", "accent"),
    ("Groq · gpt-oss-20b", "AI responses · streaming", "Needs API key + Stage 3", "warning"),
)


class ActivityPage(QWidget):
    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setObjectName("ScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)

        content = QWidget(scroll)
        content.setObjectName("ScrollContent")
        outer = QHBoxLayout(content)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        column = QWidget(content)
        column.setObjectName("ChatColumn")
        column.setMaximumWidth(980)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(28, 18, 28, 20)
        layout.setSpacing(14)

        # Demo notice row
        notice = QHBoxLayout()
        notice.setSpacing(8)
        demo_pill = StatusPill(self._theme, "Demo data", "accent", column)
        notice.addWidget(demo_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        notice_text = QLabel(
            "Sample timings for the UI preview. Live measurements arrive with the voice pipeline (Stages 4 & 8).",
            column,
        )
        notice_text.setObjectName("Caption")
        notice_text.setWordWrap(True)
        notice.addWidget(notice_text, 1)
        layout.addLayout(notice)

        # Metric cards grid
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for index, (label, value, unit, hint) in enumerate(_SAMPLE_METRICS):
            grid.addWidget(self._metric_card(column, label, value, unit, hint), index // 3, index % 3)
        for column_index in range(3):
            grid.setColumnStretch(column_index, 1)
        layout.addLayout(grid)

        # Lower cards (model status + recent errors)
        lower = QHBoxLayout()
        lower.setSpacing(12)

        status_card = QFrame(column)
        status_card.setProperty("card", "true")
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(18, 16, 18, 14)
        status_layout.setSpacing(10)
        status_title = QLabel("Model & service status", status_card)
        status_title.setObjectName("CardTitle")
        status_layout.addWidget(status_title)
        status_caption = QLabel("Preview of the components documented in ARCHITECTURE.md.", status_card)
        status_caption.setObjectName("Caption")
        status_caption.setWordWrap(True)
        status_layout.addWidget(status_caption)

        for name, detail, badge, tone in _MODEL_STATUS:
            status_layout.addWidget(self._status_row(status_card, name, detail, badge, tone))
        lower.addWidget(status_card, 3)

        errors_card = QFrame(column)
        errors_card.setProperty("card", "true")
        errors_layout = QVBoxLayout(errors_card)
        errors_layout.setContentsMargins(18, 16, 18, 16)
        errors_layout.setSpacing(8)
        errors_title = QLabel("Recent errors", errors_card)
        errors_title.setObjectName("CardTitle")
        errors_layout.addWidget(errors_title)
        errors_layout.addSpacing(6)
        errors_layout.addWidget(StatusPill(self._theme, "All clear", "success", errors_card), 0, Qt.AlignmentFlag.AlignLeft)
        no_errors = QLabel("No errors recorded in this preview session.", errors_card)
        no_errors.setObjectName("RowTitle")
        no_errors.setWordWrap(True)
        errors_layout.addWidget(no_errors)
        errors_hint = QLabel(
            "Microphone, network, API and TTS errors will appear here with timestamps and a short description once the engine is connected.",
            errors_card,
        )
        errors_hint.setObjectName("Caption")
        errors_hint.setWordWrap(True)
        errors_layout.addWidget(errors_hint)
        errors_layout.addStretch(1)
        lower.addWidget(errors_card, 2)

        layout.addLayout(lower)
        layout.addStretch(1)

        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll)

    # -------------------------------------------------------------- builders
    def _metric_card(self, parent: QWidget, label: str, value: str, unit: str, hint: str) -> QFrame:
        card = QFrame(parent)
        card.setProperty("card", "true")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)

        title = QLabel(label, card)
        title.setObjectName("CaptionStrong")
        layout.addWidget(title)

        value_row = QHBoxLayout()
        value_row.setContentsMargins(0, 0, 0, 0)
        value_row.setSpacing(5)
        value_label = QLabel(value, card)
        value_label.setObjectName("MetricValue")
        unit_label = QLabel(unit, card)
        unit_label.setObjectName("MetricUnit")
        value_row.addWidget(value_label, 0, Qt.AlignmentFlag.AlignBaseline)
        value_row.addWidget(unit_label, 0, Qt.AlignmentFlag.AlignBaseline)
        value_row.addStretch(1)
        layout.addLayout(value_row)

        hint_label = QLabel(hint, card)
        hint_label.setObjectName("Caption")
        hint_label.setWordWrap(True)
        layout.addWidget(hint_label)
        return card

    def _status_row(self, parent: QWidget, name: str, detail: str, badge: str, tone: str) -> QFrame:
        row = QFrame(parent)
        row.setProperty("inset", "true")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 9, 10, 9)
        layout.setSpacing(10)

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        name_label = QLabel(name, row)
        name_label.setObjectName("RowTitle")
        texts.addWidget(name_label)
        detail_label = QLabel(detail, row)
        detail_label.setObjectName("Caption")
        texts.addWidget(detail_label)
        layout.addLayout(texts, 1)

        layout.addWidget(StatusPill(self._theme, badge, tone, row), 0, Qt.AlignmentFlag.AlignVCenter)
        return row
