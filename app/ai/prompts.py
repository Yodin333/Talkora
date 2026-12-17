"""System prompt and message-list helpers (PySide6-free)."""

from __future__ import annotations

from typing import Iterable, Sequence

Message = dict[str, str]

# Preserves the working system prompt from the original prototype
# (Desktop\japanese-voice-ai\ai_test.py); the product name is added so the
# model introduces itself as Personal AI instead of the base model's default
# identity.
DEFAULT_SYSTEM_PROMPT = """You are Personal AI, a helpful multilingual voice assistant.

Understand the language spoken by the user.

Reply naturally in Japanese by default,
unless the user requests another language.

Keep replies short and natural, usually
1 to 3 sentences unless more detail is requested.

Avoid unnecessary introductions and repetition."""

ALLOWED_ROLES = ("user", "assistant")


def clean_history(history: Iterable[dict] | None, max_messages: int = 20) -> list[Message]:
    """Keep only valid user/assistant turns, trimmed to the most recent ones."""
    if not history:
        return []
    cleaned: list[Message] = []
    for item in history:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in ALLOWED_ROLES or not isinstance(content, str):
            continue
        content = content.strip()
        if not content:
            continue
        cleaned.append({"role": role, "content": content})
    if max_messages > 0 and len(cleaned) > max_messages:
        cleaned = cleaned[-max_messages:]
    return cleaned


def build_messages(
    history: Sequence[dict] | None = None,
    user_text: str | None = None,
    *,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    max_history: int = 20,
) -> list[Message]:
    """Build the chat messages list: system prompt + trimmed history + new user turn.

    ``user_text`` is appended when given (new request); pass ``None`` when
    ``history`` already ends with the user message (e.g. retry/regenerate).
    """
    messages: list[Message] = [{"role": "system", "content": system_prompt}]
    messages.extend(clean_history(history, max_history))
    if user_text is not None:
        text = user_text.strip()
        if text:
            messages.append({"role": "user", "content": text})
    return messages
