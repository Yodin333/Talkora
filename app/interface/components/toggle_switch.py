"""Animated pill toggle switch (checkable QAbstractButton)."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QWidget

from ..themes.manager import ThemeManager


class ToggleSwitch(QAbstractButton):
    """A 46x26 pill switch with a sliding knob. Checkable by default."""

    def __init__(
        self,
        theme: ThemeManager,
        checked: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(46, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._knob = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        self.toggled.connect(self._animate)
        # Bound method (not a lambda) so Qt auto-disconnects if this switch is deleted.
        theme.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _mode: str) -> None:
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(46, 26)

    def _on_anim_value(self, value) -> None:
        self._knob = float(value)
        self.update()

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._knob)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def set_checked_silently(self, checked: bool) -> None:
        """Update state without animation and without emitting ``toggled``."""
        self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(False)
        self._anim.stop()
        self._knob = 1.0 if checked else 0.0
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        palette = self._theme.palette

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = rect.height() / 2.0

        enabled = self.isEnabled()
        off_color = QColor(palette.surface_hover)
        on_color = QColor(palette.accent)
        if not enabled:
            off_color.setAlpha(140)
            on_color.setAlpha(110)

        # Interpolate track color between off and on.
        t = self._knob
        track = QColor(
            int(off_color.red() + (on_color.red() - off_color.red()) * t),
            int(off_color.green() + (on_color.green() - off_color.green()) * t),
            int(off_color.blue() + (on_color.blue() - off_color.blue()) * t),
            int(off_color.alpha() + (on_color.alpha() - off_color.alpha()) * t),
        )
        painter.setPen(QColor(palette.border_strong))
        painter.setBrush(track)
        painter.drawRoundedRect(rect, radius, radius)

        margin = 3.0
        diameter = rect.height() - margin * 2
        x = margin + (rect.width() - margin * 2 - diameter) * self._knob
        knob_rect = QRectF(x, margin, diameter, diameter)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFFFFF") if enabled else QColor("#E5E7EB"))
        painter.drawEllipse(knob_rect)
        painter.end()
