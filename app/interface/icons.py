"""SVG icon helper.

Icons live in ``assets/icons/*.svg`` as 24x24 line icons that use
``currentColor`` for their stroke. This helper substitutes the requested color,
renders at 2x for crisp HiDPI output and caches the result.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .themes.tokens import Palette

ICON_DIR = Path(__file__).resolve().parents[2] / "assets" / "icons"

_ROLE_ATTRS = {
    "primary": "text_primary",
    "secondary": "text_secondary",
    "muted": "text_muted",
    "accent": "accent",
    "success": "success",
    "warning": "warning",
    "error": "error",
    "info": "info",
}

_PIXMAP_CACHE: dict[tuple[str, str, int], QPixmap] = {}


def role_color(role: str, palette: Palette) -> str:
    """Resolve an icon role name (e.g. ``"accent"``) to a hex color."""
    if role == "on_accent":
        return palette.on_accent
    if role == "on_danger":
        return palette.on_danger
    attr = _ROLE_ATTRS.get(role, "text_secondary")
    return getattr(palette, attr)


def render_icon(name: str, color: str, size: int = 20) -> QPixmap:
    """Render icon *name* with *color* at *size* logical pixels (2x density)."""
    key = (name, color, size)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached

    path = ICON_DIR / f"{name}.svg"
    if not path.is_file():
        raise FileNotFoundError(f"Icon not found: {path}")
    svg = path.read_text(encoding="utf-8").replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    if not renderer.isValid():
        raise ValueError(f"Invalid SVG icon: {path}")

    dpr = 2.0
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    _PIXMAP_CACHE[key] = pixmap
    return pixmap


def make_icon(name: str, color: str, size: int = 20) -> QIcon:
    """Build a QIcon from an SVG icon name and hex color."""
    return QIcon(render_icon(name, color, size))


def apply_button_icon(button, name: str, role: str, theme, size: int = 18) -> None:
    """Set an icon on a button and remember how to refresh it on theme change."""
    button.setProperty("_icon_name", name)
    button.setProperty("_icon_role", role)
    button.setProperty("_icon_px", size)
    button.setIcon(make_icon(name, role_color(role, theme.palette), size))
    button.setIconSize(QSize(size, size))


def refresh_button_icons(root, theme) -> None:
    """Re-color every button icon below *root* for the active theme."""
    from PySide6.QtWidgets import QAbstractButton

    for button in root.findChildren(QAbstractButton):
        name = button.property("_icon_name")
        if not name:
            continue
        role = str(button.property("_icon_role") or "secondary")
        size = int(button.property("_icon_px") or 18)
        button.setIcon(make_icon(name, role_color(role, theme.palette), size))
        button.setIconSize(QSize(size, size))
