from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from app.bridge.manual_session import build_control_html, run_manual_session
from app.bridge.text_normalizer import BulletListNormalizer, normalize_list_bullets
from app.core.security import encrypt_text
from app.db.models import DeepSeekSession
from app.db.session import AsyncSessionLocal
from app.telegram_bot.bot import (
    STRINGS,
    append_history,
    build_model_prompt,
    build_request_messages,
    is_bot_mentioned,
    load_sessions_file,
    make_attachment,
    message_mentions_bot,
    missing_libraries,
    new_conversation_id,
    parse_config,
    resolve_language,
    save_sessions_file,
    session_key,
    split_long_message,
    strip_bot_mention,
    t,
)


def test_control_html_contains_actions() -> None:
    html = build_control_html("ds-main", "https://chat.deepseek.com")
    assert "Сохранить сессию и переподключить" in html
    assert "Закрыть без сохранения" in html
    assert "ds-main" in html


@pytest.mark.asyncio
async def test_manual_session_auto_save_updates_encrypted_state(client, admin_headers) -> None:
    slug = "man-" + uuid.uuid4().hex[:8]
    created = await client.post(
        "/api/admin/sessions", headers=admin_headers, json={"slug": slug, "display_name": "Manual Test"}
    )
    assert created.status_code == 201
    session_id = created.json()["id"]

    async with AsyncSessionLocal() as db:
        row = await db.get(DeepSeekSession, session_id)
        assert row is not None
        row.encrypted_storage_state = encrypt_text('{"cookies": [], "origins": []}')
        await db.commit()

    result = await run_manual_session(slug, headless=True, auto_action="save", timeout_seconds=30)
    assert result["action"] == "save"
    assert result["saved"] is True
    assert result["session_id"] == session_id

    async with AsyncSessionLocal() as db:
        row = await db.get(DeepSeekSession, session_id)
        assert row is not None
        assert row.encrypted_storage_state is not None
        assert row.encrypted_storage_state != encrypt_text('{"cookies": [], "origins": []}')

    await client.delete(f"/api/admin/sessions/{session_id}", headers=admin_headers)


@pytest.mark.asyncio
async def test_manual_session_cancel_keeps_state(client, admin_headers) -> None:
    slug = "man-" + uuid.uuid4().hex[:8]
    created = await client.post(
        "/api/admin/sessions", headers=admin_headers, json={"slug": slug, "display_name": "Manual Cancel"}
    )
    session_id = created.json()["id"]
    original = encrypt_text('{"cookies": [], "origins": []}')
    async with AsyncSessionLocal() as db:
        row = await db.get(DeepSeekSession, session_id)
        assert row is not None
        row.encrypted_storage_state = original
        await db.commit()

    result = await run_manual_session(slug, headless=True, auto_action="cancel", timeout_seconds=30)
    assert result["action"] == "cancel"
    assert result["saved"] is False

    async with AsyncSessionLocal() as db:
        row = await db.get(DeepSeekSession, session_id)
        assert row is not None
        assert row.encrypted_storage_state == original

    await client.delete(f"/api/admin/sessions/{session_id}", headers=admin_headers)


def test_bot_message_helpers() -> None:
    long_text = "слово " * 1500
    parts = split_long_message(long_text, limit=4000)
    assert len(parts) >= 2
    assert all(len(part) <= 4000 for part in parts)

    history = [{"role": "assistant", "content": "Привет"}]
    messages = build_request_messages(history, "Как дела?")
    assert messages[0]["role"] == "system"
    assert messages[-1] == {"role": "user", "content": "Как дела?"}

    append_history(history, "Как дела?", "Отлично")
    assert history[-2]["role"] == "user"
    assert history[-1]["content"] == "Отлично"


