"""Standalone mock DeepSeek server for local experiments and load tests.

Usage:
    python tests/mock_server.py --port 8777

Then start the backend with:
    set DEEPSEEK_BASE_URL=http://127.0.0.1:8777/mock_deepseek.html
and start a session from the dashboard. The mock imitates the DeepSeek SPA and
streams SSE completions so the bridge can be exercised without a real account.
"""

from __future__ import annotations

import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MOCK_HTML_PATH = Path(__file__).resolve().parent / "fixtures" / "mock_deepseek.html"


def _chunks(text: str, size: int = 8) -> list[str]:
    if not text:
        return []
    parts = [text[:i] for i in range(size, len(text), size)]
    parts.append(text)
    return parts


class MockDeepSeekHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/mock_deepseek.html") or self.path == "/":
            body = MOCK_HTML_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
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
        def send(event, obj):
            if event:
                self.wfile.write(f"event: {event}\n".encode())
            self.wfile.write(f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode())
            self.wfile.flush()

        def pieces(text, size=5):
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
                        send(None, {"v": piece})
                    time.sleep(0.02)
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
                time.sleep(0.02)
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
                time.sleep(0.02)
            send(None, {"p": "response/status", "o": "SET", "v": "FINISHED"})
            send("title", {"content": "Заголовок чата"})
            send("close", {"click_behavior": "none", "auto_resume": False})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock DeepSeek server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8777)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), MockDeepSeekHandler)
    print(f"Mock DeepSeek is running at http://{args.host}:{args.port}/mock_deepseek.html")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
