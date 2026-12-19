"""Conversation history storage (SQLite-backed).

Provides CRUD operations for conversations and messages, search, and ordering.
All timestamps are ISO-8601 UTC strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Sequence

from .database import Database, DatabaseError


@dataclass(frozen=True)
class Conversation:
    id: int
    title: str
    created_at: str  # ISO-8601 UTC
    updated_at: str  # ISO-8601 UTC
    deleted_at: Optional[str] = None

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None


@dataclass(frozen=True)
class Message:
    id: int
    conversation_id: int
    role: str  # 'user' | 'assistant' | 'system'
    content: str
    modality: str  # 'text' | 'voice'
    language: Optional[str]
    created_at: str  # ISO-8601 UTC
    meta_json: Optional[str]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


class HistoryStore:
    """Thread-safe conversation history store backed by SQLite."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ------------------------------------------------------------------------ conversations

    def create_conversation(self, title: str = "New conversation") -> Conversation:
        """Create a new conversation and return it."""
        now = _utc_now()
        with self._db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO conversations (title, created_at, updated_at) VALUES (?, ?, ?)",
                (title, now, now),
            )
            conv_id = cur.lastrowid
        return self.get_conversation(conv_id)  # type: ignore[return-value]

    def get_conversation(self, conversation_id: int) -> Optional[Conversation]:
        """Get a conversation by ID (including soft-deleted)."""
        row = self._db.fetchone(
            "SELECT id, title, created_at, updated_at, deleted_at FROM conversations WHERE id = ?",
            (conversation_id,),
        )
        if row is None:
            return None
        return Conversation(
            id=row[0], title=row[1], created_at=row[2], updated_at=row[3], deleted_at=row[4]
        )

    def list_conversations(self, *, include_deleted: bool = False) -> list[Conversation]:
        """List conversations ordered by updated_at DESC (most recent first)."""
        sql = (
            "SELECT id, title, created_at, updated_at, deleted_at FROM conversations "
            + ("" if include_deleted else "WHERE deleted_at IS NULL ")
            + "ORDER BY updated_at DESC"
        )
        rows = self._db.fetchall(sql)
        return [
            Conversation(id=r[0], title=r[1], created_at=r[2], updated_at=r[3], deleted_at=r[4])
            for r in rows
        ]

    def update_conversation_title(self, conversation_id: int, title: str) -> bool:
        """Rename a conversation. Returns True if updated."""
        now = _utc_now()
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",
                (title.strip(), now, conversation_id),
            )
            return cur.rowcount > 0

    def soft_delete_conversation(self, conversation_id: int) -> bool:
        """Soft-delete a conversation (sets deleted_at). Returns True if deleted."""
        now = _utc_now()
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE conversations SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",
                (now, now, conversation_id),
            )
            return cur.rowcount > 0

    def restore_conversation(self, conversation_id: int) -> bool:
        """Restore a soft-deleted conversation. Returns True if restored."""
        now = _utc_now()
        with self._db.transaction() as conn:
            cur = conn.execute(
                "UPDATE conversations SET deleted_at = NULL, updated_at = ? WHERE id = ? AND deleted_at IS NOT NULL",
                (now, conversation_id),
            )
            return cur.rowcount > 0

    def hard_delete_conversation(self, conversation_id: int) -> bool:
        """Permanently delete a conversation and its messages. Returns True if deleted."""
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            return cur.rowcount > 0  # CASCADE deletes messages

    def clear_all_conversations(self, *, hard: bool = False) -> int:
        """Clear all conversations. Returns count deleted."""
        with self._db.transaction() as conn:
            if hard:
                cur = conn.execute("DELETE FROM conversations")
            else:
                now = _utc_now()
                cur = conn.execute(
                    "UPDATE conversations SET deleted_at = ?, updated_at = ? WHERE deleted_at IS NULL",
                    (now, now),
                )
            return cur.rowcount

    # ------------------------------------------------------------------------ messages

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        modality: str = "text",
        language: Optional[str] = None,
        meta_json: Optional[str] = None,
    ) -> Message:
        """Add a message to a conversation. Returns the created message."""
        if role not in ("user", "assistant", "system"):
            raise ValueError(f"Invalid role: {role!r}")
        if modality not in ("text", "voice"):
            raise ValueError(f"Invalid modality: {modality!r}")

        now = _utc_now()
        with self._db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (conversation_id, role, content, modality, language, created_at, meta_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, role, content, modality, language, now, meta_json),
            )
            msg_id = cur.lastrowid
            # Update conversation's updated_at
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ? AND deleted_at IS NULL",
                (now, conversation_id),
            )
        return self.get_message(msg_id)  # type: ignore[return-value]

    def get_message(self, message_id: int) -> Optional[Message]:
        """Get a message by ID."""
        row = self._db.fetchone(
            "SELECT id, conversation_id, role, content, modality, language, created_at, meta_json "
            "FROM messages WHERE id = ?",
            (message_id,),
        )
        if row is None:
            return None
        return Message(
            id=row[0], conversation_id=row[1], role=row[2], content=row[3],
            modality=row[4], language=row[5], created_at=row[6], meta_json=row[7]
        )

    def get_messages(self, conversation_id: int) -> list[Message]:
        """Get all messages for a conversation ordered by id ASC (chronological)."""
        rows = self._db.fetchall(
            "SELECT id, conversation_id, role, content, modality, language, created_at, meta_json "
            "FROM messages WHERE conversation_id = ? ORDER BY id ASC",
            (conversation_id,),
        )
        return [
            Message(
                id=r[0], conversation_id=r[1], role=r[2], content=r[3],
                modality=r[4], language=r[5], created_at=r[6], meta_json=r[7]
            )
            for r in rows
        ]

    def get_recent_messages(
        self, conversation_id: int, limit: int = 20
    ) -> list[Message]:
        """Get the most recent N messages for a conversation (for context window)."""
        rows = self._db.fetchall(
            "SELECT id, conversation_id, role, content, modality, language, created_at, meta_json "
            "FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?",
            (conversation_id, limit),
        )
        msgs = [
            Message(
                id=r[0], conversation_id=r[1], role=r[2], content=r[3],
                modality=r[4], language=r[5], created_at=r[6], meta_json=r[7]
            )
            for r in rows
        ]
        msgs.reverse()  # Return chronological
        return msgs

    def delete_message(self, message_id: int) -> bool:
        """Delete a single message. Returns True if deleted."""
        with self._db.transaction() as conn:
            cur = conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))
            return cur.rowcount > 0

    def update_message(
        self,
        message_id: int,
        *,
        content: Optional[str] = None,
        role: Optional[str] = None,
        modality: Optional[str] = None,
        language: Optional[str] = None,
        meta_json: Optional[str] = None,
    ) -> bool:
        """Update a message's fields. Only provided fields are changed. Returns True if updated."""
        updates = []
        params = []
        if content is not None:
            updates.append("content = ?")
            params.append(content)
        if role is not None:
            if role not in ("user", "assistant", "system"):
                raise ValueError(f"Invalid role: {role!r}")
            updates.append("role = ?")
            params.append(role)
        if modality is not None:
            if modality not in ("text", "voice"):
                raise ValueError(f"Invalid modality: {modality!r}")
            updates.append("modality = ?")
            params.append(modality)
        if language is not None:
            updates.append("language = ?")
            params.append(language)
        if meta_json is not None:
            updates.append("meta_json = ?")
            params.append(meta_json)
        if not updates:
            return False
        params.append(message_id)
        with self._db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE messages SET {', '.join(updates)} WHERE id = ?",
                params,
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------------ search

    def search_conversations(
        self, query: str, *, include_deleted: bool = False, limit: int = 50
    ) -> list[Conversation]:
        """Search conversations by title or message content (LIKE)."""
        like = f"%{query}%"
        sql = (
            "SELECT DISTINCT c.id, c.title, c.created_at, c.updated_at, c.deleted_at "
            "FROM conversations c "
            "LEFT JOIN messages m ON m.conversation_id = c.id "
            "WHERE (c.title LIKE ? OR m.content LIKE ?) "
            + ("" if include_deleted else "AND c.deleted_at IS NULL ")
            + "ORDER BY c.updated_at DESC LIMIT ?"
        )
        rows = self._db.fetchall(sql, (like, like, limit))
        return [
            Conversation(id=r[0], title=r[1], created_at=r[2], updated_at=r[3], deleted_at=r[4])
            for r in rows
        ]

    # ------------------------------------------------------------------------ provider format (for Assistant)

    def get_history_for_provider(self, conversation_id: int, max_messages: int = 20) -> list[dict]:
        """Get conversation history in provider format (role/content dicts)."""
        messages = self.get_recent_messages(conversation_id, max_messages)
        return [
            {"role": m.role, "content": m.content}
            for m in messages
            if m.role in ("user", "assistant") and m.content.strip()
        ]

    def get_all_history_for_provider(self, max_messages: int = 20) -> list[dict]:
        """Get the most recent conversation's history for provider (fallback)."""
        convs = self.list_conversations()
        if not convs:
            return []
        return self.get_history_for_provider(convs[0].id, max_messages)


def create_history_store(db: Database) -> HistoryStore:
    """Factory function."""
    return HistoryStore(db)