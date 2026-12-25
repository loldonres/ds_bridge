"""Quick Telegram bot for DeepSeek Web-to-API Bridge.

Run:
    python -m app.telegram_bot.bot

Configuration is taken from environment variables (set by DS Bridge Setup):
    DSB_BOT_TOKEN         — Telegram bot token from @BotFather
    DSB_BOT_BASE_URL      — OpenAI-compatible base URL (default http://127.0.0.1:8000/v1)
    DSB_BOT_API_KEY       — ds_live_... API token created in the web panel
    DSB_BOT_MODEL         — model name (default deepseek-chat)
    DSB_BOT_SYSTEM_PROMPT — initial (system) prompt for the bot

Features:
  * private chats, groups and inline mode;
  * in groups the bot reacts when its username is written (with or without @) or
    when someone replies to its message;
  * every answer is sent as a Telegram reply to the triggering message;
  * if the user replies to another person's message, both texts are passed to
    the model with markers that show which person wrote what;
  * each user has an independent dialogue; all messages go into one persistent
    DeepSeek chat per user (and per group member), the dialogue is kept until
    the user starts a new one with /new (no inactivity timeout);
  * text, photos and documents are forwarded to the bridge as attachments;
  * /summary briefly describes recent chat activity;
  * /new resets the dialogue and starts a new DeepSeek chat, /model shows the
    model, /prompt shows the prompt.

Required libraries: aiogram, openai. If they are missing the bot prints a
clear message with the list of libraries to install and exits with code 2.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import importlib.util
import io
import json
import logging
import os
import re
import sys
import time
import uuid
from typing import Any

logger = logging.getLogger("telegram_bot")

REQUIRED_MODULES = ("aiogram", "openai")
DEFAULT_BASE_URL = "http://127.0.0.1:8000/v1"
DEFAULT_MODEL = "deepseek-chat"
MAX_MESSAGE_LENGTH = 4000
MAX_HISTORY_MESSAGES = 16
DEFAULT_STATE_FILE = os.path.join("data", "telegram_sessions.json")
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ACTIVITY_ENTRIES = 40

DEFAULT_SYSTEM_PROMPT = (
    "Ты полезный ассистент в Telegram. Отвечай на языке пользователя, по делу и без лишней воды. "
    "Если пользователь пишет на русском, отвечай на русском. Не используй сложную разметку."
)

PRIVACY_WARNING = (
    "Privacy Mode is enabled for this bot: in groups Telegram only delivers commands and replies "
    "to the bot. To answer @mentions, open @BotFather -> /setprivacy -> select your bot -> Disable, "
    "then remove and re-add the bot to the group (or make it a group administrator)."
)

STRINGS: dict[str, dict[str, str]] = {
    "ru": {
        "start": (
            "Привет! Я бот-помощник DeepSeek Bridge.\n"
            "• Отправьте текст, фото или документ — передам запрос в DeepSeek.\n"
            "• В группе просто напишите моё имя или ответьте на моё сообщение.\n"
            "• Если ответите на сообщение другого человека и позовёте меня, я учту и его, и ваш вопрос.\n"
            "• Помню контекст постоянно: все сообщения идут в один чат, пока вы не начнёте новый командой /new.\n"
            "Команды: /new — новый чат, /summary — что происходило в чате, /model — модель, /prompt — начальный промпт, /help — помощь."
        ),
        "help": (
            "Отправьте текст, фото или документ — я передам запрос в DeepSeek через ваш API-мост.\n"
            "• В группе: напишите имя бота (можно без @) или ответьте на его сообщение.\n"
            "• Упоминание в ответе на другое сообщение: учту и текст того сообщения, и ваш вопрос.\n"
            "• Inline-режим: в любом чате наберите @{username} и вопрос (нужен /setinline у @BotFather).\n"
            "• Все сообщения идут в один постоянный чат; контекст не сбрасывается по времени.\n"
            "/new — начать новый чат, /summary — краткое описание последних событий чата, /model — модель, /prompt — начальный промпт."
        ),
        "privacy_note": (
            "• В группах Telegram по умолчанию (Privacy Mode) не присылает боту обычные сообщения с упоминанием. "
            "Чтобы бот отвечал на @упоминания, отключите Privacy Mode: @BotFather → /setprivacy → выберите бота → Disable, "
            "затем удалите и заново добавьте бота в группу (или сделайте его администратором)."
        ),
        "new_chat": "Новый чат начат. Следующее сообщение откроет новый диалог DeepSeek.",
        "model": "Модель: {model}",
        "prompt": "Начальный промпт:\n{prompt}",
        "summary_no_entries": "Сообщений для описания пока нет.",
        "summary_empty": "Не удалось составить описание: модель вернула пустой ответ.",
        "summary_request": (
            "Ниже сообщения из чата за последнее время:\n\n{transcript}\n\n"
            "Кратко опиши по-русски, что происходило в чате: кто что спрашивал, какие темы обсуждались и чем всё закончилось."
        ),
        "error_bridge": "Ошибка моста: {error}",
        "empty_response": "Модель вернула пустой ответ. Попробуйте переформулировать вопрос.",
        "empty_message_hint": (
            "Напишите вопрос текстом или пришлите фото. Если вы ответили на сообщение и позвали меня, "
            "в нём не оказалось текста или изображения."
        ),
        "image_prompt": "Опиши изображение и ответь на его содержание.",
        "inline_title": "Спросить {model}",
        "inline_error_title": "Ошибка DeepSeek Bridge",
        "only_text_hint": "Пришлите текст, фото или документ. Команды: /help.",
        "fallback_image": "изображение",
        "fallback_file": "файл",
        "default_user_name": "Пользователь",
        "reply_marker": "[Ответ на сообщение пользователя {author}]:\n{text}",
        "user_marker": "[Сообщение пользователя {author}]:\n{text}",
        "bot_reply_author": "Бот (ответ {author})",
        "typing_error": "Ошибка моста: {error}",
        "start_log": "Telegram-бот @{username} запущен. API: {base_url}, модель: {model}",
        "token_error": "Ошибка: не указан или некорректен токен Telegram-бота (нужен токен от @BotFather).",
        "api_key_error": "Ошибка: не указан API-ключ ds_live_... (выпустите его в веб-панели).",
        "telegram_connect_error": "Не удалось подключиться к Telegram API: {error}",
    },
    "en": {
        "start": (
            "Hi! I am the DeepSeek Bridge assistant bot.\n"
            "• Send text, a photo or a document — I will forward it to DeepSeek.\n"
            "• In a group, just write my name or reply to my message.\n"
            "• If you reply to someone else's message and mention me, I will use both that message and your question.\n"
            "• The context is persistent: all messages go to one chat until you start a new one with /new.\n"
            "Commands: /new — new chat, /summary — recap of the recent chat activity, /model — model, /prompt — system prompt, /help — help."
        ),
        "help": (
            "Send text, a photo or a document — I will forward the request to DeepSeek through your API bridge.\n"
            "• In a group: write the bot name (with or without @) or reply to its message.\n"
            "• Mentioning the bot in a reply to another message: I will use both that message and your question.\n"
            "• Inline mode: type @{username} and your question in any chat (enable /setinline in @BotFather).\n"
            "• All messages go to one persistent chat; the context does not expire by time.\n"
            "/new — start a new chat, /summary — short recap of the recent chat activity, /model — model, /prompt — system prompt."
        ),
        "privacy_note": (
            "• By default Telegram sends bots in groups only commands and replies (Privacy Mode), not plain messages with @mentions. "
            "To make the bot answer @mentions, disable Privacy Mode: @BotFather -> /setprivacy -> select the bot -> Disable, "
            "then remove and re-add the bot to the group (or make it a group administrator)."
        ),
        "new_chat": "New chat started. Your next message will open a new DeepSeek conversation.",
        "model": "Model: {model}",
        "prompt": "System prompt:\n{prompt}",
        "summary_no_entries": "There are no messages to summarize yet.",
        "summary_empty": "Could not build a summary: the model returned an empty response.",
        "summary_request": (
            "Below are recent messages from the chat:\n\n{transcript}\n\n"
            "Briefly describe in English what happened in the chat: who asked what, which topics were discussed and how it ended."
        ),
        "error_bridge": "Bridge error: {error}",
        "empty_response": "The model returned an empty response. Try rephrasing your question.",
        "empty_message_hint": (
            "Send your question as text or attach a photo. The message you replied to did not contain any text or image."
        ),
        "image_prompt": "Describe the image and answer its content.",
        "inline_title": "Ask {model}",
        "inline_error_title": "DeepSeek Bridge error",
        "only_text_hint": "Send text, a photo or a document. Commands: /help.",
        "fallback_image": "image",
        "fallback_file": "file",
        "default_user_name": "User",
        "reply_marker": "[Reply to {author}'s message]:\n{text}",
        "user_marker": "[Message from {author}]:\n{text}",
        "bot_reply_author": "Bot (reply to {author})",
        "typing_error": "Bridge error: {error}",
        "start_log": "Telegram bot @{username} started. API: {base_url}, model: {model}",
        "token_error": "Error: Telegram bot token is missing or invalid (use the token from @BotFather).",
        "api_key_error": "Error: ds_live_... API key is missing (create one in the web panel).",
        "telegram_connect_error": "Could not connect to the Telegram API: {error}",
    },
}


def resolve_language(language_code: str | None) -> str:
    """Pick a UI language for a Telegram user (Russian for ru*, English otherwise)."""
    return "ru" if (language_code or "").lower().startswith("ru") else "en"


def t(lang: str, key: str, **kwargs: object) -> str:
    bundle = STRINGS.get(lang, STRINGS["en"])
    template = bundle.get(key, STRINGS["en"].get(key, key))
    return template.format(**kwargs) if kwargs else template


def missing_libraries(modules: tuple[str, ...] = REQUIRED_MODULES) -> list[str]:
    return [name for name in modules if importlib.util.find_spec(name) is None]


def split_long_message(text: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    remaining = text
    while len(remaining) > limit:
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = remaining.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        parts.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip("\n")
    if remaining:
        parts.append(remaining)
    return parts


def build_request_messages(
    history: list[dict[str, str]],
    user_text: str,
    system_prompt: str | None = None,
) -> list[dict[str, str]]:
    prompt = (system_prompt or "").strip() or DEFAULT_SYSTEM_PROMPT
    messages: list[dict[str, str]] = [{"role": "system", "content": prompt}]
    messages.extend(history[-MAX_HISTORY_MESSAGES:])
    messages.append({"role": "user", "content": user_text})
    return messages


def append_history(history: list[dict[str, str]], user_text: str, assistant_text: str) -> None:
    history.append({"role": "user", "content": user_text})
    history.append({"role": "assistant", "content": assistant_text})
    overflow = len(history) - MAX_HISTORY_MESSAGES
    if overflow > 0:
        del history[:overflow]


def new_conversation_id() -> str:
    return str(uuid.uuid4())


def session_key(chat_id: int, user_id: int) -> str:
    return f"{chat_id}:{user_id}"


def _clean_messages(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    cleaned: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in ("user", "assistant") and isinstance(content, str):
            cleaned.append({"role": role, "content": content})
    return cleaned[-MAX_HISTORY_MESSAGES:]


def load_sessions_file(path: str) -> dict[str, dict[str, Any]]:
    """Load persistent Telegram dialogues (session key -> state)."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    raw = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return {}
    sessions: dict[str, dict[str, Any]] = {}
    for key, value in raw.items():
        if not isinstance(value, dict):
            continue
        conversation_id = value.get("conversation_id")
        sessions[str(key)] = {
            "conversation_id": conversation_id
            if isinstance(conversation_id, str) and conversation_id
            else new_conversation_id(),
            "messages": _clean_messages(value.get("messages")),
            "last_active": float(value.get("last_active") or 0.0),
            "new_chat_pending": bool(value.get("new_chat_pending", False)),
        }
    return sessions


