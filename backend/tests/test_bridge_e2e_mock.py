from __future__ import annotations

import asyncio
import json
import uuid

import pytest

from tests.conftest import create_and_start_session, create_api_token


def _auth(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"}


def _parse_sse(lines: list[str]) -> tuple[str, str, bool, str | None]:
    content = ""
    reasoning = ""
    done = False
    finish_reason = None
    for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            done = True
            continue
        data = json.loads(payload)
        if "error" in data:
            continue
        choice = data["choices"][0]
        delta = choice.get("delta", {})
        content += delta.get("content") or ""
        reasoning += delta.get("reasoning_content") or ""
        if choice.get("finish_reason"):
            finish_reason = choice["finish_reason"]
    return content, reasoning, done, finish_reason


@pytest.mark.asyncio
async def test_non_stream_chat_and_stateful_conversation(client, bridge) -> None:
    api_key = bridge["api_key"]
    session = bridge["session"]

    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={"model": "deepseek-chat", "messages": [{"role": "user", "content": "Привет"}], "stream": False},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "deepseek-chat"
    assert body["choices"][0]["message"]["role"] == "assistant"
    assert body["choices"][0]["message"]["content"] == "Ответ DeepSeek: Привет"
    assert body["choices"][0]["finish_reason"] == "stop"
    assert body["usage"]["total_tokens"] > 0

    headers = response.headers
    assert headers["X-Bridge-Session"] == session["slug"]
    assert headers["X-Bridge-Mode"] == "chat"
    assert headers["X-Bridge-Source"] == "network_sse"
    assert headers["X-Bridge-Request-Id"].startswith("chatcmpl-dsb-")
    int(headers["X-Bridge-Queue-Wait-Ms"])
    conversation_id = headers["X-Bridge-Conversation-Id"]
    assert conversation_id

    # Stateful continuation: only the last user message must be sent to DeepSeek.
    follow_up = await client.post(
        "/v1/chat/completions",
        headers={**_auth(api_key), "X-Conversation-Id": conversation_id},
        json={
            "model": "deepseek-chat",
            "messages": [
                {"role": "user", "content": "Привет"},
                {"role": "assistant", "content": "Ответ DeepSeek: Привет"},
                {"role": "user", "content": "Второй вопрос"},
            ],
            "stream": False,
        },
    )
    assert follow_up.status_code == 200, follow_up.text
    assert follow_up.json()["choices"][0]["message"]["content"] == "Ответ DeepSeek: Второй вопрос"
    assert follow_up.headers["X-Bridge-Conversation-Id"] == conversation_id


@pytest.mark.asyncio
async def test_stream_reasoner_returns_reasoning_and_content(client, bridge) -> None:
    api_key = bridge["api_key"]
    lines: list[str] = []
    async with client.stream(
        "POST",
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-reasoner",
            "messages": [{"role": "user", "content": "Стрим"}],
            "stream": True,
        },
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["X-Bridge-Mode"] == "reasoner"
        assert response.headers["X-Bridge-Session"] == bridge["session"]["slug"]
        async for line in response.aiter_lines():
            if line.strip():
                lines.append(line)

    content, reasoning, done, finish_reason = _parse_sse(lines)
    assert done is True
    assert content == "Ответ DeepSeek: Стрим"
    assert "Размышляю над запросом" in reasoning
    assert finish_reason == "stop"


@pytest.mark.asyncio
async def test_finishes_on_control_marker_without_waiting_for_socket(client, bridge) -> None:
    started = asyncio.get_running_loop().time()
    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(bridge["api_key"]),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "__HOLD_OPEN__ привет"}],
            "stream": False,
        },
    )
    elapsed = asyncio.get_running_loop().time() - started
    assert response.status_code == 200, response.text
    assert response.json()["choices"][0]["message"]["content"] == "Ответ DeepSeek: __HOLD_OPEN__ привет"
    assert "FINISHED" not in response.json()["choices"][0]["message"]["content"]
    assert elapsed < 2.0, f"request waited for socket close: {elapsed:.2f}s"


@pytest.mark.asyncio
async def test_dom_fallback_when_no_network_capture(client, bridge) -> None:
    api_key = bridge["api_key"]
    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "__DOM_ONLY__ привет"}],
            "stream": False,
        },
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Bridge-Source"] == "dom_fallback"
    content = response.json()["choices"][0]["message"]["content"]
    assert content == 'Вот пример кода:\n```python\nprint("DOM")\n```\nГотово.'
    assert "Copy code" not in content
    assert "md-code-block" not in content


