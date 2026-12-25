import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

export type Lang = 'ru' | 'en';

const STORAGE_KEY = 'dsb_lang';

const ru = {
  language: 'Язык',
  app_title: 'DeepSeek Bridge',
  panel_subtitle: 'Панель управления',
  nav_overview: 'Обзор',
  nav_sessions: 'Сессии',
  nav_tokens: 'API-токены',
  nav_selectors: 'Селекторы',
  nav_logs: 'Логи',
  nav_playground: 'Playground',
  theme_label: 'Тема оформления',
  theme_teal: 'Изумруд',
  theme_indigo: 'Индиго',
  theme_amber: 'Янтарь',
  theme_rose: 'Сакура',
  theme_graphite: 'Графит (тёмная)',
  logout: 'Выйти',

  admin_login: 'Вход администратора',
  email: 'Email',
  password: 'Пароль',
  logging_in: 'Вход...',
  login_button: 'Войти',

  overview_title: 'Обзор',
  stat_requests: 'Запросов',
  stat_errors: 'Ошибок: {count}',
  stat_success: 'Успешных ответов',
  stat_range: 'Диапазон: {range}',
  stat_ttft: 'TTFT / полный ответ',
  stat_ttft_hint: 'Среднее время до первого токена и до конца',
  stat_queue: 'Ожидание в очереди',
  stat_queue_hint: 'Среднее ожидание свободного воркера',
  ms: 'мс',
  chart_requests_errors: 'Запросы и ошибки',
  series_requests: 'Запросы',
  series_errors: 'Ошибки',
  modes_title: 'Режимы моделей',
  no_requests: 'Запросов пока нет',
  latencies_title: 'Задержки',
  milliseconds: 'миллисекунды',
  series_full: 'Полный ответ',
  series_queue: 'Очередь',
  events_title: 'События',
  latest_15: 'последние 15',
  no_events: 'Событий пока нет',

  sessions_title: 'Сессии DeepSeek',
  queue_of: 'Очередь: {current} из {total}',
  slug: 'Slug',
  name: 'Название',
  name_placeholder: 'Резервная сессия',
  create_session: 'Создать сессию',
  failed_start: 'Не удалось запустить: {detail}',
  unknown_error: 'неизвестная ошибка',
  check_ready: 'Проверка: сессия {slug} готова.',
  check_result: 'Проверка: {detail}',
  check_attention: 'требуется внимание',
  delete_session_confirm: 'Удалить сессию {slug}?',
  manual_opened: 'Открыто окно браузера для ручного вмешательства.',
  storage_saved: 'storage_state зашифрован и сохранён.',
  invalid_json: 'Некорректный JSON',
  reason: 'Причина: {reason}',
  requests_count: 'Запросов: ',
  consecutive_errors: 'Ошибок подряд: ',
  worker: 'Воркер: ',
  running: 'запущен',
  stopped: 'остановлен',
  storage_state: 'storage_state: ',
  imported: 'импортирован',
  none: 'нет',
  cooldown_sec: 'Пауза, сек',
  included_pool: 'Включена в пул',
  btn_start: 'Запустить',
  btn_stop: 'Остановить',
  btn_check: 'Проверка',
  btn_manual: 'Ручной вход / капча',
  btn_screenshot: 'Скриншот',
  btn_import: 'Импорт state',
  btn_delete: 'Удалить',
  no_sessions: 'Сессий пока нет. Создайте первую в форме выше.',
  screenshot_modal_title: 'Скриншот страницы DeepSeek',
  screenshot_alt: 'Скриншот страницы',
  import_modal_title: 'Импорт storage_state: {slug}',
  import_hint: 'Вставьте JSON storage_state (cookies и origins) из Playwright. Значение будет зашифровано Fernet.',
  cancel: 'Отмена',
  save: 'Сохранить',
  close: 'Закрыть',

  tokens_title: 'API-токены',
  tokens_subtitle: 'Токены ds_live_ хранятся в базе только как SHA-256 хэш',
  token_name: 'Название',
  token_rpm: 'RPM лимит',
  token_rpd: 'RPD лимит',
  allowed_models: 'Разрешённые модели (пусто = все)',
  release_token: 'Выпустить токен',
  col_name: 'Название',
  col_prefix: 'Префикс',
  col_status: 'Статус',
  col_limits: 'RPM / RPD',
  col_models: 'Модели',
  col_requests: 'Запросов',
  col_last_used: 'Последний раз',
  token_active: 'активен',
  token_disabled: 'отключён',
  all_models: 'все',
  btn_disable: 'Отключить',
  btn_enable: 'Включить',
  delete_token_aria: 'Удалить токен',
  no_tokens: 'Токенов пока нет',
  token_created: 'Токен создан',
  token_once_warning: 'Полный токен показывается один раз. После закрытия окна его нельзя восстановить.',
  copy: 'Копировать',
  copied: 'Скопировано',
  copy_failed: 'Не удалось скопировать в буфер обмена',
  delete_token_confirm: 'Удалить токен {name}?',
  sample_prompt: 'Привет!',

  selectors_title: 'Селекторы DeepSeek',
  version_suffix: ', версия {version}',
  reload: 'Перечитать',
  saving: 'Сохранение...',
  save_apply: 'Сохранить и применить',
  selectors_saved: 'selectors.yaml сохранён и применён без перезапуска сервера.',
  selectors_hint: 'При изменении вёрстки DeepSeek поправьте селектор в YAML и нажмите «Сохранить и применить». Изменения проверяются и вступают в силу без перезапуска сервера.',

  logs_title: 'Логи запросов',
  total_records: 'Всего записей: {total}',
  refresh: 'Обновить',
  export_csv: 'Export CSV',
  f_session: 'Session ID',
  f_status: 'Код ответа',
  f_mode: 'Режим',
  f_source: 'Источник',
  f_error: 'Тип ошибки',
  all: 'все',
  col_time: 'Время',
  col_model: 'Модель',
  col_mode: 'Режим',
  col_source: 'Источник',
  col_stream: 'Stream',
  col_queue_ms: 'Очередь, мс',
  col_ttft_ms: 'TTFT, мс',
  col_latency_ms: 'Ответ, мс',
  col_chars: 'Символы',
  col_error: 'Ошибка',
  yes: 'да',
  no: 'нет',
  no_records: 'Записей нет',
  prev: 'Назад',
  next: 'Вперёд',
  page_of: 'Страница {page} из {pages}',

  pg_title: 'Playground',
  pg_subtitle: 'Проверка запросов к /v1/chat/completions. История хранится в браузере и не теряется при переходе по вкладкам.',
  pg_key: 'API-токен (ds_live_)',
  pg_model: 'Модель',
  pg_stream: 'stream (SSE)',
  pg_remember: 'помнить conversation_id',
  pg_clear_messages: 'Очистить сообщения',
  pg_new_chat: 'Новый чат',
  pg_new_chat_pending: 'Новый чат будет создан при отправке',
  pg_active_dialog: 'Активный диалог: {id}…',
  pg_new_dialog: 'Новый диалог',
  pg_empty: 'Отправьте сообщение, чтобы проверить мост',
  pg_reasoning: 'Рассуждения модели',
  pg_key_required: 'Укажите API-токен ds_live_ (выпустите его на странице API-токены)',
  pg_attachments_placeholder: 'См. прикреплённые файлы.',
  pg_http_error: 'HTTP {status}',
  pg_bridge_error: 'Ошибка моста',
  pg_network_error: 'Ошибка сети: {error}',
  pg_file_too_large: 'Файл «{name}» больше 10 МБ и не будет прикреплён.',
  pg_total_too_large: 'Суммарный размер вложений больше 30 МБ.',
  pg_file_read_error: 'Не удалось прочитать файл «{name}».',
  pg_session: 'Session',
  pg_source: 'Source',
  pg_queue: 'Queue',
  pg_ttft: 'TTFT',
  pg_total: 'Total',
  pg_msg_label: 'Сообщение',
  pg_placeholder: 'Напишите сообщение...',
  pg_files: 'Файлы',
  pg_send: 'Отправить',
  pg_generating: 'Генерация...',
  pg_remove_file: 'Убрать файл {name}',
  pg_kb: '{size} КБ',
  pg_copy_na: '—',

  status_ready: 'готова',
  status_busy: 'занята',
  status_cooldown: 'пауза',
  status_needs_attention: 'нужно внимание',
  status_stopped: 'остановлена',
  status_starting: 'запуск',
  status_error: 'ошибка',
  status_ok: 'ок',
  status_info: 'инфо',
  status_warning: 'предупреждение',
};

