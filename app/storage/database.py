"""SQLite connection management for Personal AI.

This module provides a PySide6-free database layer with WAL mode, foreign keys,
and schema migrations. All timestamps are stored as ISO-8601 UTC strings.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional

from app.core.config import AppPaths


SCHEMA_VERSION = 2

_SCHEMA_SQL = """
-- conversations table
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT 'New conversation',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_conversations_updated_at
    ON conversations(updated_at DESC) WHERE deleted_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_conversations_deleted_at
    ON conversations(deleted_at);

-- messages table
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    modality TEXT NOT NULL DEFAULT 'text' CHECK(modality IN ('text', 'voice')),
    language TEXT NULL,
    created_at TEXT NOT NULL,
    meta_json TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation_id
    ON messages(conversation_id, id);

-- personal memories table
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- app settings (key-value JSON)
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

-- saved AI API connections (API keys DPAPI-encrypted; never plaintext)
CREATE TABLE IF NOT EXISTS ai_connections (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('online', 'local')),
    provider_id TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    account_id TEXT NOT NULL DEFAULT '',
    encrypted_api_key TEXT NOT NULL DEFAULT '',
    options_json TEXT NOT NULL DEFAULT '{}',
    last_status TEXT NOT NULL DEFAULT '',
    last_status_message TEXT NOT NULL DEFAULT '',
    last_tested_at TEXT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_connections_category
    ON ai_connections(category, updated_at DESC);

-- schema version tracking
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY
);
"""


class DatabaseError(Exception):
    """Raised for database-level errors (connection, schema, constraints)."""
    pass


class Database:
    """Thread-safe SQLite database with WAL mode and connection pooling.

    The database uses a single writer connection (serialized by a lock) and
    allows concurrent reads via the same connection (SQLite WAL supports this).
    All public methods are thread-safe.
    """

    def __init__(self, db_path: Path, *, wal: bool = True, foreign_keys: bool = True) -> None:
        self._db_path = Path(db_path).resolve()
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        self._wal = wal
        self._foreign_keys = foreign_keys

    def connect(self) -> sqlite3.Connection:
        """Open the database connection and configure pragmas."""
        with self._lock:
            if self._conn is not None:
                return self._conn

            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                self._db_path,
                check_same_thread=False,  # We manage threading via our lock
                isolation_level=None,     # Autocommit mode; we control transactions explicitly
            )
            conn.row_factory = sqlite3.Row

            # Configure connection
            if self._wal:
                conn.execute("PRAGMA journal_mode = WAL;")
            if self._foreign_keys:
                conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 5000;")  # 5 s
            conn.execute("PRAGMA synchronous = NORMAL;")

            self._conn = conn
            self._ensure_schema()
            return conn

    def _ensure_schema(self) -> None:
        """Create tables and run migrations if needed."""
        conn = self._conn
        assert conn is not None

        # Run schema creation
        conn.executescript(_SCHEMA_SQL)

        # Check/set schema version
        cur = conn.execute("SELECT version FROM schema_version LIMIT 1")
        row = cur.fetchone()
        if row is None:
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        elif row[0] < SCHEMA_VERSION:
            # Future: run migration steps here
            conn.execute("UPDATE schema_version SET version = ?", (SCHEMA_VERSION,))

    def close(self) -> None:
        """Close the database connection."""
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @contextmanager
    def transaction(self):
        """Context manager for a transaction (commits on success, rolls back on error)."""
        conn = self.connect()
        with self._lock:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        """Execute a single statement within the lock (for writes)."""
        conn = self.connect()
        with self._lock:
            return conn.execute(sql, params)

    def execute_many(self, sql: str, params_list: list[tuple]) -> None:
        """Execute many statements within the lock."""
        conn = self.connect()
        with self._lock:
            conn.executemany(sql, params_list)

    def fetchone(self, sql: str, params: tuple = ()) -> Optional[sqlite3.Row]:
        """Fetch a single row (read-only, no lock needed for WAL readers)."""
        conn = self.connect()
        with self._lock:
            cur = conn.execute(sql, params)
            return cur.fetchone()

    def fetchall(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        """Fetch all rows (read-only)."""
        conn = self.connect()
        with self._lock:
            cur = conn.execute(sql, params)
            return cur.fetchall()

    def scalar(self, sql: str, params: tuple = ()) -> Optional:
        """Fetch a single scalar value."""
        row = self.fetchone(sql, params)
        return row[0] if row is not None else None


def create_database(paths: AppPaths) -> Database:
    """Factory function to create the application database."""
    return Database(paths.database_path)


# --- Test helper ---
def create_test_database(tmp_path: Path) -> Database:
    """Create a database for unit tests (uses a temporary file)."""
    return Database(tmp_path / "test.db")