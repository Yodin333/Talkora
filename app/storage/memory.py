"""Personal memory storage (SQLite-backed).

Provides CRUD operations for personal memories and an enabled toggle.
Memories are independent from conversation history.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence

from .database import Database


@dataclass(frozen=True)
class Memory:
    id: int
    content: str
    created_at: str  # ISO-8601 UTC
    updated_at: str  # ISO-8601 UTC


SETTINGS_KEY_MEMORY_ENABLED = "memory.enabled"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


class MemoryStore:
    """Thread-safe personal memory store backed by SQLite."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------------ memories

    def add_memory(self, content: str) -> Memory:
        """Add a new memory. Returns the created memory."""
        content = content.strip()
        if not content:
            raise ValueError("Memory content cannot be empty")
        now = _utc_now()
        with self._db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO memories (content, created_at, updated_at) VALUES (?, ?, ?)",
                (content, now, now),
            )
            mem_id = cur.lastrowid
        return self.get_memory(mem_id)  # type: ignore[return-value]

    def get_memory(self, memory_id: int) -> Optional[Memory]:
        """Get a memory by ID."""
        row = self._db.fetchone(
            "SELECT id, content, created_at, updated_at FROM memories WHERE id = ?",
            (memory_id,),
        )
        if row is None:
            return None
        return Memory(id=row[0], content=row[1], created_at=row[2], updated_at=row[3])

    def list_memories(self) -> list[Memory]:
        """List all memories ordered by updated_at DESC (most recent first)."""
        rows = self._db.fetchall(
            "SELECT id, content, created_at, updated_at FROM memories ORDER BY updated_at DESC"
        )
        return [Memory(id=r[0], content=r[1], created_at=r[2], updated_at=r[3]) for r in rows]

    def update_memory(self, memory_id: int, content: str) -> bool:
        """Update a memory's content. Returns True if updated."""
        content = content.strip()
        if not content:
            raise ValueError("Memory content cannot be empty")
        now = _utc_now()
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE memories SET content = ?, updated_at = ? WHERE id = ?",
                (content, now, memory_id),
            )
            return cur.rowcount > 0

    def delete_memory(self, memory_id: int) -> bool:
        """Delete a memory. Returns True if deleted."""
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cur.rowcount > 0

    def clear_all_memories(self) -> int:
        """Delete all memories. Returns count deleted."""
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM memories")
            return cur.rowcount

    # ------------------------------------------------------------------------ memory enabled toggle (stored in app_settings)

    def is_enabled(self) -> bool:
        """Check if personal memory is enabled."""
        row = self._db.fetchone(
            "SELECT value_json FROM app_settings WHERE key = ?",
            (SETTINGS_KEY_MEMORY_ENABLED,),
        )
        if row is None:
            return True  # Default: enabled
        try:
            import json
            return bool(json.loads(row[0]))
        except Exception:
            return True

    def set_enabled(self, enabled: bool) -> None:
        """Set the personal memory enabled state."""
        import json
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value_json) VALUES (?, ?)",
                (SETTINGS_KEY_MEMORY_ENABLED, json.dumps(enabled)),
            )

    # ------------------------------------------------------------------------ for prompt injection (Stage 7+)

    def get_all_memories_text(self) -> list[str]:
        """Get all memory contents for system prompt injection (enabled only)."""
        if not self.is_enabled():
            return []
        return [m.content for m in self.list_memories()]


def create_memory_store(db: Database) -> MemoryStore:
    """Factory function."""
    return MemoryStore(db)