def save_sessions_file(path: str, sessions: dict[str, dict[str, Any]]) -> None:
    """Atomically persist Telegram dialogues so they survive bot restarts."""
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp_path = path + ".tmp"
    payload = {"version": 1, "sessions": sessions}
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)
    os.replace(tmp_path, path)


def _mention_pattern(bot_username: str) -> re.Pattern[str]:
    return re.compile(r"(?<![\w])@?" + re.escape(bot_username) + r"(?![\w])", re.IGNORECASE)


def is_bot_mentioned(text: str, bot_username: str | None) -> bool:
    if not bot_username or not text:
        return False
    return _mention_pattern(bot_username).search(text) is not None


def strip_bot_mention(text: str, bot_username: str | None) -> str:
    value = text or ""
    if bot_username:
        value = _mention_pattern(bot_username).sub(" ", value)
    value = re.sub(r"[ \t]{2,}", " ", value)
    return value.strip(" \t,:\n")


def message_mentions_bot(message: object, bot_username: str | None, bot_id: int | None = None) -> bool:
    """Return True when a Telegram message mentions the bot.

    Checks both plain text/caption and Telegram entities (including text_mention
    links to bots/users without a public username).
    """
    text = str(getattr(message, "text", None) or getattr(message, "caption", None) or "")
    if is_bot_mentioned(text, bot_username):
        return True
    if not bot_username and not bot_id:
        return False
    entities = list(getattr(message, "entities", None) or []) + list(getattr(message, "caption_entities", None) or [])
    for entity in entities:
        etype = getattr(entity, "type", None)
        if etype == "mention" and bot_username:
            offset = int(getattr(entity, "offset", 0) or 0)
            length = int(getattr(entity, "length", 0) or 0)
            if text[offset : offset + length].lower() == f"@{bot_username}".lower():
                return True
        elif etype == "text_mention" and bot_id is not None:
            entity_user = getattr(entity, "user", None)
            if entity_user is not None and getattr(entity_user, "id", None) == bot_id:
                return True
    return False