@pytest.mark.asyncio
async def test_code_markdown_and_ui_fragments_are_clean(client, bridge) -> None:
    api_key = bridge["api_key"]
    expected = 'Вот код:\n```python\nprint("hi")\n```\nГотово.'

    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-web",
            "messages": [{"role": "user", "content": "__CODE__ напиши код"}],
            "stream": False,
        },
    )
    assert response.status_code == 200, response.text
    content = response.json()["choices"][0]["message"]["content"]
    assert content == expected
    assert "Поиск в интернете" not in content
    assert "Copy code" not in content

    lines: list[str] = []
    async with client.stream(
        "POST",
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "__CODE__ стрим кода"}],
            "stream": True,
        },
    ) as stream_response:
        assert stream_response.status_code == 200
        async for line in stream_response.aiter_lines():
            if line.strip():
                lines.append(line)
    streamed_content, _reasoning, done, finish_reason = _parse_sse(lines)
    assert done is True
    assert finish_reason == "stop"
    assert streamed_content == expected
    assert "Поиск в интернете" not in streamed_content


@pytest.mark.asyncio
async def test_challenge_leads_to_needs_attention_and_event(client, admin_headers, bridge, application) -> None:
    api_key = bridge["api_key"]
    session = bridge["session"]

    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "__CHALLENGE__"}],
            "stream": False,
        },
    )
    assert response.status_code == 503, response.text
    error = response.json()["error"]
    assert error["code"] == "session_needs_attention"
    assert error["type"] == "bridge_error"

    sessions = await client.get("/api/admin/sessions", headers=admin_headers)
    row = next(s for s in sessions.json()["items"] if s["id"] == session["id"])
    assert row["status"] == "needs_attention"
    assert row["status_reason"] == "challenge_detected"

    events = await client.get("/api/admin/events", headers=admin_headers)
    assert any(
        e["event_type"] == "challenge_detected" and e["session_id"] == session["id"]
        for e in events.json()
    )

    # Next request fails fast with needs_attention instead of waiting in the queue.
    started = asyncio.get_running_loop().time()
    second = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={"model": "deepseek-chat", "messages": [{"role": "user", "content": "ещё раз"}], "stream": False},
    )
    elapsed = asyncio.get_running_loop().time() - started
    assert second.status_code == 503
    assert second.json()["error"]["code"] == "session_needs_attention"
    assert elapsed < 2.0

    await application.state.telemetry.flush()
    logs = await client.get("/api/admin/logs", headers=admin_headers)
    items = [item for item in logs.json()["items"] if item["session_id"] == session["id"]]
    assert any(item["error_type"] == "challenge_detected" for item in items)


@pytest.mark.asyncio
async def test_login_required_detected(client, admin_headers, bridge) -> None:
    api_key = bridge["api_key"]
    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "__LOGIN_REQUIRED__"}],
            "stream": False,
        },
    )
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "session_needs_attention"

    sessions = await client.get("/api/admin/sessions", headers=admin_headers)
    row = next(s for s in sessions.json()["items"] if s["id"] == bridge["session"]["id"])
    assert row["status"] == "needs_attention"
    assert row["status_reason"] == "login_required"


@pytest.mark.asyncio
async def test_screenshot_health_check_and_logs(client, admin_headers, bridge, application) -> None:
    session_id = bridge["session"]["id"]
    api_key = bridge["api_key"]

    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={"model": "deepseek-web", "messages": [{"role": "user", "content": "Поиск"}], "stream": False},
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Bridge-Mode"] == "web"

    check = await client.post(f"/api/admin/sessions/{session_id}/check", headers=admin_headers)
    assert check.status_code == 200
    assert check.json()["ok"] is True

    shot = await client.get(f"/api/admin/sessions/{session_id}/screenshot", headers=admin_headers)
    assert shot.status_code == 200
    assert shot.headers["content-type"] == "image/png"
    assert shot.content[:4] == b"\x89PNG"

    await application.state.telemetry.flush()
    logs = await client.get(
        "/api/admin/logs", headers=admin_headers, params={"session_id": session_id, "mode": "web"}
    )
    assert logs.status_code == 200
    payload = logs.json()
    assert payload["total"] >= 1
    assert payload["items"][0]["status_code"] == 200
    assert payload["items"][0]["capture_source"] == "network_sse"
    assert payload["items"][0]["completion_chars"] > 0

    metrics = await client.get("/api/admin/metrics/summary", headers=admin_headers, params={"range": "1h"})
    assert metrics.status_code == 200
    assert metrics.json()["total_requests"] >= 1

    series = await client.get("/api/admin/metrics/timeseries", headers=admin_headers, params={"range": "1h"})
    assert series.status_code == 200
    assert len(series.json()["points"]) >= 1

    csv_export = await client.get("/api/admin/logs/export.csv", headers=admin_headers)
    assert csv_export.status_code == 200
    assert "requested_model" in csv_export.text
    assert "deepseek-web" in csv_export.text