def test_bot_config_from_env(monkeypatch) -> None:
    monkeypatch.setenv("DSB_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("DSB_BOT_API_KEY", "ds_live_test")
    monkeypatch.setenv("DSB_BOT_MODEL", "deepseek-reasoner")
    config = parse_config([])
    assert config.token == "123:ABC"
    assert config.api_key == "ds_live_test"
    assert config.model == "deepseek-reasoner"
    assert config.base_url == "http://127.0.0.1:8000/v1"


def test_bot_missing_libraries_detection() -> None:
    assert missing_libraries(("aiogram", "openai")) == []
    assert missing_libraries(("definitely_missing_module_xyz",)) == ["definitely_missing_module_xyz"]


def test_lone_dash_bullet_normalization() -> None:
    raw = "-\nИнформация 1 ...\n-\nИнформация 2 ..."
    assert normalize_list_bullets(raw) == "- Информация 1 ...\n- Информация 2 ..."
    # Normal lists and regular text are not changed.
    normal = "- пункт 1\n- пункт 2\nОбычный текст"
    assert normalize_list_bullets(normal) == normal
    # Blank line between a lone dash and its text is also handled.
    assert normalize_list_bullets("-\n\nТекст\n* \nЕщё") == "- Текст\n* Ещё"


def test_streaming_bullet_normalizer_matches_non_streaming() -> None:
    raw = "Вступление\n-\nИнформация 1 ...\n-\nИнформация 2 ...\nКонец"
    expected = normalize_list_bullets(raw)
    for size in (1, 2, 3, 5, 7):
        normalizer = BulletListNormalizer()
        pieces = [normalizer.feed(raw[i : i + size]) for i in range(0, len(raw), size)]
        result = "".join(pieces) + normalizer.flush()
        assert result == expected


def test_streaming_normalizer_does_not_delay_regular_text() -> None:
    normalizer = BulletListNormalizer()
    assert normalizer.feed("Привет") == "Привет"
    assert normalizer.feed(", мир") == ", мир"
    assert normalizer.flush() == ""


def test_bot_mention_detection_and_entities() -> None:
    username = "DeepSeek_bridgebot"
    assert is_bot_mentioned(f"@{username} привет", username) is True
    assert is_bot_mentioned(f"Привет, @{username}!", username) is True
    assert is_bot_mentioned(f"Привет {username}, как дела", username) is True
    assert is_bot_mentioned("@other_bot привет", username) is False

    plain = SimpleNamespace(text=f"@{username} вопрос", caption=None, entities=[], caption_entities=[])
    assert message_mentions_bot(plain, username, 42) is True

    text = f"Вопрос для @{username}"
    offset = text.index(f"@{username}")
    entity = SimpleNamespace(type="mention", offset=offset, length=len(username) + 1)
    via_entity = SimpleNamespace(text=text, caption=None, entities=[entity], caption_entities=[])
    assert message_mentions_bot(via_entity, username, 42) is True
    assert message_mentions_bot(via_entity, "other_bot", 42) is False

    user_entity = SimpleNamespace(type="text_mention", offset=0, length=4, user=SimpleNamespace(id=42))
    via_user = SimpleNamespace(text="ссылка", caption=None, entities=[user_entity], caption_entities=[])
    assert message_mentions_bot(via_user, username, 42) is True
    assert message_mentions_bot(via_user, username, 99) is False

    caption_msg = SimpleNamespace(text=None, caption=f"фото @{username}", entities=[], caption_entities=[])
    assert message_mentions_bot(caption_msg, username, 42) is True


def test_bot_english_localization() -> None:
    assert resolve_language("ru") == "ru"
    assert resolve_language("ru-RU") == "ru"
    assert resolve_language("en") == "en"
    assert resolve_language(None) == "en"
    assert set(STRINGS["ru"]) == set(STRINGS["en"])
    assert "New chat started" in t("en", "new_chat")
    assert "Новый чат начат" in t("ru", "new_chat")
    assert "Privacy Mode" in t("en", "privacy_note")
    assert "Privacy Mode" in t("ru", "privacy_note")
    prompt, used_reply = build_model_prompt(
        user_text="what is this?",
        author_name="Ivan",
        reply_text="original text",
        reply_author="Peter",
        is_private=False,
        lang="en",
    )
    assert used_reply is True
    assert "[Reply to Peter's message]:\noriginal text" in prompt
    assert "[Message from Ivan]:\nwhat is this?" in prompt


def test_bot_reply_mention_helpers() -> None:
    assert is_bot_mentioned("Привет @my_bot, ответь", "my_bot") is True
    assert is_bot_mentioned("Привет my_bot, ответь", "my_bot") is True
    assert is_bot_mentioned("Привет my_bot2", "my_bot") is False
    assert is_bot_mentioned("Привет", "my_bot") is False
    assert strip_bot_mention("@my_bot Как дела?", "my_bot") == "Как дела?"
    assert strip_bot_mention("my_bot, как дела?", "my_bot") == "как дела?"

    prompt, used_reply = build_model_prompt(
        user_text="что это значит?",
        author_name="Иван",
        reply_text="Исходное сообщение",
        reply_author="Пётр",
        is_private=False,
    )
    assert used_reply is True
    assert "[Ответ на сообщение пользователя Пётр]:\nИсходное сообщение" in prompt
    assert "[Сообщение пользователя Иван]:\nчто это значит?" in prompt

    prompt2, used_reply2 = build_model_prompt(
        user_text="вопрос", author_name="Иван", reply_text=None, reply_author=None, is_private=False
    )
    assert used_reply2 is False
    assert prompt2 == "[Сообщение пользователя Иван]:\nвопрос"

    prompt3, used_reply3 = build_model_prompt(
        user_text="обычный вопрос", author_name="Иван", reply_text="цитата", reply_author="Пётр", is_private=True
    )
    assert used_reply3 is False
    assert prompt3 == "обычный вопрос"


def test_bot_conversation_persistence_helpers(tmp_path) -> None:
    state_file = tmp_path / "telegram_sessions.json"
    assert load_sessions_file(str(state_file)) == {}

    conversation_id = new_conversation_id()
    sessions = {
        session_key(100, 200): {
            "conversation_id": conversation_id,
            "messages": [
                {"role": "user", "content": "Привет"},
                {"role": "assistant", "content": "Здравствуйте"},
            ],
            "last_active": 1000.0,
            "new_chat_pending": False,
        }
    }
    save_sessions_file(str(state_file), sessions)
    loaded = load_sessions_file(str(state_file))
    assert loaded["100:200"]["conversation_id"] == conversation_id
    assert loaded["100:200"]["messages"][-1] == {"role": "assistant", "content": "Здравствуйте"}
    assert loaded["100:200"]["new_chat_pending"] is False

    # Legacy/broken entries get a fresh conversation id and only valid messages.
    state_file.write_text(
        '{"sessions": {"5:6": {"messages": [{"role": "user", "content": "x"}, {"role": "bad"}]}}}',
        encoding="utf-8",
    )
    restored = load_sessions_file(str(state_file))
    assert restored["5:6"]["conversation_id"]
    assert restored["5:6"]["messages"] == [{"role": "user", "content": "x"}]

    attachment = make_attachment("photo.jpg", "image/jpeg", b"abc")
    assert attachment["name"] == "photo.jpg"
    assert attachment["mime"] == "image/jpeg"
    assert attachment["data_base64"] == "YWJj"


def test_bot_system_prompt_config(monkeypatch) -> None:
    monkeypatch.setenv("DSB_BOT_SYSTEM_PROMPT", "Отвечай кратко и только на русском.")
    config = parse_config([])
    assert config.system_prompt == "Отвечай кратко и только на русском."
    messages = build_request_messages([], "Привет", config.system_prompt)
    assert messages[0] == {"role": "system", "content": "Отвечай кратко и только на русском."}