def build_model_prompt(
    *,
    user_text: str,
    author_name: str,
    reply_text: str | None = None,
    reply_author: str | None = None,
    is_private: bool = False,
    lang: str = "ru",
) -> tuple[str, bool]:
    """Return (prompt_text, used_replied_message).

    In group chats the prompt contains explicit markers showing who wrote what.
    If the user replied to another message, both the replied text and the user's
    own message are included so the model does not confuse the two people.
    """
    clean_user = (user_text or "").strip()
    clean_reply = (reply_text or "").strip()
    if is_private:
        if clean_user:
            return clean_user, False
        if clean_reply:
            return clean_reply, True
        return "", False

    parts: list[str] = []
    used_reply = False
    default_author = t(lang, "default_user_name")
    if clean_reply:
        target = (reply_author or default_author).strip() or default_author
        parts.append(t(lang, "reply_marker", author=target, text=clean_reply))
        used_reply = True
    if clean_user:
        parts.append(t(lang, "user_marker", author=author_name, text=clean_user))
    return "\n\n".join(parts), used_reply


def make_attachment(name: str, mime: str, data: bytes) -> dict[str, str]:
    return {
        "name": name,
        "mime": mime or "application/octet-stream",
        "data_base64": base64.b64encode(data).decode("ascii"),
    }