const en: Record<keyof typeof ru, string> = {
  language: 'Language',
  app_title: 'DeepSeek Bridge',
  panel_subtitle: 'Control panel',
  nav_overview: 'Overview',
  nav_sessions: 'Sessions',
  nav_tokens: 'API tokens',
  nav_selectors: 'Selectors',
  nav_logs: 'Logs',
  nav_playground: 'Playground',
  theme_label: 'Theme',
  theme_teal: 'Emerald',
  theme_indigo: 'Indigo',
  theme_amber: 'Amber',
  theme_rose: 'Sakura',
  theme_graphite: 'Graphite (dark)',
  logout: 'Sign out',

  admin_login: 'Administrator sign in',
  email: 'Email',
  password: 'Password',
  logging_in: 'Signing in...',
  login_button: 'Sign in',

  overview_title: 'Overview',
  stat_requests: 'Requests',
  stat_errors: 'Errors: {count}',
  stat_success: 'Successful responses',
  stat_range: 'Range: {range}',
  stat_ttft: 'TTFT / full response',
  stat_ttft_hint: 'Average time to first token and to completion',
  stat_queue: 'Queue wait',
  stat_queue_hint: 'Average wait for a free worker',
  ms: 'ms',
  chart_requests_errors: 'Requests and errors',
  series_requests: 'Requests',
  series_errors: 'Errors',
  modes_title: 'Model modes',
  no_requests: 'No requests yet',
  latencies_title: 'Latency',
  milliseconds: 'milliseconds',
  series_full: 'Full response',
  series_queue: 'Queue',
  events_title: 'Events',
  latest_15: 'latest 15',
  no_events: 'No events yet',

  sessions_title: 'DeepSeek sessions',
  queue_of: 'Queue: {current} of {total}',
  slug: 'Slug',
  name: 'Name',
  name_placeholder: 'Backup session',
  create_session: 'Create session',
  failed_start: 'Failed to start: {detail}',
  unknown_error: 'unknown error',
  check_ready: 'Check: session {slug} is ready.',
  check_result: 'Check: {detail}',
  check_attention: 'attention required',
  delete_session_confirm: 'Delete session {slug}?',
  manual_opened: 'A browser window for manual intervention has been opened.',
  storage_saved: 'storage_state has been encrypted and saved.',
  invalid_json: 'Invalid JSON',
  reason: 'Reason: {reason}',
  requests_count: 'Requests: ',
  consecutive_errors: 'Consecutive errors: ',
  worker: 'Worker: ',
  running: 'running',
  stopped: 'stopped',
  storage_state: 'storage_state: ',
  imported: 'imported',
  none: 'none',
  cooldown_sec: 'Cooldown, sec',
  included_pool: 'Enabled in pool',
  btn_start: 'Start',
  btn_stop: 'Stop',
  btn_check: 'Check',
  btn_manual: 'Manual login / captcha',
  btn_screenshot: 'Screenshot',
  btn_import: 'Import state',
  btn_delete: 'Delete',
  no_sessions: 'No sessions yet. Create the first one using the form above.',
  screenshot_modal_title: 'DeepSeek page screenshot',
  screenshot_alt: 'Page screenshot',
  import_modal_title: 'Import storage_state: {slug}',
  import_hint: 'Paste the Playwright storage_state JSON (cookies and origins). The value will be encrypted with Fernet.',
  cancel: 'Cancel',
  save: 'Save',
  close: 'Close',

  tokens_title: 'API tokens',
  tokens_subtitle: 'ds_live_ tokens are stored in the database only as a SHA-256 hash',
  token_name: 'Name',
  token_rpm: 'RPM limit',
  token_rpd: 'RPD limit',
  allowed_models: 'Allowed models (empty = all)',
  release_token: 'Create token',
  col_name: 'Name',
  col_prefix: 'Prefix',
  col_status: 'Status',
  col_limits: 'RPM / RPD',
  col_models: 'Models',
  col_requests: 'Requests',
  col_last_used: 'Last used',
  token_active: 'active',
  token_disabled: 'disabled',
  all_models: 'all',
  btn_disable: 'Disable',
  btn_enable: 'Enable',
  delete_token_aria: 'Delete token',
  no_tokens: 'No tokens yet',
  token_created: 'Token created',
  token_once_warning: 'The full token is shown only once. It cannot be recovered after you close this dialog.',
  copy: 'Copy',
  copied: 'Copied',
  copy_failed: 'Could not copy to the clipboard',
  delete_token_confirm: 'Delete token {name}?',
  sample_prompt: 'Hello!',

  selectors_title: 'DeepSeek selectors',
  version_suffix: ', version {version}',
  reload: 'Reload',
  saving: 'Saving...',
  save_apply: 'Save and apply',
  selectors_saved: 'selectors.yaml has been saved and applied without restarting the server.',
  selectors_hint: 'If the DeepSeek layout changes, update the selector in the YAML and click “Save and apply”. Changes are validated and take effect without restarting the server.',

  logs_title: 'Request logs',
  total_records: 'Total records: {total}',
  refresh: 'Refresh',
  export_csv: 'Export CSV',
  f_session: 'Session ID',
  f_status: 'Status code',
  f_mode: 'Mode',
  f_source: 'Source',
  f_error: 'Error type',
  all: 'all',
  col_time: 'Time',
  col_model: 'Model',
  col_mode: 'Mode',
  col_source: 'Source',
  col_stream: 'Stream',
  col_queue_ms: 'Queue, ms',
  col_ttft_ms: 'TTFT, ms',
  col_latency_ms: 'Response, ms',
  col_chars: 'Chars',
  col_error: 'Error',
  yes: 'yes',
  no: 'no',
  no_records: 'No records',
  prev: 'Previous',
  next: 'Next',
  page_of: 'Page {page} of {pages}',

  pg_title: 'Playground',
  pg_subtitle: 'Test /v1/chat/completions requests. History is kept in the browser and survives page navigation.',
  pg_key: 'API token (ds_live_)',
  pg_model: 'Model',
  pg_stream: 'stream (SSE)',
  pg_remember: 'remember conversation_id',
  pg_clear_messages: 'Clear messages',
  pg_new_chat: 'New chat',
  pg_new_chat_pending: 'A new chat will be created on send',
  pg_active_dialog: 'Active conversation: {id}…',
  pg_new_dialog: 'New conversation',
  pg_empty: 'Send a message to test the bridge',
  pg_reasoning: 'Model reasoning',
  pg_key_required: 'Enter a ds_live_ API token (create one on the API tokens page)',
  pg_attachments_placeholder: 'See attached files.',
  pg_http_error: 'HTTP {status}',
  pg_bridge_error: 'Bridge error',
  pg_network_error: 'Network error: {error}',
  pg_file_too_large: 'File “{name}” is larger than 10 MB and will not be attached.',
  pg_total_too_large: 'Total attachment size exceeds 30 MB.',
  pg_file_read_error: 'Could not read file “{name}”.',
  pg_session: 'Session',
  pg_source: 'Source',
  pg_queue: 'Queue',
  pg_ttft: 'TTFT',
  pg_total: 'Total',
  pg_msg_label: 'Message',
  pg_placeholder: 'Type a message...',
  pg_files: 'Files',
  pg_send: 'Send',
  pg_generating: 'Generating...',
  pg_remove_file: 'Remove file {name}',
  pg_kb: '{size} KB',
  pg_copy_na: '—',

  status_ready: 'ready',
  status_busy: 'busy',
  status_cooldown: 'cooldown',
  status_needs_attention: 'needs attention',
  status_stopped: 'stopped',
  status_starting: 'starting',
  status_error: 'error',
  status_ok: 'ok',
  status_info: 'info',
  status_warning: 'warning',
};

