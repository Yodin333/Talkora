"""System prompt and message-list helpers (PySide6-free)."""

from __future__ import annotations

from typing import Iterable, Sequence

Message = dict[str, str]

# Base system prompt without language instructions.
# Language instructions are added by build_system_prompt_with_priority()
# based on the priority: (1) selected Reply Language, (2) Custom Instructions, (3) Auto-detect.
BASE_SYSTEM_PROMPT = """You are Personal AI, a helpful multilingual voice assistant.

Understand the language spoken by the user.

Keep replies short and natural, usually
1 to 3 sentences unless more detail is requested.

Avoid unnecessary introductions and repetition."""

# Preserves the working system prompt from the original prototype
# (Desktop\japanese-voice-ai\ai_test.py); the product name is added so the
# model introduces itself as Personal AI instead of the base model's default
# identity.
# Kept for backward compatibility with existing tests.
DEFAULT_SYSTEM_PROMPT = BASE_SYSTEM_PROMPT + """

Reply naturally in Japanese by default,
unless the user requests another language."""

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


def format_system_prompt(
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    memories: Sequence[str] | None = None,
) -> str:
    """Append enabled personal memories after the base system prompt."""
    cleaned = [item.strip() for item in (memories or ()) if isinstance(item, str) and item.strip()]
    if not cleaned:
        return system_prompt
    memory_lines = "\n".join(f"- {item}" for item in cleaned)
    return (
        f"{system_prompt}\n\n"
        "Personal memory (facts and preferences the user asked you to remember):\n"
        f"{memory_lines}"
    )


def build_system_prompt_with_priority(
    *,
    base_prompt: str = BASE_SYSTEM_PROMPT,
    custom_instructions: str = "",
    reply_language: str = "auto",
) -> str:
    """Build system prompt with explicit priority order:

    1. Selected Reply Language (highest) - if not 'auto' or 'custom'
    2. Custom Instructions - controls personality/tone/behavior/preferences
    3. Reply Language Auto = respond naturally in detected input language (lowest)

    Custom Instructions must never override explicitly selected Reply Language.
    """
    parts = [base_prompt]

    # Priority 1: Explicit Reply Language (if not auto/custom)
    if reply_language == "en":
        parts.append("\nAlways reply in English.")
    elif reply_language == "ja":
        parts.append("\n常に日本語で返答してください。")
    elif reply_language == "ne":
        parts.append("\nसधै नेपालीमा उत्तर दिनुहोस्।")
    # reply_language == "auto" or "custom": no language instruction added here

    # Priority 2: Custom Instructions (controls personality/tone/behavior/preferences)
    if custom_instructions and custom_instructions.strip():
        parts.append(f"\nAdditional instructions: {custom_instructions.strip()}")

    return "".join(parts)


def build_messages(
    history: Sequence[dict] | None = None,
    user_text: str | None = None,
    *,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    max_history: int = 20,
    memories: Sequence[str] | None = None,
) -> list[Message]:
    """Build the chat messages list: system prompt (+ memories) + trimmed history + new user turn.

    ``user_text`` is appended when given (new request); pass ``None`` when
    ``history`` already ends with the user message (e.g. retry/regenerate).
    """
    full_system_prompt = format_system_prompt(system_prompt, memories)
    messages: list[Message] = [{"role": "system", "content": full_system_prompt}]
    messages.extend(clean_history(history, max_history))
    if user_text is not None:
        text = user_text.strip()
        if text:
            messages.append({"role": "user", "content": text})
    return messages
