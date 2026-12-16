"""Theme manager: holds the active palette and applies the QSS stylesheet."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from .styles import build_stylesheet
from .tokens import DEFAULT_THEME, PALETTES, Palette


class ThemeManager(QObject):
    """Single source of truth for the active theme.

    ``theme_changed`` is emitted after the palette changes so custom-painted
    widgets and icons can refresh themselves.
    """

    theme_changed = Signal(str)

    def __init__(self, mode: str = DEFAULT_THEME, parent: QObject | None = None) -> None:
        super().__init__(parent)
        if mode not in PALETTES:
            raise ValueError(f"Unknown theme: {mode!r}")
        self._mode = mode

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def palette(self) -> Palette:
        return PALETTES[self._mode]

    def set_mode(self, mode: str, app=None) -> None:
        """Switch theme and (optionally) apply the new stylesheet to *app*."""
        if mode not in PALETTES:
            raise ValueError(f"Unknown theme: {mode!r}")
        self._mode = mode
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.palette))
        self.theme_changed.emit(mode)

    def apply(self, app, mode: str | None = None) -> None:
        """Apply the theme to a QApplication (optionally switching first)."""
        if mode is not None:
            if mode not in PALETTES:
                raise ValueError(f"Unknown theme: {mode!r}")
            self._mode = mode
        app.setStyleSheet(build_stylesheet(self.palette))
        self.theme_changed.emit(self._mode)

    def toggle(self, app=None) -> str:
        """Switch between dark and light; returns the new mode."""
        new_mode = "light" if self._mode == "dark" else "dark"
        self.set_mode(new_mode, app)
        return new_mode
