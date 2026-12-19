"""In-memory mock data for the Stage 2 UI preview.

Nothing here talks to SQLite, the AI or the voice engine. Stage 6 replaces the
conversation/memory store with real SQLite-backed services; the widgets already
read from this small store-like API so the wiring stays similar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import uuid

from PySide6.QtCore import QObject, Signal

_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


@dataclass
class MockMessage:
    id: str = ""
    role: str = ""  # "user" | "assistant"
    content: str = ""
    timestamp: datetime | None = None


@dataclass
class MockConversation:
    id: str
    title: str
    updated_at: datetime
    messages: list[MockMessage] = field(default_factory=list)


@dataclass
class MockMemory:
    id: str
    content: str
    updated_at: datetime


def format_clock(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def format_when(dt: datetime, now: datetime | None = None) -> str:
    """'Today, 14:32' / 'Yesterday, 20:15' / 'Dec 13, 09:40'."""
    now = now or datetime.now()
    if dt.date() == now.date():
        return f"Today, {dt.strftime('%H:%M')}"
    if dt.date() == (now - timedelta(days=1)).date():
        return f"Yesterday, {dt.strftime('%H:%M')}"
    return f"{_MONTHS[dt.month - 1]} {dt.day}, {dt.strftime('%H:%M')}"


def format_day(dt: datetime, now: datetime | None = None) -> str:
    """'Today' / 'Yesterday' / 'Dec 13'."""
    now = now or datetime.now()
    if dt.date() == now.date():
        return "Today"
    if dt.date() == (now - timedelta(days=1)).date():
        return "Yesterday"
    return f"{_MONTHS[dt.month - 1]} {dt.day}"


def format_full_date(dt: datetime) -> str:
    return f"{_MONTHS[dt.month - 1]} {dt.day}, {dt.year}"


def _build_sample_conversations(now: datetime) -> list[MockConversation]:
    def m(role: str, content: str, minutes_ago: int) -> MockMessage:
        return MockMessage(role=role, content=content, timestamp=now - timedelta(minutes=minutes_ago))

    return [
        MockConversation(
            id="conv-1",
            title="Japanese practice — 自己紹介",
            updated_at=now - timedelta(minutes=18),
            messages=[
                m("user", "こんにちは。今日は日本語で自己紹介の練習をしたいです。", 26),
                m(
                    "assistant",
                    "こんにちは！いいですね。まずは名前と出身、それから好きなことを一つ、短い文で言ってみましょう。",
                    25,
                ),
                m("user", "私の名前はヨディンです。ネパール出身です。音楽を聞くのが好きです。", 21),
                m(
                    "assistant",
                    "とても上手です！自然な自己紹介でした。「私はネパール出身です」はもう完璧です。次に、仕事や勉強についても一言付け加えてみますか？",
                    20,
                ),
                m("user", "はい、お願いします。今はソフトウェアを勉強しています。", 19),
                m(
                    "assistant",
                    "いいですね。「私はソフトウェアを勉強しています」と言えます。自己紹介の例はこちらです：\n\n「私はヨディンです。ネパール出身です。音楽を聞くことと、ソフトウェアの勉強が好きです。よろしくお願いします。」",
                    18,
                ),
            ],
        ),
        MockConversation(
            id="conv-2",
            title="Quick dinner with eggs and rice",
            updated_at=now - timedelta(days=1, hours=2),
            messages=[
                m("user", "Can you suggest a quick dinner with eggs and rice?", 26 * 60 + 10),
                m(
                    "assistant",
                    "Egg fried rice is perfect for that: day-old rice, two eggs, soy sauce, garlic and any vegetables you have. It takes about 10 minutes on high heat.",
                    26 * 60 + 9,
                ),
                m("user", "What if I don't have soy sauce?", 26 * 60 + 7),
                m(
                    "assistant",
                    "Use a pinch of salt plus a splash of vinegar or a little miso mixed with water. It will still taste savoury and balanced.",
                    26 * 60 + 6,
                ),
            ],
        ),
        MockConversation(
            id="conv-3",
            title="नेपाली अभ्यास — दैनिक वाक्य",
            updated_at=now - timedelta(days=2, hours=1),
            messages=[
                m("user", "नमस्ते, मलाई नेपालीमा अभ्यास गर्न मन छ।", 49 * 60 + 12),
                m(
                    "assistant",
                    "नमस्ते! तपाईंको नेपाली राम्रो छ। आज कुन विषयमा कुरा गर्न चाहनुहुन्छ?",
                    49 * 60 + 11,
                ),
                m("user", "आजको मौसम कस्तो छ?", 49 * 60 + 9),
                m(
                    "assistant",
                    "आज मौसम सफा छ र घाम लागेको छ। बाहिर हिँड्नको लागि राम्रो दिन हो।",
                    49 * 60 + 8,
                ),
            ],
        ),
        MockConversation(
            id="conv-4",
            title="Study plan for this week",
            updated_at=now - timedelta(days=4),
            messages=[
                m("user", "Help me plan study time for this week — about one hour a day.", 4 * 24 * 60 + 15),
                m(
                    "assistant",
                    "Try a simple rotation: 25 minutes of Japanese speaking practice, 20 minutes of coding exercises, and 15 minutes reviewing notes. Keep one day as a light review day.",
                    4 * 24 * 60 + 14,
                ),
            ],
        ),
        MockConversation(
            id="conv-5",
            title="Pronunciation tips for つ and す",
            updated_at=now - timedelta(days=6, hours=3),
            messages=[
                m("user", "How do I pronounce つ and す naturally?", 6 * 24 * 60 + 20),
                m(
                    "assistant",
                    "Keep both sounds light and short. For つ, place the tongue near the ridge behind your upper teeth and release gently; for す, the lips stay relaxed and the 'u' is almost whispered.",
                    6 * 24 * 60 + 19,
                ),
            ],
        ),
    ]


def _build_sample_memories(now: datetime) -> list[MockMemory]:
    return [
        MockMemory("mem-1", "Prefers replies in Japanese by default, with short and natural sentences.", now - timedelta(days=2)),
        MockMemory("mem-2", "Is learning Japanese and practices speaking a little every day.", now - timedelta(days=5)),
        MockMemory("mem-3", "Likes quick, simple recipes with eggs and rice.", now - timedelta(days=7)),
        MockMemory("mem-4", "Prefers to be called Yodin.", now - timedelta(days=9)),
    ]


class MockStore(QObject):
    """In-memory store with Qt signals so pages stay in sync during the preview."""

    conversations_changed = Signal()
    memories_changed = Signal()
    memory_enabled_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        now = datetime.now()
        self.conversations: list[MockConversation] = _build_sample_conversations(now)
        self.memories: list[MockMemory] = _build_sample_memories(now)
        self.memory_enabled: bool = True
        self._next_conversation = 100
        self._next_memory = 100

    # ------------------------------------------------------------ conversations
    def get_conversation(self, conversation_id: str) -> MockConversation | None:
        for conversation in self.conversations:
            if conversation.id == conversation_id:
                return conversation
        return None

    def create_conversation(self, title: str) -> MockConversation:
        conversation = MockConversation(
            id=f"conv-{self._next_conversation}",
            title=title,
            updated_at=datetime.now(),
            messages=[],
        )
        self._next_conversation += 1
        self.conversations.insert(0, conversation)
        self.notify_conversations_changed()
        return conversation

    def delete_conversation(self, conversation_id: str) -> bool:
        before = len(self.conversations)
        self.conversations = [c for c in self.conversations if c.id != conversation_id]
        changed = len(self.conversations) != before
        if changed:
            self.notify_conversations_changed()
        return changed

    def clear_conversations(self) -> None:
        if self.conversations:
            self.conversations.clear()
            self.notify_conversations_changed()

    def notify_conversations_changed(self) -> None:
        self.conversations_changed.emit()

    # ----------------------------------------------------------------- memories
    def add_memory(self, content: str) -> MockMemory:
        memory = MockMemory(f"mem-{self._next_memory}", content.strip(), datetime.now())
        self._next_memory += 1
        self.memories.insert(0, memory)
        self.memories_changed.emit()
        return memory

    def update_memory(self, memory_id: str, content: str) -> bool:
        for memory in self.memories:
            if memory.id == memory_id:
                memory.content = content.strip()
                memory.updated_at = datetime.now()
                self.memories_changed.emit()
                return True
        return False

    def delete_memory(self, memory_id: str) -> bool:
        before = len(self.memories)
        self.memories = [m for m in self.memories if m.id != memory_id]
        changed = len(self.memories) != before
        if changed:
            self.memories_changed.emit()
        return changed

    def set_memory_enabled(self, enabled: bool) -> None:
        if self.memory_enabled != enabled:
            self.memory_enabled = enabled
            self.memory_enabled_changed.emit(enabled)

    # ------------------------------------------------------------ messages
    def add_message(self, conversation_id: str, role: str, content: str, modality: str = "text", language: str | None = None, meta_json: str | None = None) -> MockMessage:
        conversation = self.get_conversation(conversation_id)
        if conversation is None:
            return None
        message = MockMessage(
            id=f"msg-{uuid.uuid4().hex[:8]}",
            role=role,
            content=content,
            timestamp=datetime.now(),
        )
        conversation.messages.append(message)
        conversation.updated_at = datetime.now()
        self.notify_conversations_changed()
        return message

    def update_message(self, conversation_id: str, message: MockMessage) -> bool:
        conversation = self.get_conversation(conversation_id)
        if conversation is None or not message.id:
            return False
        for i, m in enumerate(conversation.messages):
            if m.id == message.id:
                conversation.messages[i] = message
                conversation.updated_at = datetime.now()
                self.notify_conversations_changed()
                return True
        return False

    def delete_message(self, conversation_id: str, message_id: str) -> bool:
        conversation = self.get_conversation(conversation_id)
        if conversation is None:
            return False
        before = len(conversation.messages)
        conversation.messages = [m for m in conversation.messages if m.id != message_id]
        if len(conversation.messages) != before:
            conversation.updated_at = datetime.now()
            self.notify_conversations_changed()
            return True
        return False
