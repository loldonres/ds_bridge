# DS Bridge Setup (C / Win32 / WebView2)

Отдельное нативное Windows-приложение на языке **C** (Win32 API, Unicode) для настройки, запуска
и управления проектом **DeepSeek Web-to-API Bridge**.

**Интерфейс полностью построен на web-UI**: окно приложения — это хост Microsoft Edge WebView2,
который загружает локальную страницу `ui\index.html` (HTML/CSS/JS). Страница не обращается к
интернету: шрифт Inter (woff2) встроен в `ui\font.css`, логотип — `ui\logo.svg`, иконки — SVG-спрайт
в самой странице. C-ядро (`main.c`) выполняет системные операции (процессы Backend, Telegram-бота и
диагностики, чтение/запись `backend\.env`, генерация ключей `BCryptGenRandom`, логи, темы) и
обменивается с интерфейсом JSON-сообщениями через `window.chrome.webview.postMessage` и
`add_WebMessageReceived`. Исполняемый файл `bin\DSBridgeSetup.exe` (~290 КБ) плюс
`bin\WebView2Loader.dll`; .NET и Python для собственной работы не требуются.

Оформление следует Material Design 3 (MD3): семантические токены `--md-sys-color-*`
(primary/on-primary/primary-container/…, surface-container-lowest…highest, outline, error),
токены формы `--md-sys-shape-corner-*`, шрифт Inter / Roboto Flex, Filled/Tonal/Outlined/Text-кнопки,
плавающие подписи полей, переключатели, диалоги и snackbar. На узких окнах навигационный drawer
сворачивается в rail. Дополнительно соблюдены правила
[no-slop-ui](https://github.com/LeoStehlik/no-slop-ui): без градиентов, свечения и «стекла»,
тональные поверхности, предсказуемая навигация. В разделе «Настройки» доступны пять тем
оформления: Изумруд, Индиго, Янтарь, Сакура, Графит (тёмная); выбранная тема сохраняется в
`bridge_setup.ini` (`[ui] theme`). Те же палитры используются в веб-панели.

## Возможности

| Раздел | Что делает |
| :--- | :--- |
| **Главная** | Статус Backend, кнопки «Запустить Backend», «Остановить», «Открыть панель», «Swagger /docs», «Вход в DeepSeek» (`login_helper`), «Открыть папку проекта», «Обновить проверку»; панель проверки окружения (проект, Python venv, `.env`, Playwright Chromium, папка logs, порт); живой журнал `logs\backend.log`. |
| **Панель** | Встроенная веб-панель DeepSeek Bridge (`http://127.0.0.1:8000/`) в WebView2. Backend сам отдаёт собранный `frontend\dist`, поэтому отдельный dev-сервер не нужен. Кнопки «Обновить» и «В браузере». Если backend не запущен, показывается страница-подсказка; после старта backend панель открывается автоматически. |
| **Настройки** | Редактор `backend\.env`: `APP_HOST`, `APP_PORT`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ENCRYPTION_KEY`, `JWT_SECRET`, `DATABASE_URL`, `DEEPSEEK_BASE_URL`, `CORS_ORIGINS`, `MAX_QUEUE_SIZE`, `QUEUE_TIMEOUT_SECONDS`, `DEFAULT_SESSION_COOLDOWN_SECONDS`, `GENERATION_TIMEOUT_SECONDS`, `PLAYWRIGHT_HEADLESS`, `PLAYWRIGHT_BROWSERS_PATH` (хранится в `setup_tool\bridge_setup.ini`). Кнопки сохранения/перечитывания, генерация Fernet-ключа (`BCryptGenRandom` + Base64url) и JWT-секрета, маска секретов. Валидация перед записью. Блок **«Защита аккаунта от бана»** — глобальные лимиты запросов: `GLOBAL_RATE_LIMIT_RPM` (в минуту, по умолчанию 20), `GLOBAL_RATE_LIMIT_RPH` (в час, 200), `GLOBAL_RATE_LIMIT_RPD` (в сутки, 500); они действуют одновременно для всех API-клиентов и Telegram-бота. |
| **Инструкция** | Девять разделов с кнопками навигации и подробным руководством для обычного пользователя: «О проекте», «Первый запуск», «Вход в DeepSeek», «Панель управления», «Подключение API», «Telegram-бот», «Капча и сессии», «Если что-то не так», «Безопасность». Кнопка «Открыть README.md». |
| **Диагностика** | Повторная проверка окружения, запуск `pytest` и `ruff` со сбором вывода прямо в окно программы (без отдельных консолей), кнопка «Очистить», открытие `logs\backend.log` и папки `logs`. |
| **Telegram-бот** | Ввод токена бота (@BotFather), API URL, ключа `ds_live_`, модели и начального промпта (system). Кнопки «Запустить бота», «Остановить», «Открыть лог бота», «Очистить лог», живой лог `logs\telegram_bot.log`. Перед запуском проверяются библиотеки `aiogram` и `openai`; если их нет, появляется окно с предупреждением, списком недостающих библиотек и предложением установить их в `backend\.venv` (установка идёт без отдельной консоли, вывод транслируется в лог бота). Бот отвечает реплаем, понимает текст, фото и документы, в группах реагирует на написание его имени (с `@` или без), учитывает replied-сообщение с маркерами авторов, ведёт отдельную постоянную сессию на пользователя, поддерживает `/summary`. Все сообщения одного пользователя идут в один чат DeepSeek без 5-минутного таймаута; новый чат создаётся только командой `/new` (соответствие «пользователь → чат» и история хранятся в `backend\data\telegram_sessions.json` и переживают перезапуск бота). |

Дополнительно:

- Иконка программы (луна и мост) встроена в exe (`app.ico` → ресурс `ICON`), отображается в
  заголовке окна, в панели задач и в проводнике. Та же иконка используется как favicon веб-панели и
  логотип в интерфейсе сетапника.
- Страница интерфейса и все ассеты лежат в `setup_tool\ui\` и читаются WebView2 с диска; для
  работы сетапника интернет не нужен.
- Backend запускается скрыто, его вывод перенаправляется в `logs\backend.log` и транслируется
  в журнал приложения. Процесс помещается в Job Object с `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`,
  поэтому «Остановить» и закрытие окна завершают uvicorn и порождённые им Chromium.
- Закрытие окна при запущенном Backend (или боте/диагностике) показывает MD3-диалог подтверждения.
- Корень проекта определяется автоматически по расположению exe (поднимается до папки с
  `backend\pyproject.toml`), резервный путь `D:\deepseek-web-bridge`.

## Требования

- Windows 10/11 x64.
- Microsoft Edge WebView2 Runtime (входит в Windows 11 и большинство Windows 10) — обязателен для
  самого интерфейса сетапника. Если Runtime отсутствует, приложение покажет сообщение с просьбой
  установить его.
- Для работы кнопок Backend и `login_helper`: Python venv и зависимости проекта (см. основной
  `README.md`), Playwright Chromium.
- Для пересборки: MinGW-w64 gcc (в `build.bat` прописан `C:\Qt\Tools\mingw1310_64\bin`).

## Как устроен web-UI

- `ui\index.html` — разметка, стили (MD3-токены и пять тем через `:root[data-theme=...]`) и логика
  интерфейса. Навигация: Главная, Панель, Настройки, Инструкция, Диагностика, Telegram-бот.
- При смене темы `main.c` перекрашивает и нативное окно: заголовок (`DWMWA_CAPTION_COLOR`),
  текст заголовка (`DWMWA_TEXT_COLOR`), рамку (`DWMWA_BORDER_COLOR`), тёмный режим DWM для
  «Графита», фон окна и `DefaultBackgroundColor` WebView2 — чтобы рамка и фон совпадали с темой.
- `ui\font.css` — шрифт Inter Variable (woff2, base64), сгенерирован из
  `frontend\public\fonts\InterVariable.woff2`.
- `ui\logo.svg` — копия `assets\logo.svg`.
- C-сторона (`main.c`) при загрузке страницы получает `getState` и присылает события: `state`
  (поля `.env`, настройки бота, темы, логи), `status` (процессы, проверки окружения), `log`,
  `cleared`, `toast`, `secret`, `needLibraries`, `confirmClose`. Команды из JS: `startBackend`,
  `stopBackend`, `openLoginHelper`, `openExternal`, `saveSettings`, `reloadEnv`, `genSecret`,
  `setTheme`, `startBot`, `stopBot`, `installBotLibs`, `clearLog`, `checkEnv`, `runDiag`,
  `refreshChecks`, `closeApp`.
- Профиль WebView2 хранится в `setup_tool\webview_data\`.

## Сборка

```bat
cd D:\deepseek-web-bridge\setup_tool
build.bat
```

`build.bat` компилирует ресурсы (`resource.rc`: манифест Common Controls v6 + иконка `app.ico`)
через `windres` и `main.c`:

```bat
gcc -O2 -Wall -Wextra -municode -mwindows -DUNICODE -D_UNICODE -finput-charset=UTF-8 ^
    -isystem include ^
    -o bin\DSBridgeSetup.exe main.c bin\resource.o ^
    -lcomctl32 -lshlwapi -lbcrypt -lws2_32 -lshell32 -luser32 -lgdi32 -ladvapi32 -lole32 -luuid -ldwmapi
```

Результат: `setup_tool\bin\DSBridgeSetup.exe`. Рядом должен лежать `bin\WebView2Loader.dll`.

## Запуск

```powershell
D:\deepseek-web-bridge\setup_tool\bin\DSBridgeSetup.exe
```

## Типичный сценарий

1. Вкладка **Главная** → «Обновить проверку» → все пункты `[OK]`.
2. Вкладка **Настройки** → при необходимости сгенерировать ключи, указать пароль администратора →
   «Сохранить .env».
3. Вкладка **Главная** → «Вход в DeepSeek» → войти в аккаунт вручную в открывшемся окне Chromium →
   нажать Enter в консоли.
4. «Запустить Backend» → дождаться статуса «работает» → «Открыть панель». Панель откроется на
   вкладке **Панель** внутри окна.
5. В панели: войти как администратор (`ADMIN_EMAIL` / `ADMIN_PASSWORD`), «Сессии» → «Запустить»
   у `ds-main`, «API-токены» → выпустить `ds_live_...`.
6. Перед завершением — «Остановить» (или закрыть окно и подтвердить остановку).
7. Если DeepSeek запросил капчу в уже авторизованной сессии: в веб-панели откройте «Сессии» →
   «Ручной вход / капча» → решите капчу в открывшемся окне браузера → «Сохранить сессию и
   переподключить».
8. Для Telegram-бота: вкладка «Telegram-бот» → токен @BotFather, API URL и ключ `ds_live_` →
   «Запустить бота».

## Файлы

| Файл | Назначение |
| :--- | :--- |
| `main.c` | Системная часть на C (Win32 API, WebView2 COM, процессы, `.env`, логи) и мост команд с web-UI. |
| `app.manifest` | Манифест: Common Controls v6, asInvoker. |
| `app.ico` | Иконка приложения (256/128/64/48/32/24/16 px). |
| `resource.rc` | Подключение иконки и манифеста. |
| `build.bat` | Сборка через MinGW-w64 gcc / windres. |
| `include\WebView2.h` | Заголовок WebView2 SDK 1.0.4402.50 (NuGet `Microsoft.Web.WebView2`). |
| `bin\WebView2Loader.dll` | Загрузчик WebView2 (x64) из того же NuGet-пакета. |
| `bin\DSBridgeSetup.exe` | Готовый исполняемый файл. |
| `ui\index.html` | Web-UI сетапника: разметка, MD3-стили с пятью темами, логика и команды C-ядру. |
| `ui\font.css` | Встроенный шрифт Inter Variable (woff2 в base64). |
| `ui\logo.svg` | Логотип интерфейса. |
| `assets\InterVariable.ttf` | Исходный шрифт Inter. |
| `assets\logo.svg` | Исходник иконки (совпадает с favicon веб-панели). |
| `bridge_setup.ini` | Создаётся при сохранении настроек: путь `PLAYWRIGHT_BROWSERS_PATH`, параметры Telegram-бота (токен, API URL, ключ, модель, промпт) и тема `[ui] theme`. |
| `webview_data\` | Профиль WebView2 (создаётся при первом запуске интерфейса). |
| `README.md` | Этот файл. |

Примечание: вкладка «Telegram-бот» запускает модуль `backend\app\telegram_bot\bot.py`; для его
работы нужны библиотеки `aiogram` и `openai`. При их отсутствии сетапник показывает окно
предупреждения со списком библиотек и устанавливает их в `backend\.venv` только после
подтверждения пользователя.

## Примечания

- Пароль, `ENCRYPTION_KEY` и `JWT_SECRET` на вкладке «Настройки» скрыты маской; включите
  «Показать секреты», чтобы увидеть значения.
- При смене `ENCRYPTION_KEY` ранее сохранённый `storage_state` перестаёт расшифровываться,
  потребуется повторный ручной вход в DeepSeek.
- Приложение не хранит собственных копий секретов: всё пишется напрямую в `backend\.env`.
- Вкладка «Панель» требует собранный `frontend\dist` (команда `npm.cmd run build` в папке
  `frontend`); без него backend не отдаст веб-панель.
