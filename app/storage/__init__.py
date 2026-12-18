"""SQLite persistence: conversation history, personal memory, and AI connections."""

from __future__ import annotations

from .connections import AIConnectionStore, SavedConnection, create_connection_store
from .database import Database, DatabaseError, create_database, create_test_database
from .history import Conversation, HistoryStore, Message, create_history_store
from .memory import Memory, MemoryStore, create_memory_store
from .secrets import SecretProtector, SecretStorageError, is_protected_secret, mask_secret

__all__ = [
    "AIConnectionStore",
    "SavedConnection",
    "create_connection_store",
    "Database",
    "DatabaseError",
    "create_database",
    "create_test_database",
    "Conversation",
    "HistoryStore",
    "Message",
    "create_history_store",
    "Memory",
    "MemoryStore",
    "create_memory_store",
    "SecretProtector",
    "SecretStorageError",
    "is_protected_secret",
    "mask_secret",
]