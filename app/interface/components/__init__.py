"""Reusable UI widgets for the Personal AI desktop interface."""

from .brand_mark import BrandMark, brand_icon
from .chat_composer import ChatComposer
from .confirm_dialog import ConfirmDialog
from .empty_state import EmptyState
from .input_dialog import TextInputDialog
from .message_bubble import MessageBubble
from .nav_item import NavItem
from .sidebar import Sidebar
from .status_pill import StatusPill
from .toggle_switch import ToggleSwitch
from .top_bar import TopBar
from .waveform import STATE_ORDER, VOICE_STATES, Waveform

__all__ = [
    "BrandMark",
    "ChatComposer",
    "ConfirmDialog",
    "EmptyState",
    "MessageBubble",
    "NavItem",
    "STATE_ORDER",
    "Sidebar",
    "StatusPill",
    "TextInputDialog",
    "ToggleSwitch",
    "TopBar",
    "VOICE_STATES",
    "Waveform",
    "brand_icon",
]
