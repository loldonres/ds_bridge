<p align="center">
  <img src="frontend/public/favicon-256.png" width="96" alt="DeepSeek Bridge logo">
</p>

<h1 align="center">DeepSeek Web-to-API Bridge</h1>

<p align="center">Личная веб-сессия <a href="https://chat.deepseek.com">chat.deepseek.com</a> как OpenAI-совместимый API и Telegram-бот — локально, с веб-панелью и Windows-сетапником.</p>

<p align="center">
  <a href="README.md">English documentation</a> ·
  <a href="#быстрый-старт-windows">Быстрый старт</a> ·
  <a href="#api">API</a> ·
  <a href="#telegram-бот">Telegram-бот</a> ·
  <a href="#настройка">Настройка</a>
</p>

---

> **Важно.** Проект автоматизирует веб-чат DeepSeek через Playwright в режиме **human-in-the-loop**. Он не решает капчу, не подбирает пароли и не обходит проверки безопасности: первый вход и любые проверки выполняются вручную в видимом браузере. Автоматизация может расходиться с условиями использования DeepSeek и ломаться при обновлении вёрстки — селекторы вынесены в `backend/app/bridge/selectors.yaml` и редактируются из панели без перезапуска.

## Возможности

- **OpenAI-совместимый API** — `GET /v1/models`, `POST /v1/chat/completions`, режимы `stream: false` и `stream: true` (SSE).
- **Три модели** — `deepseek-chat`, `deepseek-reasoner` (DeepThink, рассуждения в `reasoning_content`), `deepseek-web` (поиск).
- **Постоянные чаты** — без дополнительных заголовков все запросы одного API-токена с одного IP идут в один чат DeepSeek; новый чат создаётся только по `X-New-Chat: 1` (или кнопкой «Новый чат» в Playground). `X-Conversation-Id` явно продолжает выбранный диалог.
- **Защита аккаунта** — лимиты RPM/RPD на токен и общие глобальные лимиты RPM/RPH/RPD для всех клиентов и Telegram-бота вместе (по умолчанию 20/мин, 200/час, 500/сутки). При превышении — `429` с `Retry-After`, запрос не уходит в DeepSeek.
- **Вложения** — поле `attachments`, OpenAI content parts (`file` / `image_url` с data URI) или кнопка «Файлы» в Playground.
- **Ручное вмешательство** — при капче или экране входа открывается видимый Chromium с вкладкой управления; после решения капчи сессия сохраняется и переподключается без перезапуска API и бота.
- **Telegram-бот** — текст, фото, документы, реплаи, упоминания в группах, инлайн-режим (опционально), постоянный чат на пользователя, `/new`, `/summary`, `/model`, `/prompt`, `/help`. Язык ответов бота — по языку интерфейса Telegram пользователя (русский или английский); состояние переживает перезапуск.
- **Веб-панель** — обзор с графиками, сессии, API-токены, редактор селекторов, логи с экспортом CSV, Playground. Пять тем Material Design 3 (включая тёмную), русский/английский интерфейс.
- **DS Bridge Setup (Windows)** — приложение на C / Win32 + WebView2 с web-UI: запуск/остановка Backend, встроенная панель, редактор `.env` с генерацией ключей и валидацией, блок лимитов запросов, инструкция из 9 разделов, скрытые `pytest`/`ruff`, запуск Telegram-бота с установкой `aiogram`/`openai`. Русский/английский интерфейс.
- **Безопасность** — API-токены хранятся только как SHA-256 хэш; `storage_state` шифруется Fernet; админка — JWT + bcrypt; промпты не пишутся в логи.

## Архитектура

```mermaid
flowchart LR
    Client["API-клиент / Telegram-бот"] -->|"Bearer ds_live_..."| API["FastAPI /v1"]
    API --> Limits["Лимиты токена и глобальные"]
    Limits --> Pool["Пул сессий и очередь"]
    Pool --> Worker["Playwright-воркер"]
    Worker --> DS["chat.deepseek.com"]
    API --> DB[("SQLite / PostgreSQL")]
    Panel["Веб-панель (React)"] -->|"/api/admin (JWT)"| API
    Setup["DS Bridge Setup (C + WebView2)"] -->|"запуск и логи"| API
```

1. Авторизация по `Bearer ds_live_...` (SHA-256 + сравнение, флаг активности, срок действия).
2. Лимит токена, затем глобальный лимит; при превышении — `429` + `Retry-After`.
3. Определение режима модели (`chat` / `reasoner` / `web`).
4. Поиск диалога: постоянный чат токена/IP, явный `X-Conversation-Id` или новый чат по `X-New-Chat: 1`.
5. Ожидание свободного воркера в очереди (`MAX_QUEUE_SIZE`, `QUEUE_TIMEOUT_SECONDS`).
6. Воркер открывает чат или создаёт новый, переключает DeepThink/Search, вставляет текст, прикрепляет файлы и отправляет.
7. Ответ перехватывается из сети или DOM; `stream: true` передаёт дельты сразу.
8. Воркер возвращается в пул с паузой, телеметрия пишется асинхронно.

