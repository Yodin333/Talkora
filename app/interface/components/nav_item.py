"""Checkable navigation button used by the sidebar and settings sub-navigation."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QPushButton, QWidget

from ..icons import apply_button_icon
from ..themes.manager import ThemeManager


class NavItem(QPushButton):
    """A checkable text button with an optional leading line icon.

    ``variant`` selects the QSS look: ``"nav"`` for the main sidebar or
    ``"subnav"`` for the compact Settings section list.
    """

    def __init__(
        self,
        theme: ThemeManager,
        label: str,
        icon_name: str | None = None,
        variant: str = "nav",
        icon_size: int = 18,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(label, parent)
        self._theme = theme
        self._icon_name = icon_name
        self._icon_size = icon_size

        self.setProperty("variant", variant)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(40 if variant == "nav" else 36)
        if icon_name:
            self.setIconSize(QSize(icon_size, icon_size))
            self._apply_icon(active=False)

    def icon_name(self) -> str | None:
        return self._icon_name

    def set_active_style(self, active: bool, active_role: str = "accent") -> None:
        """Recolor the icon when the item becomes active/inactive."""
        if not self._icon_name:
            return
        self._apply_icon(active=active, active_role=active_role)

    def _apply_icon(self, active: bool, active_role: str = "accent") -> None:
        if not self._icon_name:
            return
        apply_button_icon(
            self,
            self._icon_name,
            active_role if active else "secondary",
            self._theme,
            self._icon_size,
        )
