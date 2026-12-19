"""Unified store interface for UI pages.

Provides a common interface that works with both MockStore (tests/preview)
and real SQLite-backed stores (production). UI pages depend on this interface.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Optional, Sequence

from PySide6.QtCore import QObject, Signal


@dataclass
class UIConversation:
    """Conversation data for UI pages (id as string for compatibility)."""
    id: str
    title: str
    updated_at: datetime
    messages: list["UIMessage"]


@dataclass
class UIMessage:
    """Message data for UI pages."""
    id: str | None = None
    role: str = ""
    content: str = ""
    timestamp: datetime | None = None


@dataclass
class UIMemory:
    """Memory data for UI pages."""
    id: str
    content: str
    updated_at: datetime


class StoreInterface(Protocol):
    """Protocol defining the store interface expected by UI pages."""

    conversations_changed: Signal
    memories_changed: Signal
    memory_enabled_changed: Signal

    @property
    def conversations(self) -> Sequence[UIConversation]: ...
    @property
    def memories(self) -> Sequence[UIMemory]: ...
    @property
    def memory_enabled(self) -> bool: ...

    def get_conversation(self, conversation_id: str) -> Optional[UIConversation]: ...
    def create_conversation(self, title: str) -> UIConversation: ...
    def rename_conversation(self, conversation_id: str, title: str) -> bool: ...
    def delete_conversation(self, conversation_id: str) -> bool: ...
    def clear_conversations(self) -> None: ...

    def add_message(self, conversation_id: str, message: UIMessage) -> Optional[UIMessage]: ...
    def update_message(self, conversation_id: str, message: UIMessage) -> bool: ...
    def delete_message(self, conversation_id: str, message_id: str) -> bool: ...

    def add_memory(self, content: str) -> UIMemory: ...
    def update_memory(self, memory_id: str, content: str) -> bool: ...
    def delete_memory(self, memory_id: str) -> bool: ...
    def set_memory_enabled(self, enabled: bool) -> None: ...


# ---------------------------------------------------------------------------
# Adapter for MockStore (tests/preview)
# ---------------------------------------------------------------------------

from .mock_data import MockStore, MockConversation, MockMemory, MockMessage


class MockStoreAdapter(QObject):
    """Adapter that wraps MockStore to match StoreInterface."""

    conversations_changed = Signal()
    memories_changed = Signal()
    memory_enabled_changed = Signal(bool)

    def __init__(self, mock_store: MockStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._store = mock_store
        # Forward signals
        mock_store.conversations_changed.connect(self.conversations_changed.emit)
        mock_store.memories_changed.connect(self.memories_changed.emit)
        mock_store.memory_enabled_changed.connect(self.memory_enabled_changed.emit)

    @property
    def conversations(self) -> Sequence[UIConversation]:
        return [
            UIConversation(
                id=c.id,
                title=c.title,
                updated_at=c.updated_at,
                messages=[
                    UIMessage(role=m.role, content=m.content, timestamp=m.timestamp)
                    for m in c.messages
                ],
            )
            for c in self._store.conversations
        ]

    @property
    def memories(self) -> Sequence[UIMemory]:
        return [
            UIMemory(id=m.id, content=m.content, updated_at=m.updated_at)
            for m in self._store.memories
        ]

    @property
    def memory_enabled(self) -> bool:
        return self._store.memory_enabled

    def get_conversation(self, conversation_id: str) -> Optional[UIConversation]:
        c = self._store.get_conversation(conversation_id)
        if c is None:
            return None
        return UIConversation(
            id=c.id,
            title=c.title,
            updated_at=c.updated_at,
            messages=[
                UIMessage(role=m.role, content=m.content, timestamp=m.timestamp)
                for m in c.messages
            ],
        )

    def create_conversation(self, title: str) -> UIConversation:
        c = self._store.create_conversation(title)
        return UIConversation(
            id=c.id, title=c.title, updated_at=c.updated_at, messages=[]
        )

    def rename_conversation(self, conversation_id: str, title: str) -> bool:
        # MockStore doesn't have rename directly, but we can modify the conversation object
        c = self._store.get_conversation(conversation_id)
        if c is None:
            return False
        c.title = title.strip()
        self._store.notify_conversations_changed()
        return True

    def delete_conversation(self, conversation_id: str) -> bool:
        return self._store.delete_conversation(conversation_id)

    def clear_conversations(self) -> None:
        self._store.clear_conversations()

    def add_memory(self, content: str) -> UIMemory:
        m = self._store.add_memory(content)
        return UIMemory(id=m.id, content=m.content, updated_at=m.updated_at)

    def update_memory(self, memory_id: str, content: str) -> bool:
        return self._store.update_memory(memory_id, content)

    def delete_memory(self, memory_id: str) -> bool:
        return self._store.delete_memory(memory_id)

    def set_memory_enabled(self, enabled: bool) -> None:
        self._store.set_memory_enabled(enabled)

    def add_message(self, conversation_id: str, message: UIMessage) -> Optional[UIMessage]:
        c = self._store.get_conversation(conversation_id)
        if c is None:
            return None
        # MockMessage needs an ID - use a simple counter or UUID
        import uuid
        msg_id = str(uuid.uuid4())[:8]
        mock_msg = MockMessage(
            id=msg_id,
            role=message.role,
            content=message.content,
            timestamp=message.timestamp or datetime.now()
        )
        c.messages.append(mock_msg)
        self._store.notify_conversations_changed()
        return UIMessage(id=msg_id, role=message.role, content=message.content, timestamp=message.timestamp)

    def update_message(self, conversation_id: str, message: UIMessage) -> bool:
        if not message.id:
            return False
        c = self._store.get_conversation(conversation_id)
        if c is None:
            return False
        for m in c.messages:
            if getattr(m, 'id', None) == message.id:
                m.role = message.role
                m.content = message.content
                m.timestamp = message.timestamp or m.timestamp
                self._store.notify_conversations_changed()
                return True
        return False

    def delete_message(self, conversation_id: str, message_id: str) -> bool:
        c = self._store.get_conversation(conversation_id)
        if c is None:
            return False
        for i, m in enumerate(c.messages):
            if getattr(m, 'id', None) == message_id:
                c.messages.pop(i)
                self._store.notify_conversations_changed()
                return True
        return False


# ---------------------------------------------------------------------------
# Adapter for real HistoryStore/MemoryStore (production)
# ---------------------------------------------------------------------------

from app.storage import HistoryStore, MemoryStore, Conversation, Message, Memory


class RealHistoryStoreAdapter(QObject):
    """Adapter that wraps HistoryStore to match the conversations part of StoreInterface."""

    conversations_changed = Signal()

    def __init__(self, history_store: HistoryStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._store = history_store

    @property
    def conversations(self) -> Sequence[UIConversation]:
        convs = self._store.list_conversations()
        result = []
        for c in convs:
            msgs = self._store.get_messages(c.id)
            result.append(UIConversation(
                id=str(c.id),
                title=c.title,
                updated_at=datetime.fromisoformat(c.updated_at.replace('Z', '+00:00')),
                messages=[
                    UIMessage(
                        role=m.role,
                        content=m.content,
                        timestamp=datetime.fromisoformat(m.created_at.replace('Z', '+00:00')),
                    )
                    for m in msgs
                ],
            ))
        return result

    def get_conversation(self, conversation_id: str) -> Optional[UIConversation]:
        try:
            cid = int(conversation_id)
        except ValueError:
            return None
        c = self._store.get_conversation(cid)
        if c is None:
            return None
        msgs = self._store.get_messages(c.id)
        return UIConversation(
            id=str(c.id),
            title=c.title,
            updated_at=datetime.fromisoformat(c.updated_at.replace('Z', '+00:00')),
            messages=[
                UIMessage(
                    role=m.role,
                    content=m.content,
                    timestamp=datetime.fromisoformat(m.created_at.replace('Z', '+00:00')),
                )
                for m in msgs
            ],
        )

    def create_conversation(self, title: str) -> UIConversation:
        c = self._store.create_conversation(title)
        self.conversations_changed.emit()
        return UIConversation(
            id=str(c.id), title=c.title,
            updated_at=datetime.fromisoformat(c.updated_at.replace('Z', '+00:00')),
            messages=[]
        )

    def update_conversation_title(self, conversation_id: int, title: str) -> bool:
        """Update a conversation's title."""
        ok = self._store.update_conversation_title(conversation_id, title)
        if ok:
            self.conversations_changed.emit()
        return ok

    def rename_conversation(self, conversation_id: str, title: str) -> bool:
        try:
            cid = int(conversation_id)
        except ValueError:
            return False
        ok = self._store.update_conversation_title(cid, title.strip())
        if ok:
            self.conversations_changed.emit()
        return ok

    def delete_conversation(self, conversation_id: str) -> bool:
        try:
            cid = int(conversation_id)
        except ValueError:
            return False
        ok = self._store.soft_delete_conversation(cid)
        if ok:
            self.conversations_changed.emit()
        return ok

    def clear_conversations(self) -> None:
        self._store.clear_all_conversations(hard=False)
        self.conversations_changed.emit()

    def add_message(self, conversation_id: str, message: UIMessage) -> Optional[UIMessage]:
        try:
            cid = int(conversation_id)
        except ValueError:
            return None
        modality = getattr(message, 'modality', 'text') or 'text'
        lang = getattr(message, 'language', None)
        meta = getattr(message, 'meta_json', None)
        db_msg = self._store.add_message(cid, message.role, message.content, modality, lang, meta)
        if db_msg is None:
            return None
        self.conversations_changed.emit()
        return UIMessage(
            id=str(db_msg.id),
            role=db_msg.role,
            content=db_msg.content,
            timestamp=datetime.fromisoformat(db_msg.created_at.replace('Z', '+00:00')),
        )

    def update_message(self, conversation_id: str, message: UIMessage) -> bool:
        if not message.id:
            return False
        try:
            mid = int(message.id)
        except ValueError:
            return False
        modality = getattr(message, 'modality', None)
        lang = getattr(message, 'language', None)
        meta = getattr(message, 'meta_json', None)
        ok = self._store.update_message(mid, content=message.content, role=message.role,
                                        modality=modality, language=lang, meta_json=meta)
        if ok:
            self.conversations_changed.emit()
        return ok

    def delete_message(self, conversation_id: str, message_id: str) -> bool:
        try:
            mid = int(message_id)
        except ValueError:
            return False
        ok = self._store.delete_message(mid)
        if ok:
            self.conversations_changed.emit()
        return ok


