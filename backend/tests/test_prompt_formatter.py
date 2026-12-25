from __future__ import annotations

from app.bridge.prompt_formatter import format_messages, last_user_message
from app.schemas.openai import ChatMessage


def test_single_user_message_sent_as_is() -> None:
    messages = [{"role": "user", "content": "Привет, DeepSeek!"}]
    assert format_messages(messages) == "Привет, DeepSeek!"


def test_single_user_message_with_whitespace_siblings() -> None:
    messages = [{"role": "system", "content": "   "}, {"role": "user", "content": "Только вопрос"}]
    assert format_messages(messages) == "Только вопрос"


def test_system_and_user_are_tagged() -> None:
    messages = [
        {"role": "system", "content": "Отвечай кратко."},
        {"role": "user", "content": "Сколько будет 2+2?"},
    ]
    expected = "[SYSTEM]\nОтвечай кратко.\n\n[USER]\nСколько будет 2+2?"
    assert format_messages(messages) == expected


def test_full_history_tags_in_order() -> None:
    messages = [
        {"role": "system", "content": "Система"},
        {"role": "user", "content": "Первый вопрос"},
        {"role": "assistant", "content": "Первый ответ"},
        {"role": "user", "content": "Второй вопрос"},
    ]
    result = format_messages(messages)
    assert result == (
        "[SYSTEM]\nСистема\n\n"
        "[USER]\nПервый вопрос\n\n"
        "[ASSISTANT]\nПервый ответ\n\n"
        "[USER]\nВторой вопрос"
    )


def test_pydantic_messages_and_content_parts() -> None:
    messages = [
        ChatMessage(role="system", content="Ты помощник"),
        ChatMessage(role="user", content=[{"type": "text", "text": "Часть 1"}, {"type": "text", "text": "Часть 2"}]),
    ]
    result = format_messages(messages)
    assert "[SYSTEM]\nТы помощник" in result
    assert "[USER]\nЧасть 1\nЧасть 2" in result


def test_last_user_message() -> None:
    messages = [
        {"role": "user", "content": "старое"},
        {"role": "assistant", "content": "ответ"},
        {"role": "user", "content": "новое"},
    ]
    assert last_user_message(messages) == "новое"
    assert last_user_message([{"role": "system", "content": "s"}]) == ""
