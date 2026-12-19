"""Activity page: live response timings, service status and recent errors.

Values come from real ``TimingEvent``/``ErrorOccurred`` engine events via
``EngineBridge``. Before the first turn the metric cards show ``—``; nothing is
synthetic or demo data.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime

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

from app.core.events import TimingEvent

from ..components.status_pill import StatusPill
from ..themes.manager import ThemeManager

_METRICS: tuple[tuple[str, str, str, str], ...] = (
    ("first_audio", "Time to first audio", "s", "Request start → first playback"),
    ("stt", "Speech-to-text", "s", "End of speech → transcript"),
    ("first_token", "AI first token", "s", "Request start → first text token"),
    ("text_complete", "Text complete", "s", "Request start → final text"),
    ("total", "Total response", "s", "Request start → playback finished"),
    ("ram", "Memory usage", "MB", "Process working set for this turn"),
    ("cpu", "CPU load", "%", "Average percent of one core"),
)

_STATUS_ROWS: tuple[tuple[str, str, str], ...] = (
    ("ai", "Response service", "Saved connection"),
    ("stt", "Speech-to-text", "Local model"),
    ("tts", "Speech output", "Configured voice"),
    ("wake", "Wake word", "Local activation"),
    ("translation", "Offline models", "Installed directions"),
)


class ActivityPage(QWidget):
    """Read-only live view of engine health; it never calls audio/AI services."""

    def __init__(
        self,
        theme: ThemeManager,
        parent: QWidget | None = None,
        *,
        bridge=None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._bridge = bridge
        self._metric_values: dict[str, QLabel] = {}
        self._status_details: dict[str, QLabel] = {}
        self._status_pills: dict[str, StatusPill] = {}
        self._errors: "deque[tuple[str, str]]" = deque(maxlen=4)
        self._build_ui()
        self.refresh_status()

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

        notice = QHBoxLayout()
        notice.setSpacing(8)
        live_pill = StatusPill(self._theme, "Live", "success", column)
        notice.addWidget(live_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        notice_text = QLabel(
            "Measured from response events in this session. No values are shown until a turn completes.",
            column,
        )
        notice_text.setObjectName("Caption")
        notice_text.setWordWrap(True)
        notice.addWidget(notice_text, 1)
        layout.addLayout(notice)

        # Metric cards grid (hidden entirely when performance.show_timings is off).
        self._metrics_host = QWidget(column)
        grid = QGridLayout(self._metrics_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for index, (key, label, unit, hint) in enumerate(_METRICS):
            card, value_label = self._metric_card(column, label, unit, hint)
            self._metric_values[key] = value_label
            grid.addWidget(card, index // 3, index % 3)
        for column_index in range(3):
            grid.setColumnStretch(column_index, 1)
        layout.addWidget(self._metrics_host)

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
        status_caption = QLabel("Current configuration; no credentials or endpoints are shown.", status_card)
        status_caption.setObjectName("Caption")
        status_caption.setWordWrap(True)
        status_layout.addWidget(status_caption)

        for key, name, detail in _STATUS_ROWS:
            row, detail_label, pill = self._status_row(status_card, name, detail)
            self._status_details[key] = detail_label
            self._status_pills[key] = pill
            status_layout.addWidget(row)
        lower.addWidget(status_card, 3)

        errors_card = QFrame(column)
        errors_card.setProperty("card", "true")
        errors_layout = QVBoxLayout(errors_card)
        errors_layout.setContentsMargins(18, 16, 18, 16)
        errors_layout.setSpacing(8)
        errors_title = QLabel("Recent errors", errors_card)
        errors_title.setObjectName("CardTitle")
        errors_layout.addWidget(errors_title)
        errors_layout.addSpacing(4)
        self._error_pill = StatusPill(self._theme, "All clear", "success", errors_card)
        errors_layout.addWidget(self._error_pill, 0, Qt.AlignmentFlag.AlignLeft)

        self._errors_host = QWidget(errors_card)
        errors_body = QVBoxLayout(self._errors_host)
        errors_body.setContentsMargins(0, 0, 0, 0)
        errors_body.setSpacing(5)
        errors_layout.addWidget(self._errors_host, 1)
        self._render_errors()
        errors_hint = QLabel(
            "Microphone, network, provider and speech errors appear here with timestamps.",
            errors_card,
        )
        errors_hint.setObjectName("Caption")
        errors_hint.setWordWrap(True)
        errors_layout.addWidget(errors_hint)
        lower.addWidget(errors_card, 2)

        layout.addLayout(lower)
        layout.addStretch(1)

        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll)

    # -------------------------------------------------------------- builders
    def _metric_card(
        self, parent: QWidget, label: str, unit: str, hint: str
    ) -> tuple[QFrame, QLabel]:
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
        value_label = QLabel("—", card)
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
        return card, value_label

    def _status_row(
        self, parent: QWidget, name: str, detail: str
    ) -> tuple[QFrame, QLabel, StatusPill]:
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

        pill = StatusPill(self._theme, "—", "neutral", row)
        layout.addWidget(pill, 0, Qt.AlignmentFlag.AlignVCenter)
        return row, detail_label, pill

    # -------------------------------------------------------------- live data
    def on_timing_event(self, event: TimingEvent) -> None:
        """Update metric cards from one completed engine turn."""
        values: dict[str, float | None] = {
            "first_audio": event.first_audio_s,
            "stt": event.stt_s,
            "first_token": event.first_token_s,
            "text_complete": event.text_complete_s,
            "total": event.total_s,
            "ram": event.ram_mb,
            "cpu": event.cpu_percent,
        }
        for key, label in self._metric_values.items():
            value = values.get(key)
            if value is None:
                label.setText("—")
            elif key == "ram" or key == "cpu":
                label.setText(f"{value:.0f}")
            else:
                label.setText(f"{value:.2f}")

    def on_error(self, message: str) -> None:
        """Add a safe, user-facing error message to the recent list."""
        clean = " ".join(str(message).split())
        if not clean:
            return
        if len(clean) > 180:
            clean = clean[:177] + "..."
        self._errors.appendleft((datetime.now().strftime("%H:%M:%S"), clean))
        self._error_pill.set_status(f"{len(self._errors)} recent", "warning")
        self._render_errors()

    def set_timings_visible(self, visible: bool) -> None:
        self._metrics_host.setVisible(bool(visible))

    def refresh_status(self) -> None:
        """Refresh generic service status from the bridge (never raises)."""
        snapshot: dict = {}
        if self._bridge is not None:
            try:
                snapshot = dict(self._bridge.engine_status_snapshot())
            except Exception:
                snapshot = {}

        ai_label = str(snapshot.get("ai_label") or "Unconfigured")
        ai_provider = str(snapshot.get("ai_provider") or "")
        ai_model = str(snapshot.get("ai_model") or "")
        ai_ready = bool(snapshot.get("ai_ready", False))
        stt_model = str(snapshot.get("stt_model") or "base")
        voice = str(snapshot.get("tts_voice") or "—")
        try:
            speed = float(snapshot.get("tts_speed", 1.0))
        except (TypeError, ValueError):
            speed = 1.0
        wake_on = bool(snapshot.get("wake_enabled", False))
        installed = int(snapshot.get("translation_installed", 0) or 0)

        # Build AI detail with provider/model
        ai_detail = ai_label
        if ai_provider or ai_model:
            parts = []
            if ai_provider:
                parts.append(ai_provider)
            if ai_model:
                parts.append(ai_model)
            ai_detail = " · ".join(parts)

        statuses: dict[str, tuple[str, str, str]] = {
            "ai": (
                ai_detail,
                "Ready" if ai_ready else "Not configured",
                "success" if ai_ready else "warning",
            ),
            "stt": (f"Local model · {stt_model}", "Configured", "success"),
            "tts": (f"{voice} · {speed:g}x", "Configured", "success"),
            "wake": (
                "Local activation",
                "Enabled" if wake_on else "Disabled",
                "success" if wake_on else "neutral",
            ),
            "translation": (
                f"{installed} installed direction{'s' if installed != 1 else ''}",
                "Ready" if installed else "Models missing",
                "success" if installed else "warning",
            ),
        }
        for key, (detail, badge, tone) in statuses.items():
            detail_label = self._status_details.get(key)
            pill = self._status_pills.get(key)
            if detail_label is not None:
                detail_label.setText(detail)
            if pill is not None:
                pill.set_status(badge, tone)

    def _render_errors(self) -> None:
        layout = self._errors_host.layout()
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not self._errors:
            self._error_pill.set_status("All clear", "success")
            placeholder = QLabel("No errors recorded in this session.", self._errors_host)
            placeholder.setObjectName("RowTitle")
            placeholder.setWordWrap(True)
            layout.addWidget(placeholder)
            return
        for stamp, message in self._errors:
            label = QLabel(f"{stamp}  {message}", self._errors_host)
            label.setObjectName("Caption")
            label.setWordWrap(True)
            layout.addWidget(label)
