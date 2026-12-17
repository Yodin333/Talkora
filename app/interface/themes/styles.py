"""Builds the application QSS stylesheet from a :class:`Palette`.

Widgets pick visual variants with dynamic properties:
  QPushButton  variant = primary | secondary | ghost | danger | icon | nav | chip
  QLabel       chip    = neutral | accent | info | success | warning | error
  QFrame       card    = "true" (surface card) | "flat" (elevated panel)
  QFrame       #StatusPill tone = neutral | accent | info | success | warning | error
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from string import Template

from .tokens import Palette

ICON_DIR = Path(__file__).resolve().parents[3] / "assets" / "icons"

_QSS = Template(
    r"""
/* ---------- Base ---------- */
QWidget {
    color: ${text_primary};
    font-size: 14px;
}
QMainWindow, QDialog {
    background-color: ${bg_base};
}
QToolTip {
    background-color: ${surface};
    color: ${text_primary};
    border: 1px solid ${border};
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 12px;
}

/* ---------- Surfaces ---------- */
#AppRoot {
    background-color: ${bg_base};
}
#PageStack, QStackedWidget {
    background: transparent;
    border: none;
}
#Sidebar {
    background-color: ${bg_elevated};
    border-right: 1px solid ${border};
}
#TopBar {
    background-color: ${bg_base};
    border-bottom: 1px solid ${border};
}
#ScrollContent, #ScrollArea {
    background: transparent;
    border: none;
}
QScrollArea {
    background: transparent;
    border: none;
}

/* ---------- Typography helpers ---------- */
#PageTitle { font-size: 22px; font-weight: 600; color: ${text_primary}; }
#PageSubtitle { font-size: 12px; color: ${text_secondary}; }
#PageSubtitleLarge { font-size: 13px; color: ${text_secondary}; }
#SectionTitle { font-size: 18px; font-weight: 600; color: ${text_primary}; }
#CardTitle { font-size: 15px; font-weight: 600; color: ${text_primary}; }
#RowTitle { font-size: 14px; font-weight: 600; color: ${text_primary}; }
#Muted { color: ${text_secondary}; }
#Caption { font-size: 12px; color: ${text_secondary}; }
#CaptionStrong { font-size: 12px; font-weight: 600; color: ${text_secondary}; }
#NavSection { font-size: 11px; font-weight: 700; color: ${text_muted}; }
#BrandName { font-size: 15px; font-weight: 700; color: ${text_primary}; }
#BrandSub { font-size: 11px; color: ${text_secondary}; }
#MetricValue { font-size: 26px; font-weight: 700; color: ${text_primary}; }
#MetricUnit { font-size: 13px; font-weight: 600; color: ${text_secondary}; }
#StateTitle { font-size: 22px; font-weight: 600; color: ${text_primary}; }
#EmptyTitle { font-size: 18px; font-weight: 600; color: ${text_primary}; }
#EmptyDescription { font-size: 13px; color: ${text_secondary}; }

/* ---------- Cards & panels ---------- */
QFrame[card="true"] {
    background-color: ${surface};
    border: 1px solid ${border};
    border-radius: 16px;
}
QFrame[card="flat"] {
    background-color: ${bg_elevated};
    border: 1px solid ${border};
    border-radius: 14px;
}
QFrame[inset="true"] {
    background-color: ${bg_elevated};
    border: 1px solid ${border};
    border-radius: 12px;
}