def parse_config(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Telegram bot for DeepSeek Web-to-API Bridge")
    parser.add_argument("--token", default=os.environ.get("DSB_BOT_TOKEN", ""))
    parser.add_argument("--base-url", default=os.environ.get("DSB_BOT_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--api-key", default=os.environ.get("DSB_BOT_API_KEY", ""))
    parser.add_argument("--model", default=os.environ.get("DSB_BOT_MODEL", DEFAULT_MODEL))
    parser.add_argument(
        "--system-prompt", default=os.environ.get("DSB_BOT_SYSTEM_PROMPT", "") or DEFAULT_SYSTEM_PROMPT
    )
    args = parser.parse_args(argv)
    args.base_url = (args.base_url or DEFAULT_BASE_URL).rstrip("/")
    args.model = args.model or DEFAULT_MODEL
    args.system_prompt = (args.system_prompt or "").strip() or DEFAULT_SYSTEM_PROMPT
    return args


async def _download_photo(bot, photo_sizes, name: str = "photo.jpg") -> dict[str, str] | None:
    if not photo_sizes:
        return None
    largest = photo_sizes[-1]
    buffer = io.BytesIO()
    try:
        await bot.download(largest.file_id, destination=buffer)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to download Telegram photo: %s", exc)
        return None
    data = buffer.getvalue()
    if not data or len(data) > MAX_ATTACHMENT_BYTES:
        return None
    return make_attachment(name, "image/jpeg", data)


async def _download_document(bot, document) -> dict[str, str] | None:
    if document is None:
        return None
    if document.file_size and document.file_size > MAX_ATTACHMENT_BYTES:
        return None
    buffer = io.BytesIO()
    try:
        await bot.download(document.file_id, destination=buffer)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to download Telegram document: %s", exc)
        return None
    data = buffer.getvalue()
    if not data:
        return None
    return make_attachment(document.file_name or "file", document.mime_type or "application/octet-stream", data)


def _display_name(user, lang: str = "ru") -> str:
    fallback = t(lang, "default_user_name")
    if user is None:
        return fallback
    full_name = (getattr(user, "full_name", None) or "").strip()
    if full_name:
        return full_name
    username = getattr(user, "username", None)
    if username:
        return "@" + username
    return fallback


async def run_bot(config: argparse.Namespace) -> int:
    from aiogram import Bot, Dispatcher, F
    from aiogram.filters import Command, CommandStart
    from aiogram.types import InlineQuery, InlineQueryResultArticle, InputTextMessageContent, Message
    from openai import AsyncOpenAI

    if not config.token or ":" not in config.token:
        print(t("en", "token_error"), flush=True)
        return 2
    if not config.api_key:
        print(t("en", "api_key_error"), flush=True)
        return 2

    bot = Bot(token=config.token)
    dispatcher = Dispatcher()
    client = AsyncOpenAI(api_key=config.api_key, base_url=config.base_url, timeout=240.0, max_retries=0)
    # Separate dialogue per user: "chat_id:user_id" -> state with a stable conversation id.
    state_file = os.environ.get("DSB_BOT_STATE_FILE") or DEFAULT_STATE_FILE
    sessions: dict[str, dict[str, Any]] = load_sessions_file(state_file)
    # Recent chat activity for /summary: chat_id -> [{"author": ..., "text": ...}]
    chat_activity: dict[int, list[dict[str, str]]] = {}

    def persist_sessions() -> None:
        try:
            save_sessions_file(state_file, sessions)
        except OSError as exc:
            logger.warning("Failed to save Telegram sessions to %s: %s", state_file, exc)

    try:
        me = await bot.get_me()
        bot_username = me.username
        bot_id = me.id
        print(
            t(
                "en",
                "start_log",
                username=bot_username,
                base_url=config.base_url,
                model=config.model,
            ),
            flush=True,
        )
        if getattr(me, "can_read_all_group_messages", True) is False:
            print(PRIVACY_WARNING, flush=True)
    except Exception as exc:  # noqa: BLE001
        print(t("en", "telegram_connect_error", error=exc), flush=True)
        await client.close()
        await bot.session.close()
        return 1

    def lang_of(user: object | None) -> str:
        return resolve_language(getattr(user, "language_code", None) if user is not None else None)

    async def reply_to(message: Message, text: str) -> None:
        await message.answer(text, reply_to_message_id=message.message_id, allow_sending_without_reply=True)

    def get_session(chat_id: int, user_id: int) -> dict[str, Any]:
        key = session_key(chat_id, user_id)
        state = sessions.get(key)
        if state is None:
            state = {
                "messages": [],
                "conversation_id": new_conversation_id(),
                "last_active": time.time(),
                "new_chat_pending": False,
            }
            sessions[key] = state
        return state

    def record_activity(chat_id: int, author: str, text: str) -> None:
        clean = " ".join((text or "").split())
        if not clean:
            return
        entries = chat_activity.setdefault(chat_id, [])
        entries.append({"author": author, "text": clean[:300]})
        overflow = len(entries) - MAX_ACTIVITY_ENTRIES
        if overflow > 0:
            del entries[:overflow]

    async def ask_bridge(
        user_text: str,
        history: list[dict[str, str]],
        attachments: list[dict[str, str]] | None = None,
        conversation_id: str | None = None,
        new_chat: bool = False,
        lang: str = "en",
    ) -> str:
        messages = build_request_messages(history, user_text, config.system_prompt)
        kwargs: dict[str, Any] = {"model": config.model, "messages": messages, "stream": False}
        headers: dict[str, str] = {}
        if conversation_id:
            headers["X-Conversation-Id"] = conversation_id
            if new_chat:
                headers["X-New-Chat"] = "1"
        if headers:
            kwargs["extra_headers"] = headers
        if attachments:
            kwargs["extra_body"] = {"attachments": attachments}
        completion = await client.chat.completions.create(**kwargs)
        content = (completion.choices[0].message.content or "").strip()
        return content or t(lang, "empty_response")

    @dispatcher.message(CommandStart())
    async def on_start(message: Message) -> None:
        lang = lang_of(message.from_user)
        await message.answer(
            t(lang, "start") + "\n" + t(lang, "privacy_note"),
            reply_to_message_id=message.message_id,
            allow_sending_without_reply=True,
        )

    @dispatcher.message(Command("help"))
    async def on_help(message: Message) -> None:
        lang = lang_of(message.from_user)
        await reply_to(
            message,
            t(lang, "help", username=bot_username) + "\n" + t(lang, "privacy_note"),
        )

    @dispatcher.message(Command("new", "reset"))
    async def on_new(message: Message) -> None:
        lang = lang_of(message.from_user)
        chat_id = message.chat.id
        user_id = message.from_user.id if message.from_user else 0
        sessions[session_key(chat_id, user_id)] = {
            "messages": [],
            "conversation_id": new_conversation_id(),
            "last_active": time.time(),
            "new_chat_pending": False,
        }
        persist_sessions()
        await reply_to(message, t(lang, "new_chat"))

    @dispatcher.message(Command("model"))
    async def on_model(message: Message) -> None:
        lang = lang_of(message.from_user)
        await reply_to(message, t(lang, "model", model=config.model))

    @dispatcher.message(Command("prompt"))
    async def on_prompt(message: Message) -> None:
        lang = lang_of(message.from_user)
        prompt_text = config.system_prompt
        if len(prompt_text) > 3500:
            prompt_text = prompt_text[:3500] + "…"
        await reply_to(message, t(lang, "prompt", prompt=prompt_text))

    @dispatcher.message(Command("summary", "recap"))
    async def on_summary(message: Message) -> None:
        lang = lang_of(message.from_user)
        chat_id = message.chat.id
        entries = chat_activity.get(chat_id, [])[-30:]
        if not entries:
            await reply_to(message, t(lang, "summary_no_entries"))
            return
        transcript = "\n".join(f"{item['author']}: {item['text']}" for item in entries)
        request_text = t(lang, "summary_request", transcript=transcript)
        try:
            user_id = message.from_user.id if message.from_user else 0
            state = get_session(chat_id, user_id)
            completion = await client.chat.completions.create(
                model=config.model,
                messages=[
                    {"role": "system", "content": config.system_prompt},
                    {"role": "user", "content": request_text},
                ],
                stream=False,
                extra_headers={"X-Conversation-Id": str(state["conversation_id"])},
            )
            summary = (completion.choices[0].message.content or "").strip()
            if not summary:
                summary = t(lang, "summary_empty")
            for part in split_long_message(summary):
                await reply_to(message, part)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Summary request failed")
            await reply_to(message, t(lang, "error_bridge", error=str(exc)[:500]))

    @dispatcher.inline_query()
    async def on_inline_query(inline_query: InlineQuery) -> None:
        lang = lang_of(inline_query.from_user)
        query_text = (inline_query.query or "").strip()
        if not query_text:
            await inline_query.answer([], cache_time=1)
            return
        try:
            user_id = inline_query.from_user.id if inline_query.from_user else 0
            state = get_session(user_id, user_id)
            content = await ask_bridge(
                query_text,
                [],
                conversation_id=str(state["conversation_id"]),
                new_chat=bool(state.get("new_chat_pending")),
                lang=lang,
            )
            if state.get("new_chat_pending"):
                state["new_chat_pending"] = False
                state["last_active"] = time.time()
                persist_sessions()
            content = content[:4096]
            result = InlineQueryResultArticle(
                id=str(abs(hash(query_text)) % (10**12)),
                title=t(lang, "inline_title", model=config.model),
                description=content[:120].replace("\n", " "),
                input_message_content=InputTextMessageContent(message_text=content),
            )
            await inline_query.answer([result], cache_time=0)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Inline query failed")
            error_text = t(lang, "error_bridge", error=str(exc)[:500])
            result = InlineQueryResultArticle(
                id="bridge-error",
                title=t(lang, "inline_error_title"),
                description=str(exc)[:120],
                input_message_content=InputTextMessageContent(message_text=error_text),
            )
            try:
                await inline_query.answer([result], cache_time=0)
            except Exception:
                pass

    @dispatcher.message(F.text | F.photo | F.document)
    async def on_message(message: Message) -> None:
        user = message.from_user
        if user is None or getattr(user, "is_bot", False):
            return
        lang = lang_of(user)
        chat_id = message.chat.id
        user_id = user.id
        chat_type = getattr(message.chat, "type", "private")
        is_private = chat_type == "private"
        text = message.text or message.caption or ""
        mentioned = message_mentions_bot(message, bot_username, bot_id)
        reply = message.reply_to_message
        reply_to_bot = bool(reply and reply.from_user and reply.from_user.id == bot_id)

        author_name = _display_name(user, lang)
        clean_text = strip_bot_mention(text, bot_username) if mentioned else text
        recorded = False
        if not is_private:
            fallback = t(lang, "fallback_image") if getattr(message, "photo", None) else t(lang, "fallback_file")
            record_activity(chat_id, author_name, clean_text or fallback)
            recorded = True
        if not is_private and not mentioned and not reply_to_bot:
            return

        reply_text = (reply.text or reply.caption or "") if reply is not None else None
        reply_author = _display_name(reply.from_user, lang) if reply is not None and reply.from_user else None

        model_prompt, used_reply = build_model_prompt(
            user_text=clean_text,
            author_name=author_name,
            reply_text=reply_text,
            reply_author=reply_author,
            is_private=is_private,
            lang=lang,
        )

        attachments: list[dict[str, str]] = []
        attached_from_reply = False
        if used_reply and reply is not None:
            if getattr(reply, "photo", None):
                photo_attachment = await _download_photo(bot, reply.photo)
                if photo_attachment:
                    attachments.append(photo_attachment)
                    attached_from_reply = True
            elif getattr(reply, "document", None):
                doc_attachment = await _download_document(bot, reply.document)
                if doc_attachment:
                    attachments.append(doc_attachment)
                    attached_from_reply = True
        if not attached_from_reply:
            if getattr(message, "photo", None):
                photo_attachment = await _download_photo(bot, message.photo)
                if photo_attachment:
                    attachments.append(photo_attachment)
            elif getattr(message, "document", None):
                doc_attachment = await _download_document(bot, message.document)
                if doc_attachment:
                    attachments.append(doc_attachment)

        if not model_prompt and not attachments:
            await reply_to(message, t(lang, "empty_message_hint"))
            return
        if not model_prompt:
            model_prompt = t(lang, "image_prompt")

        state = get_session(chat_id, user_id)
        history = state["messages"]
        assert isinstance(history, list)
        conversation_id = str(state["conversation_id"])
        if not recorded:
            fallback = t(lang, "fallback_image") if getattr(message, "photo", None) else t(lang, "fallback_file")
            record_activity(chat_id, author_name, clean_text or reply_text or fallback)
        try:
            await bot.send_chat_action(chat_id, "typing")
        except Exception:
            pass
        try:
            content = await ask_bridge(
                model_prompt,
                history,
                attachments or None,
                conversation_id=conversation_id,
                new_chat=bool(state.get("new_chat_pending")),
                lang=lang,
            )
            append_history(history, model_prompt, content)
            state["last_active"] = time.time()
            state["new_chat_pending"] = False
            persist_sessions()
            record_activity(chat_id, t(lang, "bot_reply_author", author=author_name), content)
            for part in split_long_message(content):
                await reply_to(message, part)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Bridge request failed")
            try:
                await reply_to(message, t(lang, "error_bridge", error=str(exc)[:500]))
            except Exception:
                pass

    @dispatcher.message()
    async def on_other(message: Message) -> None:
        # Service messages (user joined/left a group, pins, etc.) and other
        # unsupported content in groups are ignored. In private chats we hint.
        if getattr(message.chat, "type", "private") != "private":
            return
        if message.from_user is None or getattr(message.from_user, "is_bot", False):
            return
        lang = lang_of(message.from_user)
        await reply_to(message, t(lang, "only_text_hint"))

    try:
        await dispatcher.start_polling(bot)
    finally:
        await client.close()
        try:
            await bot.session.close()
        except Exception:
            pass
    return 0


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    for noisy in ("aiogram.event", "aiogram.dispatcher", "httpx", "httpcore", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    missing = missing_libraries()
    if missing:
        print("Telegram bot dependencies are missing: " + ", ".join(missing), flush=True)
        print("Install them with: python -m pip install " + " ".join(missing), flush=True)
        raise SystemExit(2)

    config = parse_config()
    try:
        code = asyncio.run(run_bot(config))
    except KeyboardInterrupt:
        code = 0
    for handler in logging.getLogger().handlers:
        try:
            handler.flush()
        except Exception:
            pass
    raise SystemExit(code)


if __name__ == "__main__":
    main()