class RealMemoryStoreAdapter(QObject):
    """Adapter that wraps MemoryStore to match the memories part of StoreInterface."""

    memories_changed = Signal()
    memory_enabled_changed = Signal(bool)

    def __init__(self, memory_store: MemoryStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._store = memory_store

    @property
    def memories(self) -> Sequence[UIMemory]:
        return [
            UIMemory(
                id=str(m.id),
                content=m.content,
                updated_at=datetime.fromisoformat(m.updated_at.replace('Z', '+00:00')),
            )
            for m in self._store.list_memories()
        ]

    @property
    def memory_enabled(self) -> bool:
        return self._store.is_enabled()

    def add_memory(self, content: str) -> UIMemory:
        m = self._store.add_memory(content)
        self.memories_changed.emit()
        return UIMemory(
            id=str(m.id),
            content=m.content,
            updated_at=datetime.fromisoformat(m.updated_at.replace('Z', '+00:00')),
        )

    def update_memory(self, memory_id: str, content: str) -> bool:
        try:
            mid = int(memory_id)
        except ValueError:
            return False
        ok = self._store.update_memory(mid, content)
        if ok:
            self.memories_changed.emit()
        return ok

    def delete_memory(self, memory_id: str) -> bool:
        try:
            mid = int(memory_id)
        except ValueError:
            return False
        ok = self._store.delete_memory(mid)
        if ok:
            self.memories_changed.emit()
        return ok

    def set_memory_enabled(self, enabled: bool) -> None:
        self._store.set_enabled(enabled)
        self.memory_enabled_changed.emit(enabled)


class CombinedStoreAdapter(QObject):
    """Combines HistoryStore and MemoryStore adapters into a single StoreInterface."""

    conversations_changed = Signal()
    memories_changed = Signal()
    memory_enabled_changed = Signal(bool)

    def __init__(
        self,
        history_store: HistoryStore | None = None,
        memory_store: MemoryStore | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._history = RealHistoryStoreAdapter(history_store, self) if history_store else None
        self._memory = RealMemoryStoreAdapter(memory_store, self) if memory_store else None

        if self._history:
            self._history.conversations_changed.connect(self.conversations_changed.emit)
        if self._memory:
            self._memory.memories_changed.connect(self.memories_changed.emit)
            self._memory.memory_enabled_changed.connect(self.memory_enabled_changed.emit)

    @property
    def conversations(self) -> Sequence[UIConversation]:
        return self._history.conversations if self._history else []

    @property
    def memories(self) -> Sequence[UIMemory]:
        return self._memory.memories if self._memory else []

    @property
    def memory_enabled(self) -> bool:
        return self._memory.memory_enabled if self._memory else True

    def get_conversation(self, conversation_id: str) -> Optional[UIConversation]:
        return self._history.get_conversation(conversation_id) if self._history else None

    def create_conversation(self, title: str) -> UIConversation:
        if not self._history:
            raise RuntimeError("History store not available")
        return self._history.create_conversation(title)

    def rename_conversation(self, conversation_id: str, title: str) -> bool:
        return self._history.rename_conversation(conversation_id, title) if self._history else False

    def delete_conversation(self, conversation_id: str) -> bool:
        return self._history.delete_conversation(conversation_id) if self._history else False

    def clear_conversations(self) -> None:
        if self._history:
            self._history.clear_conversations()

    def add_message(self, conversation_id: str, message: UIMessage) -> Optional[UIMessage]:
        return self._history.add_message(conversation_id, message) if self._history else None

    def update_message(self, conversation_id: str, message: UIMessage) -> bool:
        return self._history.update_message(conversation_id, message) if self._history else False

    def delete_message(self, conversation_id: str, message_id: str) -> bool:
        return self._history.delete_message(conversation_id, message_id) if self._history else False

    def add_memory(self, content: str) -> UIMemory:
        if not self._memory:
            raise RuntimeError("Memory store not available")
        return self._memory.add_memory(content)

    def update_memory(self, memory_id: str, content: str) -> bool:
        return self._memory.update_memory(memory_id, content) if self._memory else False

    def delete_memory(self, memory_id: str) -> bool:
        return self._memory.delete_memory(memory_id) if self._memory else False

    def set_memory_enabled(self, enabled: bool) -> None:
        if self._memory:
            self._memory.set_memory_enabled(enabled)