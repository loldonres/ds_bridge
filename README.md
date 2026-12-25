<p align="center">
  <img src="frontend/public/favicon-256.png" width="96" alt="DeepSeek Bridge logo">
</p>

<h1 align="center">DeepSeek Web-to-API Bridge</h1>

<p align="center">Use a personal <a href="https://chat.deepseek.com">chat.deepseek.com</a> session as an OpenAI-compatible API and a Telegram bot — locally, with a web dashboard and a Windows setup app.</p>

<p align="center">
  <a href="README.ru.md">Русская документация</a> ·
  <a href="#quick-start-windows">Quick start</a> ·
  <a href="#api">API</a> ·
  <a href="#telegram-bot">Telegram bot</a> ·
  <a href="#configuration">Configuration</a>
</p>

---

> **Scope and limitations.** This project automates the DeepSeek web chat through Playwright in a **human-in-the-loop** setup. It does not solve captchas, brute-force credentials or bypass anti-fraud checks: the first login and any security challenge are completed manually in a visible browser. Web automation may conflict with the provider's Terms of Service and can break when the DeepSeek UI changes — selectors are kept in `backend/app/bridge/selectors.yaml` and can be edited from the dashboard without restarting.

## Features

- **OpenAI-compatible API** — `GET /v1/models`, `POST /v1/chat/completions`; both `stream: false` and `stream: true` (SSE chunks, `[DONE]`).
- **Three modes** — `deepseek-chat` (regular chat), `deepseek-reasoner` (DeepThink, reasoning returned in `reasoning_content`), `deepseek-web` (search enabled).
- **Persistent chats** — without extra headers, all requests from one API token and one client IP share a single DeepSeek chat; a new chat is created only when `X-New-Chat: 1` is sent (or “New chat” is clicked in Playground). `X-Conversation-Id` explicitly continues a specific conversation.
- **Account protection** — per-token RPM/RPD limits plus global RPM/RPH/RPD limits shared by all API clients and the Telegram bot (defaults: 20/min, 200/hour, 500/day). Protected requests return `429` with `Retry-After` and never reach DeepSeek.
- **Attachments** — files can be sent via `attachments` (`name`, `mime`, `data_base64`), OpenAI content parts (`file` / `image_url` data URIs), or attached in Playground. Native upload input is used when available; text attachments fall back to inline prompt text.
- **Manual session intervention** — when DeepSeek shows a captcha or login screen, a visible Chromium window with a small control tab lets you complete it and save the refreshed encrypted session without restarting the bot or API.
- **Telegram bot** — text, photos, documents, replies, group mentions, inline mode (optional), per-user persistent chats, `/new`, `/summary`, `/model`, `/prompt`, `/help`. The bot UI follows the user's Telegram language (Russian or English) and survives restarts.
- **Web dashboard** — overview metrics and charts, session management, API tokens, selector editor, request logs with CSV export, Playground. Material Design 3 themes (5 palettes, including a dark one) and Russian/English UI.
- **DS Bridge Setup for Windows** — a small C / Win32 app (WebView2) with a Material Design 3 web UI: start/stop Backend, embedded dashboard, `.env` editor with key generation and validation, request-limit settings, 9-section user guide, hidden `pytest`/`ruff` diagnostics, and one-click Telegram bot launch with automatic `aiogram`/`openai` installation. Russian/English UI.
- **Response capture** — network SSE interception first (`network_sse`), DOM fallback second (`dom_fallback`) with cleaning of code blocks, UI buttons and hidden nodes.
- **Security** — API tokens are stored only as SHA-256 hashes; DeepSeek `storage_state` is encrypted with Fernet; admin access uses JWT + bcrypt; prompts are not written to logs.

## Architecture

```mermaid
flowchart LR
    Client["API client / Telegram bot"] -->|"Bearer ds_live_..."| API["FastAPI /v1"]
    API --> Limits["Token + global rate limits"]
    Limits --> Pool["Session pool & queue"]
    Pool --> Worker["Playwright worker"]
    Worker --> DS["chat.deepseek.com"]
    API --> DB[("SQLite / PostgreSQL")]
    Panel["Web dashboard (React)"] -->|"/api/admin (JWT)"| API
    Setup["DS Bridge Setup (C + WebView2)"] -->|"starts & logs"| API
```

Request flow:

1. Bearer token authentication (`SHA-256` + `hmac.compare_digest`, active flag, expiry).
2. Per-token limit, then global limit; failures return `429` with `Retry-After`.
3. Model mode resolution (`chat` / `reasoner` / `web`).
4. Conversation lookup: persistent per-token/IP chat, explicit `X-Conversation-Id`, or new chat with `X-New-Chat: 1`.
5. Wait for a free worker in the pool queue (bounded by `MAX_QUEUE_SIZE` and `QUEUE_TIMEOUT_SECONDS`).
6. Worker opens the chat URL or creates a new chat, toggles DeepThink/Search, fills the prompt, attaches files and sends.
7. Response is captured from the network stream or the DOM; `stream: true` forwards deltas immediately.
8. Worker returns to the pool with cooldown; telemetry is written asynchronously.

