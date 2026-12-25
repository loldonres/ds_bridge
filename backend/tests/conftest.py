"""Shared pytest fixtures: local mock DeepSeek SPA + HTTP server, temp DB, app client."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
MOCK_HTML_PATH = FIXTURES_DIR / "mock_deepseek.html"
TMP_DIR = Path(tempfile.mkdtemp(prefix="dsb_test_"))
DB_PATH = (TMP_DIR / "test.db").as_posix()
ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "test-admin-password"


# ---------------------------------------------------------------------------
# Mock DeepSeek server (SSE completion + SPA page)
# ---------------------------------------------------------------------------
def _chunks(text: str, size: int = 5) -> list[str]:
    """Cumulative prefixes of text, ending with the full text."""
    if not text:
        return []
    parts = [text[:i] for i in range(size, len(text), size)]
    parts.append(text)
    return parts


class _MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_html(self, path: Path) -> None:
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/mock_deepseek.html") or self.path == "/":
            self._send_html(MOCK_HTML_PATH)
            return
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.startswith("/api/v0/chat/completion"):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            payload = {}
        prompt = str(payload.get("prompt", ""))
        mode = str(payload.get("mode", "chat"))
        text_prompt = prompt if len(prompt) <= 400 else prompt[:400] + "..."

        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def send(event: str | None, obj: dict) -> None:
            if event:
                self.wfile.write(f"event: {event}\n".encode())
            self.wfile.write(f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()

        def pieces(text: str, size: int = 4) -> list[str]:
            return [text[i : i + size] for i in range(0, len(text), size)]

        try:
            # Real chat.deepseek.com JSON-patch SSE protocol.
            send("ready", {"request_message_id": 1, "response_message_id": 2, "model_type": "default"})
            send(None, {"v": {"response": {"message_id": 2, "fragments": [], "status": "WIP"}}})

            if mode == "reasoner":
                send(None, {"p": "response/fragments", "o": "APPEND", "v": [{"id": 1, "type": "THINK", "content": ""}]})
                reasoning = "Размышляю над запросом шаг за шагом. " + text_prompt
                first = True
                for piece in pieces(reasoning):
                    if first:
                        send(None, {"p": "response/fragments/-1/content", "o": "APPEND", "v": piece})
                        first = False
                    else:
                        # No p/o: path and operation are inherited, like on the real site.
                        send(None, {"v": piece})
                    time.sleep(0.012)
                # Service patch: must never leak into the answer text.
                send(None, {"p": "response/thinking_elapsed_secs", "o": "SET", "v": 1.25})

            if mode == "web" or "__SEARCH_UI__" in prompt:
                send(
                    None,
                    {
                        "p": "response/fragments",
                        "o": "APPEND",
                        "v": [{"id": 90, "type": "SEARCH", "content": "Поиск в интернете..."}],
                    },
                )
                time.sleep(0.012)

            if "__BULLETS__" in prompt:
                content = "-\nИнформация 1 ...\n-\nИнформация 2 ..."
            elif "__CODE__" in prompt:
                content = 'Вот код:\n```python\nprint("hi")\n```\nГотово.'
            else:
                content = f"Ответ DeepSeek: {text_prompt}"
            fragment_id = 2 if mode == "reasoner" else 1
            send(
                None,
                {"p": "response/fragments", "o": "APPEND", "v": [{"id": fragment_id, "type": "RESPONSE", "content": ""}]},
            )
            first = True
            for piece in pieces(content):
                if first:
                    send(None, {"p": "response/fragments/-1/content", "o": "APPEND", "v": piece})
                    first = False
                else:
                    send(None, {"v": piece})
                time.sleep(0.012)

            send(None, {"p": "response/status", "o": "SET", "v": "FINISHED"})
            if "__HOLD_OPEN__" in prompt:
                # Emulate a server that keeps the HTTP stream open after FINISHED.
                time.sleep(3.0)
            send("title", {"content": "Заголовок чата"})
            send("close", {"click_behavior": "none", "auto_resume": False})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def _start_mock_server() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="mock-deepseek-server")
    thread.start()
    return server, f"http://127.0.0.1:{port}/mock_deepseek.html"


_mock_server, _MOCK_URL = _start_mock_server()

# Environment MUST be configured before importing the application.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{DB_PATH}"
os.environ["JWT_SECRET"] = "test-jwt-secret-" + uuid.uuid4().hex
os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["ADMIN_EMAIL"] = ADMIN_EMAIL
os.environ["ADMIN_PASSWORD"] = ADMIN_PASSWORD
os.environ["DEEPSEEK_BASE_URL"] = _MOCK_URL
os.environ["PLAYWRIGHT_HEADLESS"] = "true"
os.environ["MAX_QUEUE_SIZE"] = "50"
os.environ["QUEUE_TIMEOUT_SECONDS"] = "20"
os.environ["DEFAULT_SESSION_COOLDOWN_SECONDS"] = "0.05"
os.environ["GENERATION_TIMEOUT_SECONDS"] = "30"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["REDIS_URL"] = ""

from app.main import create_app  # noqa: E402


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:  # noqa: ARG001
    global _mock_server
    try:
        _mock_server.shutdown()
        _mock_server.server_close()
    except Exception:
        pass
    try:
        from app.db.session import engine

        asyncio.run(engine.dispose())
    except Exception:
        pass
    shutil.rmtree(TMP_DIR, ignore_errors=True)


@pytest.fixture
async def application():
    app = create_app()
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def client(application):
    transport = httpx.ASGITransport(app=application)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
async def admin_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/api/admin/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def create_api_token(
    client: httpx.AsyncClient,
    admin_headers: dict[str, str],
    *,
    name: str = "test-token",
    allowed_models: list[str] | None = None,
    rpm_limit: int = 500,
    rpd_limit: int = 10000,
) -> dict[str, Any]:
    response = await client.post(
        "/api/admin/tokens",
        headers=admin_headers,
        json={
            "name": name,
            "rpm_limit": rpm_limit,
            "rpd_limit": rpd_limit,
            "allowed_models": allowed_models,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def create_and_start_session(
    client: httpx.AsyncClient, admin_headers: dict[str, str], *, cooldown: float = 0.05
) -> dict[str, Any]:
    slug = "s-" + uuid.uuid4().hex[:8]
    response = await client.post(
        "/api/admin/sessions",
        headers=admin_headers,
        json={"slug": slug, "display_name": f"Mock {slug}", "cooldown_seconds": cooldown},
    )
    assert response.status_code == 201, response.text
    session = response.json()
    start = await client.post(f"/api/admin/sessions/{session['id']}/start", headers=admin_headers)
    assert start.status_code == 200, start.text
    data = start.json()
    assert data["ok"] is True, data
    assert data["session"]["status"] == "ready", data
    return data["session"]


@pytest.fixture
async def bridge(client: httpx.AsyncClient, admin_headers: dict[str, str]):
    """Started mock session + fresh API token."""
    session = await create_and_start_session(client, admin_headers)
    token = await create_api_token(client, admin_headers, name="e2e")
    try:
        yield {"session": session, "token": token, "api_key": token["token"]}
    finally:
        await client.post(f"/api/admin/sessions/{session['id']}/stop", headers=admin_headers)
        await client.delete(f"/api/admin/sessions/{session['id']}", headers=admin_headers)
        await client.delete(f"/api/admin/tokens/{token['id']}", headers=admin_headers)
        # Allow Playwright teardown to finish before the event loop closes.
        await asyncio.sleep(0.05)