@pytest.mark.asyncio
async def test_selector_hot_reload_validation(client, admin_headers) -> None:
    current = await client.get("/api/admin/selectors", headers=admin_headers)
    assert current.status_code == 200
    good_yaml = current.json()["yaml"]

    bad = await client.put("/api/admin/selectors", headers=admin_headers, json={"yaml": "version: 1\ninput: {}\n"})
    assert bad.status_code == 400

    saved = await client.put("/api/admin/selectors", headers=admin_headers, json={"yaml": good_yaml})
    assert saved.status_code == 200
    assert saved.json()["yaml"] == good_yaml

    events = await client.get("/api/admin/events", headers=admin_headers)
    assert any(e["event_type"] == "selectors_reloaded" for e in events.json())


@pytest.mark.asyncio
async def test_import_state_encrypts_value(client, admin_headers, application) -> None:
    slug = "imp-" + uuid.uuid4().hex[:8]
    created = await client.post(
        "/api/admin/sessions", headers=admin_headers, json={"slug": slug, "display_name": "Import Test"}
    )
    assert created.status_code == 201
    session_id = created.json()["id"]
    state = {"cookies": [{"name": "ds_session", "value": "secret-cookie"}], "origins": []}
    imported = await client.post(
        f"/api/admin/sessions/{session_id}/import-state",
        headers=admin_headers,
        json={"storage_state": state},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["has_storage_state"] is True

    from app.db.models import DeepSeekSession
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        row = await db.get(DeepSeekSession, session_id)
        assert row is not None
        assert row.encrypted_storage_state is not None
        assert "secret-cookie" not in row.encrypted_storage_state

    deleted = await client.delete(f"/api/admin/sessions/{session_id}", headers=admin_headers)
    assert deleted.status_code == 204


@pytest.mark.asyncio
async def test_attachments_top_level_and_content_parts(client, bridge) -> None:
    import base64

    api_key = bridge["api_key"]
    file_text = "Секретный текст из файла"
    file_b64 = base64.b64encode(file_text.encode("utf-8")).decode("ascii")

    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "Проверь файл"}],
            "attachments": [{"name": "note.txt", "mime": "text/plain", "data_base64": file_b64}],
            "stream": False,
        },
    )
    assert response.status_code == 200, response.text
    content = response.json()["choices"][0]["message"]["content"]
    assert "[Файл: note.txt]" in content
    assert file_text in content

    data_uri = "data:text/plain;base64," + file_b64
    parts_response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Что в документе?"},
                        {"type": "file", "file": {"filename": "doc.txt", "file_data": data_uri}},
                    ],
                }
            ],
            "stream": False,
        },
    )
    assert parts_response.status_code == 200, parts_response.text
    parts_content = parts_response.json()["choices"][0]["message"]["content"]
    assert "[Файл: doc.txt]" in parts_content
    assert file_text in parts_content

    invalid = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "битый файл"}],
            "attachments": [{"name": "bad.txt", "mime": "text/plain", "data_base64": "%%%notbase64"}],
        },
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] in ("invalid_attachment", "attachment_too_large")


@pytest.mark.asyncio
async def test_lone_dash_bullets_are_joined_in_non_stream_and_stream(client, bridge) -> None:
    api_key = bridge["api_key"]
    expected = "- Информация 1 ...\n- Информация 2 ..."

    response = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "__BULLETS__ список"}],
            "stream": False,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["choices"][0]["message"]["content"] == expected

    lines: list[str] = []
    async with client.stream(
        "POST",
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "__BULLETS__ стрим"}],
            "stream": True,
        },
    ) as stream_response:
        assert stream_response.status_code == 200
        async for line in stream_response.aiter_lines():
            if line.strip():
                lines.append(line)
    streamed_content, _reasoning, done, finish_reason = _parse_sse(lines)
    assert done is True
    assert finish_reason == "stop"
    assert streamed_content == expected


