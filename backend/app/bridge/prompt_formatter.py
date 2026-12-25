from __future__ import annotations

from collections.abc import Sequence
from typing import Any

ROLE_TAGS = {
    "system": "SYSTEM",
    "developer": "SYSTEM",
    "user": "USER",
    "assistant": "ASSISTANT",
    "tool": "TOOL",
}


def _content_to_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return str(content)


def _normalize(messages: Sequence[Any]) -> list[tuple[str, str]]:
    normalized: list[tuple[str, str]] = []
    for message in messages:
        if isinstance(message, dict):
            role = str(message.get("role", "user"))
            content = _content_to_text(message.get("content"))
        else:
            role = str(getattr(message, "role", "user"))
            content = _content_to_text(getattr(message, "content", ""))
        normalized.append((role, content))
    return normalized


def format_messages(messages: Sequence[Any]) -> str:
    """Serialize OpenAI-style messages into a single DeepSeek web prompt.

    A lone user message is sent as is. Otherwise every message becomes a
    tagged block ([SYSTEM], [USER], [ASSISTANT], ...) separated by blank lines.
    """
    normalized = _normalize(messages)
    non_empty = [(role, content) for role, content in normalized if content.strip()]
    if not non_empty:
        return ""
    if len(non_empty) == 1 and non_empty[0][0] == "user":
        return non_empty[0][1]

    blocks: list[str] = []
    for role, content in normalized:
        if not content.strip():
            continue
        tag = ROLE_TAGS.get(role, role.upper())
        blocks.append(f"[{tag}]\n{content}")
    return "\n\n".join(blocks)


def last_user_message(messages: Sequence[Any]) -> str:
    """Return the content of the last user message (used by stateful mode)."""
    for message in reversed(_normalize(messages)):
        if message[0] == "user":
            return message[1]
    return ""