const DICT: Record<Lang, Record<string, string>> = { ru, en };

export type TranslationKey = keyof typeof ru;

export function initialLang(): Lang {
  const saved = localStorage.getItem(STORAGE_KEY);
  if (saved === 'ru' || saved === 'en') return saved;
  return (navigator.language || '').toLowerCase().startsWith('ru') ? 'ru' : 'en';
}

interface I18nContextValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: TranslationKey, vars?: Record<string, string | number>) => string;
  locale: string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initialLang);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, lang);
    document.documentElement.lang = lang;
  }, [lang]);

  const value = useMemo<I18nContextValue>(() => {
    const bundle = DICT[lang];
    return {
      lang,
      setLang: setLangState,
      locale: lang === 'ru' ? 'ru-RU' : 'en-US',
      t: (key, vars) => {
        let text = bundle[key] ?? DICT.en[key] ?? key;
        if (vars) {
          for (const [name, val] of Object.entries(vars)) {
            text = text.split(`{${name}}`).join(String(val));
          }
        }
        return text;
      },
    };
  }, [lang]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error('useI18n must be used inside I18nProvider');
  return ctx;
}

export function LanguageToggle({ className = '' }: { className?: string }) {
  const { lang, setLang, t } = useI18n();
  return (
    <div className={`inline-flex rounded-lg border border-line bg-surface p-0.5 ${className}`} role="group" aria-label={t('language')}>
      {(['ru', 'en'] as const).map((code) => (
        <button
          key={code}
          type="button"
          onClick={() => setLang(code)}
          className={`rounded-md px-2 py-1 text-[12px] font-medium transition-colors ${
            lang === code ? 'bg-primary text-onprimary' : 'text-muted hover:text-ink'
          }`}
          aria-pressed={lang === code}
        >
          {code.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