@pytest.mark.asyncio
async def test_requests_without_conversation_header_share_one_chat(client, bridge) -> None:
    api_key = bridge["api_key"]
    first = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={"model": "deepseek-chat", "messages": [{"role": "user", "content": "Первый вопрос"}], "stream": False},
    )
    assert first.status_code == 200, first.text
    conversation_id = first.headers["X-Bridge-Conversation-Id"]
    assert first.json()["choices"][0]["message"]["content"] == "Ответ DeepSeek: Первый вопрос"

    # No X-Conversation-Id header, but the same token + IP reuses the same chat.
    second = await client.post(
        "/v1/chat/completions",
        headers=_auth(api_key),
        json={
            "model": "deepseek-chat",
            "messages": [
                {"role": "user", "content": "Первый вопрос"},
                {"role": "assistant", "content": "Ответ DeepSeek: Первый вопрос"},
                {"role": "user", "content": "Второй вопрос"},
            ],
            "stream": False,
        },
    )
    assert second.status_code == 200, second.text
    assert second.headers["X-Bridge-Conversation-Id"] == conversation_id
    assert second.json()["choices"][0]["message"]["content"] == "Ответ DeepSeek: Второй вопрос"

    # Explicit X-New-Chat starts a new DeepSeek chat and sends the full prompt.
    third = await client.post(
        "/v1/chat/completions",
        headers={**_auth(api_key), "X-New-Chat": "1"},
        json={
            "model": "deepseek-chat",
            "messages": [
                {"role": "user", "content": "Первый вопрос"},
                {"role": "assistant", "content": "Ответ DeepSeek: Первый вопрос"},
                {"role": "user", "content": "Третий вопрос"},
            ],
            "stream": False,
        },
    )
    assert third.status_code == 200, third.text
    assert third.headers["X-Bridge-Conversation-Id"] == conversation_id
    content = third.json()["choices"][0]["message"]["content"]
    assert "Первый вопрос" in content
    assert "Третий вопрос" in content


@pytest.mark.asyncio
async def test_global_rate_limit_protects_account(client, bridge, application) -> None:
    api_key = bridge["api_key"]
    settings = application.state.settings
    old_rpm = settings.global_rate_limit_rpm
    settings.global_rate_limit_rpm = 2
    application.state.rate_limiter.reset()
    try:
        for text in ("раз", "два"):
            ok = await client.post(
                "/v1/chat/completions",
                headers=_auth(api_key),
                json={"model": "deepseek-chat", "messages": [{"role": "user", "content": text}]},
            )
            assert ok.status_code == 200, ok.text

        third = await client.post(
            "/v1/chat/completions",
            headers=_auth(api_key),
            json={"model": "deepseek-chat", "messages": [{"role": "user", "content": "три"}]},
        )
        assert third.status_code == 429
        error = third.json()["error"]
        assert error["code"] == "rate_limit_exceeded"
        assert "Global request limit exceeded" in error["message"]
        assert int(third.headers["Retry-After"]) >= 1
    finally:
        settings.global_rate_limit_rpm = old_rpm
        application.state.rate_limiter.reset()


@pytest.mark.asyncio
async def test_unknown_model_and_rate_limit(client, admin_headers) -> None:
    session = await create_and_start_session(client, admin_headers)
    limited = await create_api_token(client, admin_headers, name="rl", rpm_limit=2, rpd_limit=100)
    try:
        unknown = await client.post(
            "/v1/chat/completions",
            headers=_auth(limited["token"]),
            json={"model": "gpt-4o", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert unknown.status_code == 404
        assert unknown.json()["error"]["code"] == "model_not_found"

        for text in ("раз", "два"):
            ok = await client.post(
                "/v1/chat/completions",
                headers=_auth(limited["token"]),
                json={"model": "deepseek-chat", "messages": [{"role": "user", "content": text}]},
            )
            assert ok.status_code == 200, ok.text

        third = await client.post(
            "/v1/chat/completions",
            headers=_auth(limited["token"]),
            json={"model": "deepseek-chat", "messages": [{"role": "user", "content": "три"}]},
        )
        assert third.status_code == 429
        assert third.json()["error"]["code"] == "rate_limit_exceeded"
        assert int(third.headers["Retry-After"]) >= 1
    finally:
        await client.post(f"/api/admin/sessions/{session['id']}/stop", headers=admin_headers)
        await client.delete(f"/api/admin/sessions/{session['id']}", headers=admin_headers)
        await client.delete(f"/api/admin/tokens/{limited['id']}", headers=admin_headers)
        await asyncio.sleep(0.05)
