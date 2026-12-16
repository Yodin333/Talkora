"""Design tokens for Personal AI.

Values follow ``docs/DESIGN_SYSTEM.md``. Add new tokens here first, then use
them in ``styles.py`` and widgets — never hard-code theme colors in widgets.
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_THEME = "dark"
THEME_LABELS = {"dark": "Dark", "light": "Light"}

# Spacing / radius scale (pixels) — shared by widgets that set sizes in code.
SPACING = (4, 8, 12, 16, 20, 24, 32, 40)
RADIUS_SM = 8
RADIUS_MD = 12
RADIUS_LG = 16
RADIUS_XL = 20

SIDEBAR_WIDTH = 244
WINDOW_DEFAULT_SIZE = (1180, 760)
WINDOW_MINIMUM_SIZE = (960, 640)


@dataclass(frozen=True)
class Palette:
    """Color tokens for one theme."""

    name: str
    bg_base: str
    bg_elevated: str
    surface: str
    surface_hover: str
    border: str
    border_strong: str
    text_primary: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    accent_soft_hover: str
    accent_blue: str
    blue_soft: str
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    error: str
    error_hover: str
    error_soft: str
    info: str
    info_soft: str
    generating: str
    generating_soft: str
    user_bubble: str
    user_bubble_border: str
    assistant_bubble: str
    assistant_bubble_border: str
    input_bg: str
    scrollbar: str
    scrollbar_hover: str
    on_accent: str = "#FFFFFF"
    on_danger: str = "#201316"


DARK = Palette(
    name="dark",
    bg_base="#0E1014",
    bg_elevated="#151922",
    surface="#1B202B",
    surface_hover="#232938",
    border="#2A3140",
    border_strong="#3A4458",
    text_primary="#F2F4F8",
    text_secondary="#A7B0C0",
    text_muted="#6F7A8C",
    accent="#7C5CFF",
    accent_hover="#9277FF",
    accent_pressed="#6847F5",
    accent_soft="#272044",
    accent_soft_hover="#302856",
    accent_blue="#4F8CFF",
    blue_soft="#18263F",
    success="#34D399",
    success_soft="#123027",
    warning="#FBBF24",
    warning_soft="#33280F",
    error="#F87171",
    error_hover="#FB8A8A",
    error_soft="#361A1C",
    info="#60A5FA",
    info_soft="#15263C",
    generating="#C084FC",
    generating_soft="#2B1D3A",
    user_bubble="#262048",
    user_bubble_border="#3C3270",
    assistant_bubble="#1B202B",
    assistant_bubble_border="#2A3140",
    input_bg="#12151D",
    scrollbar="#2E3647",
    scrollbar_hover="#3D475C",
    on_accent="#FFFFFF",
    on_danger="#201316",
)

LIGHT = Palette(
    name="light",
    bg_base="#F4F6FB",
    bg_elevated="#FFFFFF",
    surface="#FFFFFF",
    surface_hover="#EEF1F8",
    border="#DDE3EE",
    border_strong="#C5CEDF",
    text_primary="#131722",
    text_secondary="#5B6475",
    text_muted="#8A94A6",
    accent="#6847F5",
    accent_hover="#7A5DF7",
    accent_pressed="#5736E0",
    accent_soft="#ECE7FF",
    accent_soft_hover="#E2DAFF",
    accent_blue="#3B7BF6",
    blue_soft="#E4EEFF",
    success="#0F9D70",
    success_soft="#DDF5EC",
    warning="#D97706",
    warning_soft="#FEF3C7",
    error="#DC4C4C",
    error_hover="#C53A3A",
    error_soft="#FDE8E8",
    info="#2F7FE8",
    info_soft="#E1EEFF",
    generating="#8B5CF6",
    generating_soft="#EFE7FF",
    user_bubble="#ECE7FF",
    user_bubble_border="#D6CCFF",
    assistant_bubble="#FFFFFF",
    assistant_bubble_border="#DDE3EE",
    input_bg="#FFFFFF",
    scrollbar="#C9D1E0",
    scrollbar_hover="#AAB5CA",
    on_accent="#FFFFFF",
    on_danger="#FFFFFF",
)

PALETTES: dict[str, Palette] = {"dark": DARK, "light": LIGHT}
