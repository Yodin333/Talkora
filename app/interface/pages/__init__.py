"""Top-level pages of the Personal AI desktop interface."""

from .activity_page import ActivityPage
from .chat_page import ChatPage
from .history_page import HistoryPage
from .memory_page import MemoryPage
from .settings_page import SettingsPage
from .voice_page import VoicePage

__all__ = [
    "ActivityPage",
    "ChatPage",
    "HistoryPage",
    "MemoryPage",
    "SettingsPage",
    "VoicePage",
]