## Структура репозитория

```text
backend/                 FastAPI, Playwright-мост, Telegram-бот, тесты
  app/api/               /v1 (OpenAI-совместимый) и /api/admin
  app/bridge/            worker, pool, SSE-парсер, ручная сессия, selectors.yaml
  app/services/          логика моста, токенов, сессий, метрик
  app/telegram_bot/      бот на aiogram
  tests/                 pytest с локальным mock DeepSeek SPA и SSE-сервером
frontend/                React + TypeScript + Vite + Tailwind
setup_tool/              Windows-сетапник: main.c, ui/, build.bat, WebView2 SDK
packaging/               Точка входа portable-сборки и spec PyInstaller
.github/workflows/       CI: portable-сборки для Windows / Linux / macOS
.env.example             Шаблон конфигурации
docker-compose.yml       Опциональный Docker-запуск
README.md                Документация на английском
README.ru.md             Этот файл
```

## Portable-сборки

Готовые однофайловые сборки публикуются в разделе [Releases](https://github.com/loldonres/ds_bridge/releases):

| Платформа | Файл |
| :--- | :--- |
| Windows x64 | `ds-bridge-windows-x64.exe` |
| Linux x64 | `ds-bridge-linux-x64` |
| Linux arm64 | `ds-bridge-linux-arm64` |
| macOS x64 (Intel) | `ds-bridge-macos-x64` |
| macOS arm64 (Apple Silicon) | `ds-bridge-macos-arm64` |

Внутри каждого файла — Python, все зависимости backend/бота, веб-панель и Playwright-драйвер; Python и Node.js устанавливать не нужно. Запуск:

```bash
./ds-bridge-windows-x64.exe          # Windows: можно просто двойным кликом
./ds-bridge-linux-x64
./ds-bridge-macos-arm64
```

При первом запуске рядом с файлом (или в `DSB_HOME`) создаётся `.env` со случайными `JWT_SECRET`, `ENCRYPTION_KEY` и паролем администратора, сервер стартует на `http://127.0.0.1:8000/` и открывает панель в браузере. Логин администратора печатается в консоли. Данные (SQLite, логи, скачанный браузер) остаются в той же папке.

- `ds-bridge --help` — список команд: `serve` (по умолчанию), `bot`, `login`, `install-browser`.
- `ds-bridge bot --token 123456:ABC... --api-key ds_live_...` — запуск Telegram-бота из того же файла.
- `ds-bridge login --session ds-main` — однократный вход в DeepSeek и сохранение зашифрованной сессии.
- `ds-bridge install-browser` — скачать Playwright Chromium в папку `browsers/`, если в системе нет Chrome/Edge/Chromium (в Windows обычно есть Edge — приложение само использует его как резерв). В Linux может понадобиться установить системные библиотеки Chromium.
- `DSB_HOME=/путь/к/папке` задаёт каталог данных; `DSB_NO_BROWSER=1` отключает автооткрытие браузера.

Сборка и релиз автоматизированы в `.github/workflows/release.yml` (PyInstaller: Windows, Ubuntu 22.04 x64/arm64, macOS Intel и Apple Silicon). Локальная сборка под текущую ОС:

```bash
python -m pip install -e "./backend[dev,bot]" pyinstaller==6.22.3
python -m PyInstaller --noconfirm --clean --distpath release packaging/ds_bridge.spec
```

## Быстрый старт (Windows)

Требования: Windows 10/11 x64, Python 3.12+, Node.js 20+, Microsoft Edge WebView2 Runtime (есть в Windows 11 и большинстве Windows 10).

### 1. Окружение backend и сборка панели

```powershell
cd D:\deepseek-web-bridge\backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pip install -e ".[bot]"   # опционально, для Telegram-бота

cd ..\frontend
npm install
npm run build
```

### 2. Настройка

Скопируйте `.env.example` в `backend\.env` и задайте как минимум:

- `ADMIN_EMAIL`, `ADMIN_PASSWORD` — вход в панель;
- `JWT_SECRET` — случайная строка от 32 символов;
- `ENCRYPTION_KEY` — корректный Fernet-ключ:
  ```powershell
  .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```
- `GLOBAL_RATE_LIMIT_RPM` / `RPH` / `RPD` — глобальные лимиты (по умолчанию 20 / 200 / 500).

### 3. Вход в DeepSeek (один раз)

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.bridge.login_helper --session ds-main
```

В открывшемся Chromium войдите в аккаунт DeepSeek, пройдите проверки и нажмите Enter в терминале. Состояние сессии зашифруется в `backend\data\bridge.db`.

### 4. Запуск backend

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Откройте `http://127.0.0.1:8000/`, войдите с `ADMIN_EMAIL` / `ADMIN_PASSWORD`, откройте **Сессии**, запустите `ds-main` (статус `ready`), затем выпустите `ds_live_...` токен в **API-токены**.

### 5. Или через DS Bridge Setup

```powershell
D:\deepseek-web-bridge\setup_tool\bin\DSBridgeSetup.exe
```

Сетапник запускает/останавливает backend, открывает встроенную панель, редактирует `backend\.env`, задаёт лимиты запросов, открывает окно входа DeepSeek, запускает диагностику и Telegram-бота. Пересборка:

```bat
cd setup_tool
build.bat
```

Нужен MinGW-w64 gcc (`C:\Qt\Tools\mingw1310_64\bin` в `build.bat`), `setup_tool\include\WebView2.h` и `setup_tool\bin\WebView2Loader.dll` из NuGet-пакета `Microsoft.Web.WebView2` (1.0.4402.50).

### Linux / macOS

Backend, панель и бот кроссплатформенные; только `setup_tool` — для Windows:

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m playwright install chromium
cp ../.env.example .env   # отредактируйте значения
python -m app.bridge.login_helper --session ds-main
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Настройка

Все параметры — в `backend\.env` (см. `.env.example`):

| Переменная | По умолчанию | Назначение |
| :--- | :--- | :--- |
| `APP_HOST` / `APP_PORT` | `0.0.0.0` / `8000` | Адрес и порт backend (сетапник использует `127.0.0.1`). |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | `admin@example.com` / `change-me-strong-password` | Вход в панель и админ-API. |
| `JWT_SECRET` | — | Секрет JWT администратора. |
| `ENCRYPTION_KEY` | — | Ключ Fernet для `storage_state` и секретов. |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/bridge.db` | URL БД SQLAlchemy (поддерживается PostgreSQL). |
| `DEEPSEEK_BASE_URL` | `https://chat.deepseek.com` | Адрес DeepSeek (можно указать тестовый mock). |
| `PLAYWRIGHT_HEADLESS` | `true` | Запуск Chromium без окна. |
| `MAX_QUEUE_SIZE` | `50` | Максимальная очередь запросов. |
| `QUEUE_TIMEOUT_SECONDS` | `60` | Ожидание в очереди. |
| `DEFAULT_SESSION_COOLDOWN_SECONDS` | `2.0` | Пауза между запросами сессии. |
| `GENERATION_TIMEOUT_SECONDS` | `120` | Максимальное ожидание ответа. |
| `GLOBAL_RATE_LIMIT_RPM` | `20` | Общий лимит запросов в минуту. |
| `GLOBAL_RATE_LIMIT_RPH` | `200` | Общий лимит запросов в час. |
| `GLOBAL_RATE_LIMIT_RPD` | `500` | Общий лимит запросов в сутки. |
| `REDIS_URL` | пусто | Опционально Redis для общих лимитов. |
| `CORS_ORIGINS` | localhost-источники | Разрешённые CORS-источники. |

`PLAYWRIGHT_BROWSERS_PATH` читается из окружения, если браузеры установлены в свой каталог; сетапник хранит его в `setup_tool\bridge_setup.ini`.

## API

Базовый URL: `http://127.0.0.1:8000/v1` · Ключ: `ds_live_...` из панели.

```bash
curl http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer ds_live_your_key" \
  -H "Content-Type: application/json" \
  -d '{"model":"deepseek-chat","messages":[{"role":"user","content":"Привет!"}],"stream":false}'
```

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8000/v1", api_key="ds_live_your_key")
answer = client.chat.completions.create(
    model="deepseek-chat",
    messages=[{"role": "user", "content": "Привет!"}],
)
print(answer.choices[0].message.content)
```

Диалоги:

```bash
# Все запросы с этим токеном и этим IP автоматически идут в один чат DeepSeek.
# Явно продолжить диалог:
-H "X-Conversation-Id: <uuid>"

# Явно начать новый чат DeepSeek:
-H "X-New-Chat: 1"
```

Заголовки ответа: `X-Bridge-Request-Id`, `X-Bridge-Session`, `X-Bridge-Mode`, `X-Bridge-Source`, `X-Bridge-Queue-Wait-Ms`, `X-Bridge-Conversation-Id`. Ошибки — в формате OpenAI (`invalid_api_key` 401, `model_not_found` 404, `rate_limit_exceeded` 429, `session_needs_attention` 503, `queue_timeout` 503, `bridge_error` 502). Документация Swagger: `http://127.0.0.1:8000/docs`.

## Веб-панель

Открывается backend-ом на `http://127.0.0.1:8000/` (собранный `frontend/dist`) или через `npm run dev` в `frontend/`.

- **Обзор** — запросы, ошибки, успешность, TTFT, задержки, очередь, режимы, события.
- **Сессии** — запуск/остановка/проверка, пауза, ручной вход/капча, скриншот, импорт `storage_state`, удаление.
- **API-токены** — выпуск `ds_live_...` с лимитами RPM/RPD и списком моделей; полный токен виден один раз.
- **Селекторы** — редактирование `selectors.yaml` с валидацией и горячей перезагрузкой.
- **Логи** — фильтры и экспорт CSV.
- **Playground** — проверка токена и модели, стрим, вложения, очистка сообщений и новый чат.

Язык интерфейса переключается в боковой панели (Русский / English); доступны пять тем MD3: Изумруд, Индиго, Янтарь, Сакура, Графит (тёмная).

## Telegram-бот

1. Создайте бота у [@BotFather](https://t.me/BotFather) командой `/newbot` и скопируйте токен.
2. **Упоминания в группах:** по умолчанию Privacy Mode доставляет ботам в группах только команды и ответы на их сообщения. Чтобы бот отвечал на `@упоминания` и обычные сообщения, отправьте @BotFather `/setprivacy` → выберите бота → **Disable**, затем удалите и заново добавьте бота в группу (или сделайте его администратором). При запуске бот проверяет `can_read_all_group_messages` и пишет предупреждение в лог, если Privacy Mode включён.
3. Опционально: `/setinline` для инлайн-режима.
4. Выпустите `ds_live_...` токен в панели.
5. В DS Bridge Setup откройте **Telegram-бот**, вставьте токен и API-ключ, при желании измените модель и системный промпт, нажмите **Запустить бота**.

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.telegram_bot.bot --token 123456:ABC... --api-key ds_live_... --model deepseek-chat
```

- Отвечает реплаем; понимает текст, фото и документы до 10 МБ.
- В группе реагирует на своё имя (с `@` или без) и на ответы на свои сообщения (при выключенном Privacy Mode или правах администратора); при ответе на чужое сообщение передаёт оба текста с маркерами авторов.
- У каждого пользователя отдельный постоянный чат DeepSeek; новый чат создаётся только командой `/new`. Состояние хранится в `backend\data\telegram_sessions.json` и переживает перезапуск.
- Команды: `/new` (`/reset`), `/summary` (`/recap`), `/model`, `/prompt`, `/help`.
- Язык ответов бота — по языку Telegram пользователя (русский или английский).
- Служебные сообщения в группах игнорируются; длинные ответы делятся на части до 4000 символов; лог — `logs\telegram_bot.log`.

## Тесты и качество

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q      # 62 теста, включая Playwright E2E против mock DeepSeek
.\.venv\Scripts\python.exe -m ruff check app tests
```

Тесты поднимают mock DeepSeek SPA и SSE-сервер (`tests/conftest.py`, `tests/fixtures/mock_deepseek.html`) и временную SQLite-базу, реальный аккаунт не нужен. Для ручного mock-запуска: `python tests/mock_server.py --port 8777` и `DEEPSEEK_BASE_URL=http://127.0.0.1:8777/mock_deepseek.html`.

## Docker (опционально)

```bash
cp .env.example .env    # задайте секреты
docker compose up --build
# API: http://localhost:8000/v1 · панель: http://localhost:8080
```

## Документация проекта

- [README.md](README.md) — английская документация.
- [setup_tool/README.md](setup_tool/README.md) — детали DS Bridge Setup.

## Безопасность и ответственное использование

- Не коммитьте `backend\.env`, `backend\data\`, `logs\` и `setup_tool\bridge_setup.ini` — там секреты, cookies сессии, токены и история чатов.
- API-токены хранятся только как SHA-256 хэш; `storage_state` шифруется `ENCRYPTION_KEY`. Смена `ENCRYPTION_KEY` требует повторного входа в DeepSeek.
- API рассчитан на локальное использование. Не открывайте порт 8000 в интернет без защиты.
- Держите глобальные лимиты запросов умеренными, чтобы снизить риск ограничений и бана аккаунта DeepSeek.
- Капча и проверки безопасности проходятся только вручную; проект не обходит их и не аффилирован с DeepSeek.
- Используйте мост в соответствии с условиями использования DeepSeek; ответственность за аккаунт и использование лежит на вас.

## Лицензия

MIT — см. [LICENSE](LICENSE).
