"""Brand mark: gradient rounded-square with a four-point sparkle."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget

from ..themes.tokens import Palette


def _sparkle_path(cx: float, cy: float, r: float) -> QPainterPath:
    k = 0.16 * r
    path = QPainterPath()
    path.moveTo(cx, cy - r)
    path.quadTo(cx + k, cy - k, cx + r, cy)
    path.quadTo(cx + k, cy + k, cx, cy + r)
    path.quadTo(cx - k, cy + k, cx - r, cy)
    path.quadTo(cx - k, cy - k, cx, cy - r)
    path.closeSubpath()
    return path


def draw_brand(painter: QPainter, rect: QRectF, palette: Palette) -> None:
    """Paint the brand mark inside *rect* (square)."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    radius = rect.width() * 0.30
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor(palette.accent))
    gradient.setColorAt(1.0, QColor(palette.accent_blue))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(rect, radius, radius)

    cx = rect.center().x()
    cy = rect.center().y()
    r = rect.width() * 0.27
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawPath(_sparkle_path(cx, cy, r))

    dot = rect.width() * 0.065
    painter.setBrush(QColor(255, 255, 255, 210))
    painter.drawEllipse(QPointF(cx + r * 0.92, cy - r * 0.92), dot, dot)


def brand_pixmap(size: int, palette: Palette, dpr: float = 2.0) -> QPixmap:
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    draw_brand(painter, QRectF(0, 0, size * dpr, size * dpr), palette)
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def brand_icon(palette: Palette, size: int = 64) -> QIcon:
    return QIcon(brand_pixmap(size, palette))


class BrandMark(QWidget):
    """Small painted brand logo widget."""

    def __init__(self, palette: Palette, size: int = 36, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = palette
        self.setFixedSize(size, size)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        draw_brand(painter, QRectF(self.rect()), self._palette)
        painter.end()