/* ---------- Chips (QLabel) ---------- */
QLabel[chip="neutral"] {
    background-color: ${surface};
    color: ${text_secondary};
    border: 1px solid ${border};
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[chip="accent"] {
    background-color: ${accent_soft};
    color: ${accent};
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[chip="info"] {
    background-color: ${info_soft};
    color: ${info};
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[chip="success"] {
    background-color: ${success_soft};
    color: ${success};
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[chip="warning"] {
    background-color: ${warning_soft};
    color: ${warning};
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}
QLabel[chip="error"] {
    background-color: ${error_soft};
    color: ${error};
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

/* ---------- Status pill ---------- */
QFrame#StatusPill {
    border-radius: 13px;
    border: 1px solid transparent;
    background-color: ${surface};
}
QFrame#StatusPill[tone="neutral"] { background-color: ${surface}; border-color: ${border}; }
QFrame#StatusPill[tone="accent"] { background-color: ${accent_soft}; }
QFrame#StatusPill[tone="info"] { background-color: ${info_soft}; }
QFrame#StatusPill[tone="success"] { background-color: ${success_soft}; }
QFrame#StatusPill[tone="warning"] { background-color: ${warning_soft}; }
QFrame#StatusPill[tone="error"] { background-color: ${error_soft}; }
#StatusPillLabel {
    font-size: 12px;
    font-weight: 600;
    color: ${text_primary};
    background: transparent;
}

/* ---------- Buttons ---------- */
QPushButton {
    font-size: 13px;
    font-weight: 600;
    border-radius: 10px;
    padding: 9px 14px;
    outline: none;
}
QPushButton:focus { border: 1px solid ${accent}; }

QPushButton[variant="primary"] {
    background-color: ${accent};
    color: ${on_accent};
    border: 1px solid transparent;
}
QPushButton[variant="primary"]:hover { background-color: ${accent_hover}; }
QPushButton[variant="primary"]:pressed { background-color: ${accent_pressed}; }
QPushButton[variant="primary"]:focus { border: 1px solid ${accent_soft_hover}; }
QPushButton[variant="primary"]:disabled {
    background-color: ${accent_soft};
    color: ${text_muted};
    border-color: transparent;
}

QPushButton[variant="secondary"] {
    background-color: ${surface};
    color: ${text_primary};
    border: 1px solid ${border};
}
QPushButton[variant="secondary"]:hover {
    background-color: ${surface_hover};
    border-color: ${border_strong};
}
QPushButton[variant="secondary"]:pressed { background-color: ${bg_elevated}; }
QPushButton[variant="secondary"]:checked {
    background-color: ${accent_soft};
    color: ${accent};
    border-color: ${accent};
}
QPushButton[variant="secondary"]:disabled {
    color: ${text_muted};
    border-color: ${border};
    background-color: ${bg_elevated};
}

QPushButton[variant="ghost"] {
    background-color: transparent;
    color: ${text_secondary};
    border: 1px solid transparent;
    padding: 8px 10px;
}
QPushButton[variant="ghost"]:hover {
    background-color: ${surface_hover};
    color: ${text_primary};
}
QPushButton[variant="ghost"]:pressed { background-color: ${surface}; }
QPushButton[variant="ghost"]:checked {
    background-color: ${accent_soft};
    color: ${accent};
}
QPushButton[variant="ghost"]:disabled { color: ${text_muted}; background: transparent; }

QPushButton[variant="danger"] {
    background-color: ${error};
    color: ${on_danger};
    border: 1px solid transparent;
}
QPushButton[variant="danger"]:hover { background-color: ${error_hover}; }
QPushButton[variant="danger"]:pressed { background-color: ${error_hover}; }
QPushButton[variant="danger"]:focus { border: 1px solid ${error_soft}; }

QPushButton[variant="icon"] {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 5px;
}
QPushButton[variant="icon"]:hover { background-color: ${surface_hover}; }
QPushButton[variant="icon"]:pressed { background-color: ${bg_elevated}; }
QPushButton[variant="icon"]:focus { border: 1px solid ${accent}; }
QPushButton[variant="icon"]:disabled { background: transparent; }

QPushButton[variant="nav"] {
    background-color: transparent;
    color: ${text_secondary};
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 10px 12px;
    text-align: left;
    font-weight: 500;
    font-size: 14px;
}
QPushButton[variant="nav"]:hover {
    background-color: ${surface_hover};
    color: ${text_primary};
}
QPushButton[variant="nav"]:checked {
    background-color: ${accent_soft};
    color: ${text_primary};
    font-weight: 600;
}
QPushButton[variant="nav"]:focus { border: 1px solid ${accent}; }

QPushButton[variant="subnav"] {
    background-color: transparent;
    color: ${text_secondary};
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 9px 12px;
    text-align: left;
    font-weight: 500;
    font-size: 13px;
}
QPushButton[variant="subnav"]:hover { background-color: ${surface_hover}; color: ${text_primary}; }
QPushButton[variant="subnav"]:checked {
    background-color: ${accent_soft};
    color: ${accent};
    font-weight: 600;
}

QPushButton[variant="chip"] {
    background-color: ${bg_elevated};
    color: ${text_secondary};
    border: 1px solid ${border};
    border-radius: 13px;
    padding: 6px 11px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton[variant="chip"]:hover { background-color: ${surface_hover}; color: ${text_primary}; }
QPushButton[variant="chip"]:checked {
    background-color: ${accent_soft};
    color: ${accent};
    border-color: ${accent};
    font-weight: 600;
}

/* ---------- Chat ---------- */
QFrame#Composer {
    background-color: ${surface};
    border: 1px solid ${border};
    border-radius: 18px;
}
QFrame#Composer[focused="true"] { border: 1px solid ${accent}; }
QTextEdit#ComposerInput {
    background: transparent;
    border: none;
    padding: 4px 2px;
    font-size: 14px;
    color: ${text_primary};
}
QTextEdit#ComposerInput:focus { border: none; }

QFrame#MessageBubble { border-radius: 14px; }
QFrame#MessageBubble[role="user"] {
    background-color: ${user_bubble};
    border: 1px solid ${user_bubble_border};
}
QFrame#MessageBubble[role="assistant"] {
    background-color: ${assistant_bubble};
    border: 1px solid ${assistant_bubble_border};
}
QFrame#MessageBubble QLabel { background: transparent; }
#MessageText { font-size: 14px; color: ${text_primary}; }
#MessageTime { font-size: 11px; color: ${text_secondary}; }

QLabel#Avatar {
    border-radius: 15px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#Avatar[role="assistant"] {
    background-color: ${accent_soft};
    color: ${accent};
    border: 1px solid ${accent_soft_hover};
}
QLabel#Avatar[role="user"] {
    background-color: ${accent};
    color: ${on_accent};
    border: 1px solid ${accent};
}