## Repository layout

```text
backend/                 FastAPI app, Playwright bridge, Telegram bot, tests
  app/api/               /v1 OpenAI-compatible and /api/admin endpoints
  app/bridge/            worker, pool, SSE parser, manual session, selectors.yaml
  app/services/          bridge, token, session and metrics logic
  app/telegram_bot/      aiogram bot
  tests/                 pytest suite with a local mock DeepSeek SPA and SSE server
frontend/                React + TypeScript + Vite + Tailwind dashboard
setup_tool/              Windows setup app: main.c, ui/, build.bat, WebView2 SDK
packaging/               Portable single-file launcher and PyInstaller spec
.github/workflows/       CI: builds portable Windows / Linux / macOS releases
.env.example             Configuration template
docker-compose.yml       Optional Docker deployment
README.md                English documentation
README.ru.md             Russian documentation
```

## Portable builds

Prebuilt single-file executables are published on the [Releases](https://github.com/loldonres/ds_bridge/releases) page:

| Platform | Asset |
| :--- | :--- |
| Windows x64 | `ds-bridge-windows-x64.exe` |
| Linux x64 | `ds-bridge-linux-x64` |
| Linux arm64 | `ds-bridge-linux-arm64` |
| macOS x64 (Intel) | `ds-bridge-macos-x64` |
| macOS arm64 (Apple Silicon) | `ds-bridge-macos-arm64` |

Each file bundles Python, all backend/bot dependencies, the dashboard and the Playwright driver — no Python or Node.js installation is required. Run it:

```bash
./ds-bridge-windows-x64.exe          # Windows: double-click works too
./ds-bridge-linux-x64
./ds-bridge-macos-arm64
```

On first launch the executable creates a `.env` with generated `JWT_SECRET`, `ENCRYPTION_KEY` and a random admin password next to itself (or in `DSB_HOME`), starts the server at `http://127.0.0.1:8000/` and opens the dashboard in your browser. The console prints the admin login. Runtime data (SQLite DB, logs, optional browser downloads) stays in the same folder.

- `ds-bridge --help` — list commands: `serve` (default), `bot`, `login`, `install-browser`.
- `ds-bridge bot --token 123456:ABC... --api-key ds_live_...` — run the Telegram bot from the same executable.
- `ds-bridge login --session ds-main` — sign in to DeepSeek once and save the encrypted session.
- `ds-bridge install-browser` — download Playwright Chromium into `browsers/` if no system Chrome/Edge/Chromium is available (Windows usually has Edge; the app falls back to it automatically). On Linux, Playwright may also need system libraries: `sudo python -m playwright install-deps chromium` from a regular checkout or the equivalent distro packages.
- `DSB_HOME=/path/to/folder` overrides the data directory; `DSB_NO_BROWSER=1` disables auto-opening the browser.

Build and release are automated by `.github/workflows/release.yml` (PyInstaller on Windows, Ubuntu 22.04 x64/arm64, macOS Intel and Apple Silicon). To build locally for the current OS:

```bash
python -m pip install -e "./backend[dev,bot]" pyinstaller==6.22.3
python -m PyInstaller --noconfirm --clean --distpath release packaging/ds_bridge.spec
```

## Quick start (Windows)

Requirements: Windows 10/11 x64, Python 3.12+, Node.js 20+, Microsoft Edge WebView2 Runtime (included in Windows 11 and most Windows 10 installations).

### 1. Build the backend environment and dashboard

```powershell
cd D:\deepseek-web-bridge\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pip install -e ".[bot]"   # optional, for the Telegram bot

cd ..\frontend
npm install
npm run build
```

### 2. Configure

Copy `.env.example` to `backend\.env` and set at least:

- `ADMIN_EMAIL`, `ADMIN_PASSWORD` — dashboard login;
- `JWT_SECRET` — random string of 32+ characters;
- `ENCRYPTION_KEY` — a valid Fernet key:
  ```powershell
  .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```
- `GLOBAL_RATE_LIMIT_RPM` / `RPH` / `RPD` — optional global caps (defaults 20 / 200 / 500).

### 3. Sign in to DeepSeek once

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.bridge.login_helper --session ds-main
```

A Chromium window opens. Sign in to your DeepSeek account, complete any checks, then press Enter in the terminal. The session state is encrypted and stored in `backend\data\bridge.db`.

### 4. Start the backend

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`, sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`, open **Sessions**, start `ds-main` (status must become `ready`), then create a `ds_live_...` token in **API tokens**.

### 5. Or use DS Bridge Setup

```powershell
D:\deepseek-web-bridge\setup_tool\bin\DSBridgeSetup.exe
```

The setup app starts/stops the backend, embeds the dashboard, edits `backend\.env`, protects the account with request limits, opens the DeepSeek login window, runs diagnostics and launches the Telegram bot. To rebuild it:

```bat
cd setup_tool
build.bat
```

Requires MinGW-w64 gcc (`C:\Qt\Tools\mingw1310_64\bin` by default in `build.bat`), `setup_tool\include\WebView2.h` and `setup_tool\bin\WebView2Loader.dll` from the `Microsoft.Web.WebView2` NuGet package (1.0.4402.50).

### Linux / macOS

The Python backend, frontend and Telegram bot are cross-platform; only `setup_tool` is Windows-specific:

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m playwright install chromium
cp ../.env.example .env   # edit values
python -m app.bridge.login_helper --session ds-main
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Configuration

All settings live in `backend\.env` (see `.env.example`). Important variables:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_HOST` / `APP_PORT` | `0.0.0.0` / `8000` | Backend bind address. Setup tool uses `127.0.0.1`. |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | `admin@example.com` / `change-me-strong-password` | Dashboard and admin API credentials. |
| `JWT_SECRET` | — | Secret for admin JWT tokens. |
| `ENCRYPTION_KEY` | — | Fernet key for `storage_state` and other secrets. |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/bridge.db` | SQLAlchemy async URL (PostgreSQL supported). |
| `DEEPSEEK_BASE_URL` | `https://chat.deepseek.com` | DeepSeek base URL (can point to the test mock). |
| `PLAYWRIGHT_HEADLESS` | `true` | Run Chromium headless. |
| `MAX_QUEUE_SIZE` | `50` | Maximum queued requests. |
| `QUEUE_TIMEOUT_SECONDS` | `60` | Queue wait timeout. |
| `DEFAULT_SESSION_COOLDOWN_SECONDS` | `2.0` | Default delay between requests for a session. |
| `GENERATION_TIMEOUT_SECONDS` | `120` | Maximum generation wait time. |
| `GLOBAL_RATE_LIMIT_RPM` | `20` | Global requests per minute (all clients and bot). |
| `GLOBAL_RATE_LIMIT_RPH` | `200` | Global requests per hour. |
| `GLOBAL_RATE_LIMIT_RPD` | `500` | Global requests per day. |
| `REDIS_URL` | empty | Optional Redis for shared rate limiting. |
| `CORS_ORIGINS` | localhost dev origins | Allowed CORS origins. |

`PLAYWRIGHT_BROWSERS_PATH` is read from the environment if you install browsers to a custom directory; the setup tool stores it in `setup_tool\bridge_setup.ini`.

## API

Base URL: `http://127.0.0.1:8000/v1` · API key: `ds_live_...` created in the dashboard.

### curl

```bash
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer ds_live_your_key" \
  -H "Content-Type: application/json" \
  -d '{"model":"deepseek-chat","messages":[{"role":"user","content":"Hello!"}],"stream":false}'
```

### Python (openai SDK)

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8000/v1", api_key="ds_live_your_key")

answer = client.chat.completions.create(
    model="deepseek-chat",
    messages=[{"role": "user", "content": "Hello!"}],
)
print(answer.choices[0].message.content)

stream = client.chat.completions.create(
    model="deepseek-reasoner",
    messages=[{"role": "user", "content": "Explain async/await vs threads."}],
    stream=True,
)
for chunk in stream:
    if not chunk.choices:
        continue
    delta = chunk.choices[0].delta
    if getattr(delta, "reasoning_content", None):
        print("[think]", delta.reasoning_content, end="")
    if delta.content:
        print(delta.content, end="")
```

### Conversations and new chats

```bash
# All requests with this token from this IP go to one DeepSeek chat automatically.
# Continue an explicit conversation:
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer ds_live_..." -H "Content-Type: application/json" \
  -H "X-Conversation-Id: <uuid>" \
  -d '{"model":"deepseek-chat","messages":[{"role":"user","content":"Tell me more"}]}'

# Explicitly start a new DeepSeek chat:
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer ds_live_..." -H "Content-Type: application/json" \
  -H "X-New-Chat: 1" \
  -d '{"model":"deepseek-chat","messages":[{"role":"user","content":"New topic"}]}'
```

Response headers: `X-Bridge-Request-Id`, `X-Bridge-Session`, `X-Bridge-Mode`, `X-Bridge-Source` (`network_sse` / `dom_fallback`; `auto` for streaming), `X-Bridge-Queue-Wait-Ms`, `X-Bridge-Conversation-Id`.

Errors use the OpenAI envelope `{"error": {"message", "type", "param", "code"}}`. Typical codes: `invalid_api_key` (401), `model_not_found` (404), `rate_limit_exceeded` (429, per-token or global limit), `queue_full` (429), `session_needs_attention` (503 — login/captcha required), `queue_timeout` (503), `bridge_error` (502).

Admin API (`/api/admin`, JWT): sessions, tokens, selectors, logs (`/logs`, `/logs/export.csv`), events and metrics (`/metrics/summary`, `/metrics/timeseries`). Interactive docs: `http://127.0.0.1:8000/docs`.

## Admin dashboard

Served by the backend at `http://127.0.0.1:8000/` (built `frontend/dist`), or via `npm run dev` in `frontend/` during development.

- **Overview** — requests, errors, success rate, TTFT, latency, queue wait, model modes, events.
- **Sessions** — start/stop/check DeepSeek sessions, cooldown, manual login/captcha, screenshot, `storage_state` import, delete.
- **API tokens** — create `ds_live_...` keys with RPM/RPD limits and allowed models; full token displayed once.
- **Selectors** — edit `selectors.yaml` with validation and hot reload.
- **Logs** — request log with filters and CSV export.
- **Playground** — test tokens/models, stream responses, attach files, clear messages or start a new chat.

The dashboard supports Russian and English (language switcher in the sidebar) and five MD3 themes: Emerald, Indigo, Amber, Sakura, Graphite (dark).

## Telegram bot

1. Create a bot via [@BotFather](https://t.me/BotFather) with `/newbot` and copy the token.
2. **Group mentions:** by default Telegram Privacy Mode only delivers commands and replies to bots in groups. To let the bot answer `@mentions` and plain messages, send @BotFather `/setprivacy` → select the bot → **Disable**, then remove and re-add the bot to the group (or make it a group administrator). On startup the bot checks `can_read_all_group_messages` and logs a warning when Privacy Mode is on.
3. Optional: `/setinline` for inline mode.
4. In the dashboard create a `ds_live_...` token.
5. In DS Bridge Setup open **Telegram bot**, paste the bot token and API key, optionally adjust model and system prompt, and click **Start bot**.

```powershell
# Manual launch
cd backend
.\.venv\Scripts\python.exe -m app.telegram_bot.bot --token 123456:ABC... --api-key ds_live_... --model deepseek-chat
```

Behaviour:

- Replies to the triggering message; accepts text, photos and documents (up to 10 MB).
- In groups reacts to its name (with or without `@`) or to replies to its messages, once Privacy Mode is disabled/admin; replies to other people's messages include both texts with author markers so the model does not mix them up.
- Every user has an independent persistent chat: all messages go to one DeepSeek chat until the user sends `/new`. The state (conversation id + history) is kept in `backend\data\telegram_sessions.json` and survives restarts.
- Commands: `/new` (`/reset`) — new chat, `/summary` (`/recap`) — recap of recent chat activity, `/model`, `/prompt`, `/help`.
- The bot's replies follow the user's Telegram interface language (Russian or English).
- Service messages in groups are ignored; unsupported private messages get a short hint.
- Long answers are split into 4000-character parts. Logs go to `logs\telegram_bot.log`.

## Tests and quality

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q      # 62 tests, includes Playwright E2E against a local mock DeepSeek
.\.venv\Scripts\python.exe -m ruff check app tests
```

The test suite spins up a mock DeepSeek SPA and JSON-patch SSE server (`tests/conftest.py`, `tests/fixtures/mock_deepseek.html`) and a temporary SQLite database, so no real account is needed. For a manual mock setup run `python tests/mock_server.py --port 8777` and point `DEEPSEEK_BASE_URL` to `http://127.0.0.1:8777/mock_deepseek.html`.

## Docker (optional)

```bash
cp .env.example .env    # edit secrets
docker compose up --build
# API: http://localhost:8000/v1 · dashboard: http://localhost:8080
```

## Project documentation

- [README.ru.md](README.ru.md) — полная русская документация (архитектура, API, отладка, нагрузочный тест).
- [setup_tool/README.md](setup_tool/README.md) — детали DS Bridge Setup.

## Security and responsible use

- Do not commit `backend\.env`, `backend\data\`, `logs\` or `setup_tool\bridge_setup.ini` — they contain secrets, session cookies, tokens and chat history.
- API tokens are stored only as SHA-256 hashes; `storage_state` is encrypted with `ENCRYPTION_KEY`. Changing `ENCRYPTION_KEY` requires signing in to DeepSeek again.
- The API is intended for local use. Do not expose port 8000 to the internet without authentication and network protection.
- Keep the global rate limits at reasonable values to reduce the risk of restrictions or a ban on your DeepSeek account.
- Captchas and security checks are completed manually. The project does not bypass them and is not affiliated with DeepSeek.
- Use the bridge in accordance with DeepSeek's Terms of Service; you are responsible for your own account and usage.

## License

MIT — see [LICENSE](LICENSE).