/* ---------- Voice ---------- */
QLabel#EmptyIcon {
    background-color: ${accent_soft};
    border-radius: 32px;
}
QLabel#VoiceIcon {
    background-color: ${accent_soft};
    border-radius: 22px;
}

/* ---------- Translation ---------- */
QTextEdit#TranslationInput {
    background-color: transparent;
    border: none;
    padding: 2px 0;
    font-size: 15px;
    color: ${text_primary};
}
QTextEdit#TranslationInput:focus,
QTextEdit#TranslationInput:disabled,
QTextEdit#TranslationResult,
QTextEdit#TranslationResult:focus {
    background-color: transparent;
    border: none;
}
QTextEdit#TranslationResult {
    padding: 0;
    font-size: 15px;
    color: ${text_primary};
}
QLabel#TranslationCounter { font-size: 12px; color: ${text_secondary}; }
QLabel#TranslationCounter[over="true"] { color: ${error}; font-weight: 600; }
QLabel#TranslationDirection {
    font-size: 12px;
    font-weight: 600;
    color: ${accent};
}
QLabel[status="loading"] { font-size: 13px; color: ${text_secondary}; }
QLabel[notice="info"] {
    background-color: ${info_soft};
    color: ${info};
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 12px;
}
QLabel[notice="success"] {
    background-color: ${success_soft};
    color: ${success};
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 12px;
}
QLabel[notice="warning"] {
    background-color: ${warning_soft};
    color: ${warning};
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 12px;
}
QLabel[notice="error"] {
    background-color: ${error_soft};
    color: ${error};
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 12px;
}
QProgressBar#TranslationProgress, QProgressBar#ModelProgress {
    background-color: ${surface_hover};
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
    text-align: center;
    color: transparent;
}
QProgressBar#TranslationProgress::chunk, QProgressBar#ModelProgress::chunk {
    background-color: ${accent};
    border-radius: 3px;
}
QLabel#ModelStage { font-size: 12px; color: ${text_secondary}; }

/* ---------- Inputs ---------- */
QLineEdit, QTextEdit, QPlainTextEdit {
    background-color: ${input_bg};
    color: ${text_primary};
    border: 1px solid ${border};
    border-radius: 10px;
    padding: 8px 10px;
    selection-background-color: ${accent};
    selection-color: #FFFFFF;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus { border: 1px solid ${accent}; }
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled { color: ${text_muted}; }

QComboBox {
    background-color: ${input_bg};
    color: ${text_primary};
    border: 1px solid ${border};
    border-radius: 10px;
    padding: 7px 32px 7px 12px;
    min-height: 20px;
    font-size: 13px;
}
QComboBox:hover { border-color: ${border_strong}; }
QComboBox:focus, QComboBox:on { border-color: ${accent}; }
QComboBox:disabled { color: ${text_muted}; background-color: ${bg_elevated}; }
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 28px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url("${icon_chevron}");
    width: 14px;
    height: 14px;
}
QComboBox QAbstractItemView {
    background-color: ${bg_elevated};
    color: ${text_primary};
    border: 1px solid ${border};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: ${accent_soft};
    selection-color: ${text_primary};
}
QComboBox QAbstractItemView::item {
    min-height: 28px;
    padding: 4px 8px;
    border-radius: 6px;
}

QCheckBox { spacing: 8px; color: ${text_primary}; font-size: 13px; }
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid ${border_strong};
    background-color: ${input_bg};
}
QCheckBox::indicator:hover { border-color: ${accent}; }
QCheckBox::indicator:checked {
    background-color: ${accent};
    border-color: ${accent};
    image: url("${icon_check}");
}

QSlider { min-height: 22px; }
QSlider::groove:horizontal {
    height: 6px;
    background-color: ${surface_hover};
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background-color: ${accent};
    border-radius: 3px;
}
QSlider::handle:horizontal {
    width: 16px;
    height: 16px;
    margin: -6px 0;
    border-radius: 9px;
    background-color: #FFFFFF;
    border: 2px solid ${accent};
}
QSlider::handle:horizontal:hover { border-color: ${accent_hover}; }

/* ---------- Scrollbars ---------- */
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px 2px 2px 0;
}
QScrollBar::handle:vertical {
    background-color: ${scrollbar};
    min-height: 32px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover { background-color: ${scrollbar_hover}; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; background: transparent; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0 2px 2px 2px; }
QScrollBar::handle:horizontal { background-color: ${scrollbar}; min-width: 32px; border-radius: 4px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; background: transparent; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ---------- Menu / misc ---------- */
QMenu {
    background-color: ${bg_elevated};
    color: ${text_primary};
    border: 1px solid ${border};
    border-radius: 8px;
    padding: 4px;
}
QMenu::item { padding: 6px 18px; border-radius: 6px; }
QMenu::item:selected { background-color: ${accent_soft}; }
"""
)


def build_stylesheet(palette: Palette) -> str:
    """Return the full QSS for *palette*."""
    values = asdict(palette)
    values["icon_chevron"] = (ICON_DIR / "chevron-down.svg").as_posix()
    values["icon_check"] = (ICON_DIR / "check-white.svg").as_posix()
    return _QSS.substitute(values)
