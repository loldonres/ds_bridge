/*
 * DS Bridge Setup — веб-интерфейс настройки DeepSeek Web-to-API Bridge.
 *
 * Приложение на C (Win32 + Microsoft Edge WebView2) загружает локальный
 * Material Design 3 интерфейс из setup_tool\ui\index.html и управляет
 * Backend, Telegram-ботом, настройками, логами и диагностикой через
 * WebView2 web messaging (window.chrome.webview.postMessage).
 *
 * Сборка: build.bat (MinGW-w64 gcc).
 */
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#define WIN32_LEAN_AND_MEAN

#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <objbase.h>
#include <commctrl.h>
#include <shellapi.h>
#include <shlwapi.h>
#include <bcrypt.h>
#include <dwmapi.h>
#include <wchar.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "WebView2.h"

#define MAX_PATH_LONG 2048
#define MAX_FIELDS 16
#define LOG_CAP 12000

/* ------------------------------------------------------------------------- */
/* Глобальное состояние                                                      */
/* ------------------------------------------------------------------------- */
static HINSTANCE g_inst = NULL;
static HWND g_main = NULL;
static wchar_t g_root[MAX_PATH] = L"";
static wchar_t g_ini_path[MAX_PATH] = L"";
static wchar_t g_browsers[MAX_PATH] = L"";
static wchar_t g_theme_id[32] = L"teal";
static wchar_t g_lang[8] = L"ru";
static wchar_t g_setup_url[2048] = L"";
static HICON g_icon_big = NULL;
static HICON g_icon_small = NULL;

/* WebView2 */
static HMODULE g_wv_loader = NULL;
typedef HRESULT(STDAPICALLTYPE *CreateEnvWithOptionsFn)(
    PCWSTR, PCWSTR, ICoreWebView2EnvironmentOptions*, ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler*);
static CreateEnvWithOptionsFn g_create_env_fn = NULL;
static ICoreWebView2Environment *g_wv_env = NULL;
static ICoreWebView2Controller *g_wv_controller = NULL;
static ICoreWebView2 *g_wv_webview = NULL;
static BOOL g_wv_ready = FALSE;

/* Цвета тем (совпадают с CSS-переменными --md-sys-color-* в ui\index.html) */
typedef struct {
    const wchar_t *id;
    COLORREF surface;
    COLORREF on_surface;
    COLORREF primary;
    BOOL dark;
} ThemeColors;

static const ThemeColors g_theme_defs[] = {
    {L"teal", RGB(0xf4, 0xfb, 0xf8), RGB(0x17, 0x1d, 0x1c), RGB(0x00, 0x6a, 0x60), FALSE},
    {L"indigo", RGB(0xfb, 0xf8, 0xff), RGB(0x1b, 0x1b, 0x21), RGB(0x43, 0x55, 0xb9), FALSE},
    {L"amber", RGB(0xff, 0xf8, 0xf3), RGB(0x20, 0x1b, 0x16), RGB(0x8b, 0x50, 0x00), FALSE},
    {L"rose", RGB(0xff, 0xf8, 0xf8), RGB(0x22, 0x19, 0x1c), RGB(0x98, 0x40, 0x61), FALSE},
    {L"graphite", RGB(0x0f, 0x15, 0x13), RGB(0xde, 0xe4, 0xe1), RGB(0x4f, 0xd8, 0xc8), TRUE},
};

static HBRUSH g_bg_brush = NULL;
static COLORREF g_theme_surface = RGB(0xf4, 0xfb, 0xf8);

static BOOL is_en(void) {
    return _wcsicmp(g_lang, L"en") == 0;
}

static const wchar_t *tr(const wchar_t *ru, const wchar_t *en) {
    return is_en() ? en : ru;
}

static const ThemeColors *find_theme_colors(const wchar_t *id) {
    size_t n = sizeof(g_theme_defs) / sizeof(g_theme_defs[0]);
    for (size_t i = 0; i < n; i++) {
        if (wcscmp(g_theme_defs[i].id, id) == 0) return &g_theme_defs[i];
    }
    return &g_theme_defs[0];
}

/* Окрашивает нативную рамку/заголовок окна и фон WebView2 в цвета темы. */
static void apply_window_theme(void) {
    const ThemeColors *tc = find_theme_colors(g_theme_id);
    g_theme_surface = tc->surface;
    if (!g_main) return;

    HBRUSH nb = CreateSolidBrush(tc->surface);
    if (nb) {
        SetClassLongPtrW(g_main, GCLP_HBRBACKGROUND, (LONG_PTR)nb);
        if (g_bg_brush) DeleteObject(g_bg_brush);
        g_bg_brush = nb;
    }

    BOOL dark = tc->dark;
    if (FAILED(DwmSetWindowAttribute(g_main, 20, &dark, sizeof(dark)))) {
        DwmSetWindowAttribute(g_main, 19, &dark, sizeof(dark));
    }
    COLORREF caption = tc->surface;
    DwmSetWindowAttribute(g_main, 35, &caption, sizeof(caption)); /* DWMWA_CAPTION_COLOR */
    COLORREF text = tc->on_surface;
    DwmSetWindowAttribute(g_main, 36, &text, sizeof(text)); /* DWMWA_TEXT_COLOR */
    COLORREF border = tc->primary;
    DwmSetWindowAttribute(g_main, 34, &border, sizeof(border)); /* DWMWA_BORDER_COLOR */

    if (g_wv_controller) {
        ICoreWebView2Controller2 *c2 = NULL;
        if (SUCCEEDED(g_wv_controller->lpVtbl->QueryInterface(
                          g_wv_controller, &IID_ICoreWebView2Controller2, (void **)&c2)) &&
            c2) {
            COREWEBVIEW2_COLOR bg;
            bg.A = 255;
            bg.R = GetRValue(tc->surface);
            bg.G = GetGValue(tc->surface);
            bg.B = GetBValue(tc->surface);
            c2->lpVtbl->put_DefaultBackgroundColor(c2, bg);
            c2->lpVtbl->Release(c2);
        }
    }

    InvalidateRect(g_main, NULL, TRUE);
    SetWindowPos(g_main, NULL, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
}

/* Настройки .env */
typedef struct {
    const wchar_t *key;
    const wchar_t *def;
    BOOL secret;
    wchar_t value[MAX_PATH_LONG];
} EnvField;

static EnvField g_fields[MAX_FIELDS];
static int g_fields_n = 0;
static BOOL g_headless = TRUE;

/* Telegram-бот */
static wchar_t g_bot_token[512] = L"";
static wchar_t g_bot_base_url[512] = L"http://127.0.0.1:8000/v1";
static wchar_t g_bot_api_key[512] = L"";
static wchar_t g_bot_model[128] = L"deepseek-chat";
static const wchar_t *DEFAULT_BOT_PROMPT =
    L"Ты полезный ассистент в Telegram. Отвечай на языке пользователя, по делу и без лишней воды. "
    L"Если пользователь пишет на русском, отвечай на русском. Не используй сложную разметку.";
static BOOL g_logs_loaded = FALSE;

static wchar_t g_bot_system_prompt[2048] =
    L"Ты полезный ассистент в Telegram. Отвечай на языке пользователя, по делу и без лишней воды. "
    L"Если пользователь пишет на русском, отвечай на русском. Не используй сложную разметку.";

/* Процессы */
typedef struct {
    HANDLE hProcess;
    HANDLE hJob;
    BOOL running;
    int port;
} ChildProc;

static ChildProc g_backend = {NULL, NULL, FALSE, 8000};
static ChildProc g_bot = {NULL, NULL, FALSE, 0};
static ChildProc g_diag = {NULL, NULL, FALSE, 0};
static BOOL g_installing_libs = FALSE;
static BOOL g_force_close = FALSE;

/* Логи (in-memory копия для UI + смещение чтения файла) */
typedef struct {
    const wchar_t *file_name;
    wchar_t *text;
    size_t len;
    size_t cap;
    long long offset;
} LogBuf;

static LogBuf g_logs[3]; /* 0 backend, 1 bot, 2 diag */

/* ------------------------------------------------------------------------- */
/* Строковые буферы и JSON                                                   */
/* ------------------------------------------------------------------------- */
typedef struct {
    wchar_t *buf;
    size_t len;
    size_t cap;
} StrBuf;

static void sb_init(StrBuf *sb, size_t cap) {
    sb->cap = cap < 256 ? 256 : cap;
    sb->buf = (wchar_t *)malloc(sb->cap * sizeof(wchar_t));
    sb->buf[0] = 0;
    sb->len = 0;
}

static void sb_free(StrBuf *sb) {
    free(sb->buf);
    sb->buf = NULL;
    sb->len = sb->cap = 0;
}

static void sb_reserve(StrBuf *sb, size_t extra) {
    if (sb->len + extra + 1 > sb->cap) {
        size_t nc = (sb->len + extra + 1) * 2;
        sb->buf = (wchar_t *)realloc(sb->buf, nc * sizeof(wchar_t));
        sb->cap = nc;
    }
}

static void sb_append(StrBuf *sb, const wchar_t *s) {
    if (!s) return;
    size_t n = wcslen(s);
    sb_reserve(sb, n);
    memcpy(sb->buf + sb->len, s, (n + 1) * sizeof(wchar_t));
    sb->len += n;
}

static void sb_append_ch(StrBuf *sb, wchar_t c) {
    sb_reserve(sb, 1);
    sb->buf[sb->len++] = c;
    sb->buf[sb->len] = 0;
}

static void sb_append_int(StrBuf *sb, long long v) {
    wchar_t t[32];
    _snwprintf(t, 32, L"%lld", v);
    sb_append(sb, t);
}

static void sb_append_json_str(StrBuf *sb, const wchar_t *s) {
    sb_append_ch(sb, L'"');
    for (; s && *s; s++) {
        wchar_t c = *s;
        switch (c) {
        case L'"': sb_append(sb, L"\\\""); break;
        case L'\\': sb_append(sb, L"\\\\"); break;
        case L'\n': sb_append(sb, L"\\n"); break;
        case L'\r': sb_append(sb, L"\\r"); break;
        case L'\t': sb_append(sb, L"\\t"); break;
        default:
            if (c < 32) {
                wchar_t t[8];
                _snwprintf(t, 8, L"\\u%04x", (unsigned)c);
                sb_append(sb, t);
            } else {
                sb_append_ch(sb, c);
            }
        }
    }
    sb_append_ch(sb, L'"');
}

static void sb_append_kv_str(StrBuf *sb, const wchar_t *key, const wchar_t *val, BOOL first) {
    if (!first) sb_append_ch(sb, L',');
    sb_append_json_str(sb, key);
    sb_append_ch(sb, L':');
    sb_append_json_str(sb, val);
}

static void sb_append_kv_int(StrBuf *sb, const wchar_t *key, long long val, BOOL first) {
    if (!first) sb_append_ch(sb, L',');
    sb_append_json_str(sb, key);
    sb_append_ch(sb, L':');
    sb_append_int(sb, val);
}

static void sb_append_kv_bool(StrBuf *sb, const wchar_t *key, BOOL val, BOOL first) {
    if (!first) sb_append_ch(sb, L',');
    sb_append_json_str(sb, key);
    sb_append_ch(sb, L':');
    sb_append(sb, val ? L"true" : L"false");
}

static BOOL json_find_value(const wchar_t *json, const wchar_t *key, const wchar_t **out) {
    wchar_t pat[160];
    _snwprintf(pat, 160, L"\"%ls\"", key);
    const wchar_t *p = json;
    while ((p = wcsstr(p, pat)) != NULL) {
        const wchar_t *q = p + wcslen(pat);
        while (*q == L' ' || *q == L'\t' || *q == L'\r' || *q == L'\n') q++;
        if (*q == L':') {
            q++;
            while (*q == L' ' || *q == L'\t' || *q == L'\r' || *q == L'\n') q++;
            *out = q;
            return TRUE;
        }
        p += wcslen(pat);
    }
    return FALSE;
}

static BOOL json_get_string(const wchar_t *json, const wchar_t *key, wchar_t *out, size_t out_n) {
    if (out_n == 0) return FALSE;
    out[0] = 0;
    const wchar_t *v = NULL;
    if (!json_find_value(json, key, &v) || *v != L'"') return FALSE;
    v++;
    size_t o = 0;
    while (*v && *v != L'"') {
        wchar_t c = *v++;
        if (c == L'\\' && *v) {
            wchar_t e = *v++;
            switch (e) {
            case L'n': c = L'\n'; break;
            case L'r': c = L'\r'; break;
            case L't': c = L'\t'; break;
            case L'"': c = L'"'; break;
            case L'\\': c = L'\\'; break;
            case L'/': c = L'/'; break;
            case L'u': {
                wchar_t hex[5] = {v[0], v[1], v[2], v[3], 0};
                if (wcslen(hex) == 4) {
                    unsigned code = (unsigned)wcstoul(hex, NULL, 16);
                    c = (wchar_t)code;
                    v += 4;
                } else {
                    c = L'?';
                }
                break;
            }
            default: c = e; break;
            }
        }
        if (o + 1 < out_n) out[o++] = c;
    }
    out[o] = 0;
    return TRUE;
}

static BOOL json_get_bool(const wchar_t *json, const wchar_t *key, BOOL *val) {
    const wchar_t *v = NULL;
    if (!json_find_value(json, key, &v)) return FALSE;
    if (wcsncmp(v, L"true", 4) == 0) {
        *val = TRUE;
        return TRUE;
    }
    if (wcsncmp(v, L"false", 5) == 0) {
        *val = FALSE;
        return TRUE;
    }
    return FALSE;
}

static void send_json(StrBuf *sb) {
    if (g_wv_webview) {
        g_wv_webview->lpVtbl->PostWebMessageAsJson(g_wv_webview, sb->buf);
    }
}

static void send_toast(const wchar_t *level, const wchar_t *text) {
    StrBuf sb;
    sb_init(&sb, 512);
    sb_append(&sb, L"{");
    sb_append_kv_str(&sb, L"event", L"toast", TRUE);
    sb_append_kv_str(&sb, L"level", level, FALSE);
    sb_append_kv_str(&sb, L"text", text, FALSE);
    sb_append(&sb, L"}");
    send_json(&sb);
    sb_free(&sb);
}

/* ------------------------------------------------------------------------- */
/* Файловые и строковые утилиты                                              */
/* ------------------------------------------------------------------------- */
static BOOL is_ws_char(wchar_t c) {
    return c == L' ' || c == L'\t' || c == L'\r' || c == L'\n';
}

static void trim_inplace(wchar_t *s) {
    wchar_t *p = s;
    while (is_ws_char(*p)) p++;
    if (p != s) memmove(s, p, (wcslen(p) + 1) * sizeof(wchar_t));
    size_t len = wcslen(s);
    while (len > 0 && is_ws_char(s[len - 1])) s[--len] = 0;
}

static BOOL file_exists(const wchar_t *path) {
    DWORD a = GetFileAttributesW(path);
    return (a != INVALID_FILE_ATTRIBUTES) && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

static BOOL dir_exists(const wchar_t *path) {
    DWORD a = GetFileAttributesW(path);
    return (a != INVALID_FILE_ATTRIBUTES) && (a & FILE_ATTRIBUTE_DIRECTORY);
}

static long long file_size_of(const wchar_t *path) {
    WIN32_FILE_ATTRIBUTE_DATA data;
    if (!GetFileAttributesExW(path, GetFileExInfoStandard, &data)) return 0;
    LARGE_INTEGER size;
    size.HighPart = data.nFileSizeHigh;
    size.LowPart = data.nFileSizeLow;
    return size.QuadPart;
}

static void path_join(wchar_t *out, size_t n, const wchar_t *a, const wchar_t *b) {
    _snwprintf(out, n, L"%ls\\%ls", a, b);
    out[n - 1] = 0;
}

static void ensure_dir(const wchar_t *path) {
    if (!dir_exists(path)) CreateDirectoryW(path, NULL);
}

static void strip_filename(wchar_t *path) {
    wchar_t *slash = wcsrchr(path, L'\\');
    if (slash) *slash = 0;
}

static void parent_dir(wchar_t *path) {
    size_t len = wcslen(path);
    while (len > 0 && path[len - 1] != L'\\') len--;
    if (len > 0) path[len - 1] = 0;
    else wcscpy(path, L"");
}

static wchar_t *wide_from_cp(const char *data, int len, UINT cp) {
    int wlen = MultiByteToWideChar(cp, 0, data, len, NULL, 0);
    if (wlen <= 0) return NULL;
    wchar_t *w = (wchar_t *)malloc(((size_t)wlen + 1) * sizeof(wchar_t));
    if (!w) return NULL;
    MultiByteToWideChar(cp, 0, data, len, w, wlen);
    w[wlen] = 0;
    return w;
}

static wchar_t *read_text_file(const wchar_t *path) {
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return NULL;
    LARGE_INTEGER sz;
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart > 4 * 1024 * 1024) {
        CloseHandle(h);
        return NULL;
    }
    DWORD len = (DWORD)sz.QuadPart;
    char *raw = (char *)malloc((size_t)len + 1);
    if (!raw) {
        CloseHandle(h);
        return NULL;
    }
    DWORD got = 0;
    BOOL ok = ReadFile(h, raw, len, &got, NULL);
    CloseHandle(h);
    if (!ok) {
        free(raw);
        return NULL;
    }
    raw[got] = 0;
    DWORD start = 0;
    if (got >= 3 && (unsigned char)raw[0] == 0xEF && (unsigned char)raw[1] == 0xBB && (unsigned char)raw[2] == 0xBF)
        start = 3;
    wchar_t *w = wide_from_cp(raw + start, (int)(got - start), CP_UTF8);
    if (!w) w = wide_from_cp(raw, (int)got, CP_ACP);
    free(raw);
    return w;
}

static BOOL write_text_file(const wchar_t *path, const wchar_t *text) {
    int len = WideCharToMultiByte(CP_UTF8, 0, text, -1, NULL, 0, NULL, NULL);
    if (len <= 0) return FALSE;
    char *raw = (char *)malloc((size_t)len);
    if (!raw) return FALSE;
    WideCharToMultiByte(CP_UTF8, 0, text, -1, raw, len, NULL, NULL);
    HANDLE h = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        free(raw);
        return FALSE;
    }
    DWORD written = 0;
    BOOL ok = WriteFile(h, raw, (DWORD)(len - 1), &written, NULL);
    CloseHandle(h);
    free(raw);
    return ok;
}

static void open_url(const wchar_t *url) {
    ShellExecuteW(g_main, L"open", url, NULL, NULL, SW_SHOWNORMAL);
}

static void open_path(const wchar_t *path) {
    ShellExecuteW(g_main, L"open", path, NULL, NULL, SW_SHOWNORMAL);
}

/* ------------------------------------------------------------------------- */
/* Секреты                                                                   */
/* ------------------------------------------------------------------------- */
static void b64url_encode(const unsigned char *in, int len, wchar_t *out) {
    static const wchar_t tbl[] = L"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    int i = 0, o = 0;
    for (i = 0; i + 2 < len; i += 3) {
        unsigned int v = ((unsigned int)in[i] << 16) | ((unsigned int)in[i + 1] << 8) | (unsigned int)in[i + 2];
        out[o++] = tbl[(v >> 18) & 63];
        out[o++] = tbl[(v >> 12) & 63];
        out[o++] = tbl[(v >> 6) & 63];
        out[o++] = tbl[v & 63];
    }
    if (len - i == 1) {
        unsigned int v = ((unsigned int)in[i] << 16);
        out[o++] = tbl[(v >> 18) & 63];
        out[o++] = tbl[(v >> 12) & 63];
        out[o++] = L'=';
        out[o++] = L'=';
    } else if (len - i == 2) {
        unsigned int v = ((unsigned int)in[i] << 16) | ((unsigned int)in[i + 1] << 8);
        out[o++] = tbl[(v >> 18) & 63];
        out[o++] = tbl[(v >> 12) & 63];
        out[o++] = tbl[(v >> 6) & 63];
        out[o++] = L'=';
    }
    out[o] = 0;
}

static BOOL make_secret(int nbytes, wchar_t *out) {
    unsigned char buf[64];
    if (nbytes < 1 || nbytes > 64) return FALSE;
    if (BCryptGenRandom(NULL, buf, (ULONG)nbytes, BCRYPT_USE_SYSTEM_PREFERRED_RNG) != 0) return FALSE;
    b64url_encode(buf, nbytes, out);
    return TRUE;
}

static BOOL is_valid_fernet_key(const wchar_t *key) {
    size_t len = wcslen(key);
    if (len != 44 || key[43] != L'=') return FALSE;
    for (size_t i = 0; i < 43; i++) {
        wchar_t c = key[i];
        int ok = (c >= L'A' && c <= L'Z') || (c >= L'a' && c <= L'z') || (c >= L'0' && c <= L'9') || c == L'-' || c == L'_';
        if (!ok) return FALSE;
    }
    return TRUE;
}

/* ------------------------------------------------------------------------- */
/* Поля .env                                                                 */
/* ------------------------------------------------------------------------- */
static void add_field(const wchar_t *key, const wchar_t *def, BOOL secret) {
    if (g_fields_n >= MAX_FIELDS) return;
    g_fields[g_fields_n].key = key;
    g_fields[g_fields_n].def = def;
    g_fields[g_fields_n].secret = secret;
    wcsncpy(g_fields[g_fields_n].value, def, MAX_PATH_LONG - 1);
    g_fields[g_fields_n].value[MAX_PATH_LONG - 1] = 0;
    g_fields_n++;
}

static EnvField *find_field(const wchar_t *key) {
    for (int i = 0; i < g_fields_n; i++) {
        if (_wcsicmp(g_fields[i].key, key) == 0) return &g_fields[i];
    }
    return NULL;
}

static void init_fields(void) {
    add_field(L"APP_HOST", L"127.0.0.1", FALSE);
    add_field(L"APP_PORT", L"8000", FALSE);
    add_field(L"ADMIN_EMAIL", L"admin@example.com", FALSE);
    add_field(L"ADMIN_PASSWORD", L"change-me-strong-password", TRUE);
    add_field(L"ENCRYPTION_KEY", L"", TRUE);
    add_field(L"JWT_SECRET", L"", TRUE);
    add_field(L"DATABASE_URL", L"sqlite+aiosqlite:///./data/bridge.db", FALSE);
    add_field(L"DEEPSEEK_BASE_URL", L"https://chat.deepseek.com", FALSE);
    add_field(L"CORS_ORIGINS", L"http://localhost:5173,http://localhost:3000", FALSE);
    add_field(L"MAX_QUEUE_SIZE", L"50", FALSE);
    add_field(L"QUEUE_TIMEOUT_SECONDS", L"60", FALSE);
    add_field(L"DEFAULT_SESSION_COOLDOWN_SECONDS", L"2.0", FALSE);
    add_field(L"GENERATION_TIMEOUT_SECONDS", L"120", FALSE);
    add_field(L"GLOBAL_RATE_LIMIT_RPM", L"20", FALSE);
    add_field(L"GLOBAL_RATE_LIMIT_RPH", L"200", FALSE);
    add_field(L"GLOBAL_RATE_LIMIT_RPD", L"500", FALSE);
}

static void load_env_file(void) {
    wchar_t env_path[MAX_PATH], example_path[MAX_PATH];
    path_join(env_path, MAX_PATH, g_root, L"backend\\.env");
    path_join(example_path, MAX_PATH, g_root, L".env.example");
    for (int i = 0; i < g_fields_n; i++) {
        wcsncpy(g_fields[i].value, g_fields[i].def, MAX_PATH_LONG - 1);
        g_fields[i].value[MAX_PATH_LONG - 1] = 0;
    }
    g_headless = TRUE;
    wchar_t *text = read_text_file(env_path);
    if (!text) text = read_text_file(example_path);
    if (!text) return;

    wchar_t *p = text;
    while (*p) {
        wchar_t *line = p;
        while (*p && *p != L'\n' && *p != L'\r') p++;
        size_t len = (size_t)(p - line);
        while (*p == L'\r' || *p == L'\n') p++;
        if (len == 0) continue;
        wchar_t tmp[1024];
        if (len >= 1023) len = 1023;
        memcpy(tmp, line, len * sizeof(wchar_t));
        tmp[len] = 0;
        trim_inplace(tmp);
        if (tmp[0] == L'#' || tmp[0] == 0) continue;
        wchar_t *eq = wcschr(tmp, L'=');
        if (!eq) continue;
        *eq = 0;
        trim_inplace(tmp);
        wchar_t *val = eq + 1;
        trim_inplace(val);
        size_t vl = wcslen(val);
        if (vl >= 2 && ((val[0] == L'"' && val[vl - 1] == L'"') || (val[0] == L'\'' && val[vl - 1] == L'\''))) {
            val[vl - 1] = 0;
            val++;
        }
        if (_wcsicmp(tmp, L"PLAYWRIGHT_HEADLESS") == 0) {
            g_headless = (_wcsicmp(val, L"true") == 0 || wcscmp(val, L"1") == 0 || _wcsicmp(val, L"yes") == 0);
            continue;
        }
        EnvField *f = find_field(tmp);
        if (f) {
            wcsncpy(f->value, val, MAX_PATH_LONG - 1);
            f->value[MAX_PATH_LONG - 1] = 0;
        }
    }
    free(text);
}

static BOOL validate_settings_values(wchar_t *err, size_t errn) {
    EnvField *f = find_field(L"APP_PORT");
    int port = f ? _wtoi(f->value) : 0;
    if (port < 1 || port > 65535) {
        _snwprintf(err, errn, tr(L"APP_PORT: введите число от 1 до 65535.", L"APP_PORT: enter a number from 1 to 65535."));
        return FALSE;
    }
    f = find_field(L"ADMIN_EMAIL");
    if (!f || !wcschr(f->value, L'@') || wcslen(f->value) < 5) {
        _snwprintf(err, errn, tr(L"ADMIN_EMAIL: укажите корректный email, например admin@example.com.", L"ADMIN_EMAIL: enter a valid email, for example admin@example.com."));
        return FALSE;
    }
    f = find_field(L"ADMIN_PASSWORD");
    if (!f || wcslen(f->value) < 4) {
        _snwprintf(err, errn, tr(L"ADMIN_PASSWORD: пароль должен быть не короче 4 символов.", L"ADMIN_PASSWORD: the password must be at least 4 characters long."));
        return FALSE;
    }
    f = find_field(L"ENCRYPTION_KEY");
    if (!f || !is_valid_fernet_key(f->value)) {
        _snwprintf(err, errn, tr(L"ENCRYPTION_KEY: нужен корректный Fernet-ключ из 44 символов. Нажмите «Сгенерировать ENCRYPTION_KEY».", L"ENCRYPTION_KEY: a valid 44-character Fernet key is required. Click “Generate ENCRYPTION_KEY”."));
        return FALSE;
    }
    f = find_field(L"JWT_SECRET");
    if (!f || wcslen(f->value) < 16) {
        _snwprintf(err, errn, tr(L"JWT_SECRET: секрет должен быть не короче 16 символов. Нажмите «Сгенерировать JWT_SECRET».", L"JWT_SECRET: the secret must be at least 16 characters long. Click “Generate JWT_SECRET”."));
        return FALSE;
    }
    const wchar_t *num_keys[] = {L"MAX_QUEUE_SIZE", L"QUEUE_TIMEOUT_SECONDS", L"DEFAULT_SESSION_COOLDOWN_SECONDS",
                                 L"GENERATION_TIMEOUT_SECONDS"};
    for (int i = 0; i < 4; i++) {
        f = find_field(num_keys[i]);
        wchar_t *endp = NULL;
        double d = f ? wcstod(f->value, &endp) : -1;
        if (!f || f->value[0] == 0 || endp == f->value || *endp != 0 || d < 0) {
            _snwprintf(err, errn, tr(L"%ls: введите неотрицательное число.", L"%ls: enter a non-negative number."), num_keys[i]);
            return FALSE;
        }
    }
    struct {
        const wchar_t *key;
        long lo;
        long hi;
    } int_limits[] = {
        {L"GLOBAL_RATE_LIMIT_RPM", 1, 600},
        {L"GLOBAL_RATE_LIMIT_RPH", 1, 10000},
        {L"GLOBAL_RATE_LIMIT_RPD", 1, 100000},
    };
    for (int i = 0; i < 3; i++) {
        f = find_field(int_limits[i].key);
        wchar_t *endp = NULL;
        long v = f ? wcstol(f->value, &endp, 10) : 0;
        if (!f || f->value[0] == 0 || endp == f->value || *endp != 0 || v < int_limits[i].lo || v > int_limits[i].hi) {
            _snwprintf(err, errn, tr(L"%ls: введите целое число от %ld до %ld (лимит запросов для защиты аккаунта от бана).", L"%ls: enter an integer from %ld to %ld (request limit protecting the account from a ban)."),
                       int_limits[i].key, int_limits[i].lo, int_limits[i].hi);
            return FALSE;
        }
    }
    return TRUE;
}

static BOOL save_env_to_disk(void) {
    wchar_t env_path[MAX_PATH], example_path[MAX_PATH];
    path_join(env_path, MAX_PATH, g_root, L"backend\\.env");
    path_join(example_path, MAX_PATH, g_root, L".env.example");

    wchar_t *orig = read_text_file(env_path);
    if (!orig) orig = read_text_file(example_path);
    if (!orig) orig = _wcsdup(L"");
    if (!orig) return FALSE;

    StrBuf out;
    sb_init(&out, 8192);
    BOOL written[MAX_FIELDS + 1];
    ZeroMemory(written, sizeof(written));
    BOOL headless_written = FALSE;

    wchar_t *p = orig;
    while (*p) {
        wchar_t *line = p;
        while (*p && *p != L'\n' && *p != L'\r') p++;
        size_t len = (size_t)(p - line);
        while (*p == L'\r' || *p == L'\n') p++;
        if (len == 0) {
            sb_append(&out, L"\r\n");
            continue;
        }
        wchar_t tmp[2048];
        if (len >= 2047) len = 2047;
        memcpy(tmp, line, len * sizeof(wchar_t));
        tmp[len] = 0;
        wchar_t trimmed[2048];
        wcscpy(trimmed, tmp);
        trim_inplace(trimmed);
        wchar_t *eq = wcschr(trimmed, L'=');
        BOOL replaced = FALSE;
        if (eq && trimmed[0] != L'#') {
            *eq = 0;
            trim_inplace(trimmed);
            if (_wcsicmp(trimmed, L"PLAYWRIGHT_HEADLESS") == 0) {
                sb_append(&out, g_headless ? L"PLAYWRIGHT_HEADLESS=true\r\n" : L"PLAYWRIGHT_HEADLESS=false\r\n");
                headless_written = TRUE;
                replaced = TRUE;
            } else {
                for (int i = 0; i < g_fields_n; i++) {
                    if (!written[i] && _wcsicmp(trimmed, g_fields[i].key) == 0) {
                        sb_append(&out, g_fields[i].key);
                        sb_append_ch(&out, L'=');
                        sb_append(&out, g_fields[i].value);
                        sb_append(&out, L"\r\n");
                        written[i] = TRUE;
                        replaced = TRUE;
                        break;
                    }
                }
            }
        }
        if (!replaced) {
            sb_append(&out, tmp);
            sb_append(&out, L"\r\n");
        }
    }
    for (int i = 0; i < g_fields_n; i++) {
        if (!written[i]) {
            sb_append(&out, g_fields[i].key);
            sb_append_ch(&out, L'=');
            sb_append(&out, g_fields[i].value);
            sb_append(&out, L"\r\n");
        }
    }
    if (!headless_written) {
        sb_append(&out, g_headless ? L"PLAYWRIGHT_HEADLESS=true\r\n" : L"PLAYWRIGHT_HEADLESS=false\r\n");
    }
    BOOL ok = write_text_file(env_path, out.buf);
    sb_free(&out);
    free(orig);
    return ok;
}

/* ------------------------------------------------------------------------- */
/* Процессы                                                                  */
/* ------------------------------------------------------------------------- */
static BOOL try_connect_family(int family, int port) {
    SOCKET s = socket(family, SOCK_STREAM, IPPROTO_TCP);
    if (s == INVALID_SOCKET) return FALSE;
    u_long nb = 1;
    ioctlsocket(s, FIONBIO, &nb);
    struct sockaddr_storage ss;
    ZeroMemory(&ss, sizeof(ss));
    int slen = 0;
    if (family == AF_INET) {
        struct sockaddr_in *a = (struct sockaddr_in *)&ss;
        a->sin_family = AF_INET;
        a->sin_port = htons((u_short)port);
        a->sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        slen = sizeof(*a);
    } else {
        struct sockaddr_in6 *a = (struct sockaddr_in6 *)&ss;
        a->sin6_family = AF_INET6;
        a->sin6_port = htons((u_short)port);
        a->sin6_addr = in6addr_loopback;
        slen = sizeof(*a);
    }
    int r = connect(s, (struct sockaddr *)&ss, slen);
    BOOL ok = FALSE;
    if (r == 0) {
        ok = TRUE;
    } else if (WSAGetLastError() == WSAEWOULDBLOCK) {
        fd_set wf, ef;
        FD_ZERO(&wf);
        FD_ZERO(&ef);
        FD_SET(s, &wf);
        FD_SET(s, &ef);
        struct timeval tv;
        tv.tv_sec = 0;
        tv.tv_usec = 150000;
        if (select(0, NULL, &wf, &ef, &tv) > 0 && FD_ISSET(s, &wf) && !FD_ISSET(s, &ef)) ok = TRUE;
    }
    closesocket(s);
    return ok;
}

static BOOL port_open(int port) {
    if (try_connect_family(AF_INET, port)) return TRUE;
    return try_connect_family(AF_INET6, port);
}

static HANDLE create_kill_job(void) {
    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (!job) return NULL;
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION jeli;
    ZeroMemory(&jeli, sizeof(jeli));
    jeli.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, &jeli, sizeof(jeli))) {
        CloseHandle(job);
        return NULL;
    }
    return job;
}

static BOOL spawn_hidden_job(const wchar_t *cmdline, const wchar_t *workdir, ChildProc *cp) {
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    wchar_t cmdbuf[4096];
    wcsncpy(cmdbuf, cmdline, 4095);
    cmdbuf[4095] = 0;

    HANDLE job = create_kill_job();
    if (!CreateProcessW(NULL, cmdbuf, NULL, NULL, FALSE, CREATE_NO_WINDOW | CREATE_SUSPENDED, NULL, workdir, &si, &pi)) {
        if (job) CloseHandle(job);
        return FALSE;
    }
    if (job) AssignProcessToJobObject(job, pi.hProcess);
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    if (cp->hProcess) CloseHandle(cp->hProcess);
    if (cp->hJob) CloseHandle(cp->hJob);
    cp->hProcess = pi.hProcess;
    cp->hJob = job;
    cp->running = TRUE;
    return TRUE;
}

static void finish_child(ChildProc *cp) {
    if (cp->hJob) {
        TerminateJobObject(cp->hJob, 0);
        CloseHandle(cp->hJob);
        cp->hJob = NULL;
    }
    if (cp->hProcess) {
        WaitForSingleObject(cp->hProcess, 1500);
        CloseHandle(cp->hProcess);
        cp->hProcess = NULL;
    }
    cp->running = FALSE;
}

/* ------------------------------------------------------------------------- */
/* Логи для веб-интерфейса                                                   */
/* ------------------------------------------------------------------------- */
static void logbuf_init(LogBuf *lb, const wchar_t *file_name) {
    lb->file_name = file_name;
    lb->cap = 1024;
    lb->text = (wchar_t *)malloc(lb->cap * sizeof(wchar_t));
    lb->text[0] = 0;
    lb->len = 0;
    lb->offset = 0;
}

static void logbuf_path(LogBuf *lb, wchar_t *out, size_t n) {
    wchar_t logs_dir[MAX_PATH];
    path_join(logs_dir, MAX_PATH, g_root, L"logs");
    path_join(out, n, logs_dir, lb->file_name);
}

static void logbuf_clear_mem(LogBuf *lb) {
    lb->len = 0;
    if (lb->text) lb->text[0] = 0;
}

static void logbuf_append(LogBuf *lb, const wchar_t *text) {
    if (!text || !*text) return;
    size_t n = wcslen(text);
    if (lb->len + n + 1 > lb->cap) {
        size_t nc = (lb->len + n + 1) * 2;
        lb->text = (wchar_t *)realloc(lb->text, nc * sizeof(wchar_t));
        lb->cap = nc;
    }
    memcpy(lb->text + lb->len, text, (n + 1) * sizeof(wchar_t));
    lb->len += n;
    if (lb->len > LOG_CAP) {
        size_t cut = lb->len - LOG_CAP;
        memmove(lb->text, lb->text + cut, (LOG_CAP + 1) * sizeof(wchar_t));
        lb->len = LOG_CAP;
    }
}

static void send_log_text(int which, const wchar_t *text) {
    if (!text || !*text || !g_wv_ready) return;
    static const wchar_t *names[3] = {L"backend", L"bot", L"diag"};
    StrBuf sb;
    sb_init(&sb, 1024 + wcslen(text));
    sb_append(&sb, L"{");
    sb_append_kv_str(&sb, L"event", L"log", TRUE);
    sb_append_kv_str(&sb, L"which", names[which], FALSE);
    sb_append_kv_str(&sb, L"text", text, FALSE);
    sb_append(&sb, L"}");
    send_json(&sb);
    sb_free(&sb);
}

static void log_push(int which, const wchar_t *text) {
    if (!text || !*text) return;
    logbuf_append(&g_logs[which], text);
    send_log_text(which, text);
}

static void log_send_cleared(int which) {
    static const wchar_t *names[3] = {L"backend", L"bot", L"diag"};
    StrBuf sb;
    sb_init(&sb, 128);
    sb_append(&sb, L"{");
    sb_append_kv_str(&sb, L"event", L"cleared", TRUE);
    sb_append_kv_str(&sb, L"which", names[which], FALSE);
    sb_append(&sb, L"}");
    send_json(&sb);
    sb_free(&sb);
}

static void logbuf_poll(int which, BOOL notify) {
    LogBuf *lb = &g_logs[which];
    wchar_t path[MAX_PATH];
    logbuf_path(lb, path, MAX_PATH);
    HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return;
    LARGE_INTEGER sz;
    if (!GetFileSizeEx(h, &sz)) {
        CloseHandle(h);
        return;
    }
    if (sz.QuadPart < lb->offset) lb->offset = 0;
    if (sz.QuadPart <= lb->offset) {
        CloseHandle(h);
        return;
    }
    LARGE_INTEGER pos;
    pos.QuadPart = lb->offset;
    SetFilePointerEx(h, pos, NULL, FILE_BEGIN);
    long long remain = sz.QuadPart - lb->offset;
    DWORD to_read = (DWORD)(remain > 16384 ? 16384 : remain);
    char *raw = (char *)malloc((size_t)to_read + 1);
    if (!raw) {
        CloseHandle(h);
        return;
    }
    DWORD got = 0;
    if (ReadFile(h, raw, to_read, &got, NULL) && got > 0) {
        raw[got] = 0;
        lb->offset += got;
        wchar_t *w = wide_from_cp(raw, (int)got, CP_UTF8);
        if (!w) w = wide_from_cp(raw, (int)got, CP_ACP);
        if (w) {
            if (raw[got - 1] != '\n') {
                size_t n = wcslen(w);
                wchar_t *w2 = (wchar_t *)realloc(w, (n + 3) * sizeof(wchar_t));
                if (w2) {
                    w = w2;
                    w[n] = L'\r';
                    w[n + 1] = L'\n';
                    w[n + 2] = 0;
                }
            }
            logbuf_append(lb, w);
            if (notify) send_log_text(which, w);
            free(w);
        }
    }
    free(raw);
    CloseHandle(h);
}

static void log_load_initial(void) {
    for (int i = 0; i < 3; i++) {
        LogBuf *lb = &g_logs[i];
        wchar_t path[MAX_PATH];
        logbuf_path(lb, path, MAX_PATH);
        long long size = file_size_of(path);
        lb->offset = size;
        // Подгружаем последние ~8 КБ существующего файла для отображения.
        HANDLE h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING,
                               FILE_ATTRIBUTE_NORMAL, NULL);
        if (h == INVALID_HANDLE_VALUE) continue;
        LARGE_INTEGER start;
        long long take = size > 8000 ? 8000 : size;
        start.QuadPart = size - take;
        SetFilePointerEx(h, start, NULL, FILE_BEGIN);
        char *raw = (char *)malloc((size_t)take + 1);
        if (raw) {
            DWORD got = 0;
            if (ReadFile(h, raw, (DWORD)take, &got, NULL) && got > 0) {
                raw[got] = 0;
                wchar_t *w = wide_from_cp(raw, (int)got, CP_UTF8);
                if (!w) w = wide_from_cp(raw, (int)got, CP_ACP);
                if (w) {
                    logbuf_append(lb, w);
                    free(w);
                }
            }
            free(raw);
        }
        CloseHandle(h);
    }
}

static void log_clear(int which) {
    LogBuf *lb = &g_logs[which];
    logbuf_clear_mem(lb);
    wchar_t path[MAX_PATH];
    logbuf_path(lb, path, MAX_PATH);
    lb->offset = file_size_of(path);
    log_send_cleared(which);
}

static void log_reset_file(int which) {
    LogBuf *lb = &g_logs[which];
    wchar_t path[MAX_PATH];
    logbuf_path(lb, path, MAX_PATH);
    HANDLE h = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, CREATE_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    lb->offset = 0;
    logbuf_clear_mem(lb);
    log_send_cleared(which);
}

/* ------------------------------------------------------------------------- */
/* Проверки окружения                                                        */
/* ------------------------------------------------------------------------- */
static BOOL has_chromium_dir(const wchar_t *browsers) {
    if (!dir_exists(browsers)) return FALSE;
    wchar_t pattern[MAX_PATH];
    path_join(pattern, MAX_PATH, browsers, L"chromium-*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE) return FALSE;
    FindClose(h);
    return TRUE;
}

static int current_backend_port(void) {
    EnvField *f = find_field(L"APP_PORT");
    int port = f ? _wtoi(f->value) : 0;
    if (port < 1 || port > 65535) port = 8000;
    return port;
}

typedef struct {
    BOOL ok;
    wchar_t text[512];
} CheckItem;

static int build_checks(CheckItem *items, int max_items) {
    wchar_t backend_dir[MAX_PATH], python_exe[MAX_PATH], env_path[MAX_PATH], logs_dir[MAX_PATH], line[600];
    path_join(backend_dir, MAX_PATH, g_root, L"backend");
    path_join(python_exe, MAX_PATH, backend_dir, L".venv\\Scripts\\python.exe");
    path_join(env_path, MAX_PATH, backend_dir, L".env");
    path_join(logs_dir, MAX_PATH, g_root, L"logs");
    int port = current_backend_port();
    int n = 0;

    if (n < max_items) {
        _snwprintf(items[n].text, 512, tr(L"Проект: %ls", L"Project: %ls"), g_root);
        items[n].ok = dir_exists(backend_dir);
        n++;
    }
    if (n < max_items) {
        _snwprintf(items[n].text, 512, tr(L"Python venv (backend\\.venv): %ls", L"Python venv (backend\\.venv): %ls"), file_exists(python_exe) ? tr(L"найден", L"found") : tr(L"не найден", L"not found"));
        items[n].ok = file_exists(python_exe);
        n++;
    }
    if (n < max_items) {
        _snwprintf(items[n].text, 512, tr(L"Файл backend\\.env: %ls", L"backend\\.env file: %ls"), file_exists(env_path) ? tr(L"найден", L"found") : tr(L"не найден", L"not found"));
        items[n].ok = file_exists(env_path);
        n++;
    }
    if (n < max_items) {
        _snwprintf(items[n].text, 512, tr(L"Браузер Playwright: %ls (%ls)", L"Playwright browser: %ls (%ls)"), has_chromium_dir(g_browsers) ? tr(L"найден", L"found") : tr(L"не найден", L"not found"), g_browsers);
        items[n].ok = has_chromium_dir(g_browsers);
        n++;
    }
    if (n < max_items) {
        _snwprintf(items[n].text, 512, tr(L"Папка logs: %ls", L"logs folder: %ls"), dir_exists(logs_dir) ? tr(L"готова", L"ready") : tr(L"будет создана", L"will be created"));
        items[n].ok = dir_exists(logs_dir);
        n++;
    }
    if (n < max_items) {
        BOOL busy = port_open(port);
        _snwprintf(line, 600, tr(L"Порт %d: %ls", L"Port %d: %ls"), port, busy ? tr(L"занят сервисом", L"in use") : tr(L"свободен", L"free"));
        wcsncpy(items[n].text, line, 511);
        items[n].text[511] = 0;
        items[n].ok = !busy || g_backend.running;
        n++;
    }
    return n;
}

static void append_checks_json(StrBuf *sb) {
    CheckItem items[8];
    int n = build_checks(items, 8);
    sb_append(sb, L"[");
    for (int i = 0; i < n; i++) {
        if (i > 0) sb_append(sb, L",");
        sb_append(sb, L"{\"ok\":");
        sb_append(sb, items[i].ok ? L"true" : L"false");
        sb_append(sb, L",\"text\":");
        sb_append_json_str(sb, items[i].text);
        sb_append(sb, L"}");
    }
    sb_append(sb, L"]");
}

/* ------------------------------------------------------------------------- */
/* Отправка состояния в UI                                                   */
/* ------------------------------------------------------------------------- */
static void send_state(void) {
    if (!g_wv_ready || !g_wv_webview) return;
    StrBuf sb;
    sb_init(&sb, 8192);
    sb_append(&sb, L"{");
    sb_append_kv_str(&sb, L"event", L"state", TRUE);
    sb_append_kv_bool(&sb, L"backendRunning", g_backend.running, FALSE);
    sb_append_kv_int(&sb, L"backendPort", current_backend_port(), FALSE);
    sb_append_kv_bool(&sb, L"botRunning", g_bot.running, FALSE);
    sb_append_kv_bool(&sb, L"diagRunning", g_diag.running, FALSE);
    sb_append_kv_str(&sb, L"root", g_root, FALSE);
    sb_append_kv_str(&sb, L"theme", g_theme_id, FALSE);
    sb_append_kv_str(&sb, L"language", g_lang, FALSE);
    sb_append_kv_str(&sb, L"browsersPath", g_browsers, FALSE);
    sb_append_kv_bool(&sb, L"headless", g_headless, FALSE);

    sb_append(&sb, L",\"fields\":[");
    for (int i = 0; i < g_fields_n; i++) {
        if (i > 0) sb_append(&sb, L",");
        sb_append(&sb, L"{");
        sb_append_kv_str(&sb, L"key", g_fields[i].key, TRUE);
        sb_append_kv_str(&sb, L"value", g_fields[i].value, FALSE);
        sb_append_kv_bool(&sb, L"secret", g_fields[i].secret, FALSE);
        sb_append(&sb, L"}");
    }
    sb_append(&sb, L"],\"bot\":{");
    sb_append_kv_str(&sb, L"token", g_bot_token, TRUE);
    sb_append_kv_str(&sb, L"baseUrl", g_bot_base_url, FALSE);
    sb_append_kv_str(&sb, L"apiKey", g_bot_api_key, FALSE);
    sb_append_kv_str(&sb, L"model", g_bot_model, FALSE);
    sb_append_kv_str(&sb, L"systemPrompt", g_bot_system_prompt, FALSE);
    sb_append(&sb, L"},\"logs\":{");
    sb_append_kv_str(&sb, L"backend", g_logs[0].text ? g_logs[0].text : L"", TRUE);
    sb_append_kv_str(&sb, L"bot", g_logs[1].text ? g_logs[1].text : L"", FALSE);
    sb_append_kv_str(&sb, L"diag", g_logs[2].text ? g_logs[2].text : L"", FALSE);
    sb_append(&sb, L"}}");
    send_json(&sb);
    sb_free(&sb);
}

static void send_status(void) {
    if (!g_wv_ready || !g_wv_webview) return;
    StrBuf sb;
    sb_init(&sb, 1024);
    sb_append(&sb, L"{");
    sb_append_kv_str(&sb, L"event", L"status", TRUE);
    sb_append_kv_bool(&sb, L"backendRunning", g_backend.running, FALSE);
    sb_append_kv_int(&sb, L"backendPort", current_backend_port(), FALSE);
    sb_append_kv_bool(&sb, L"botRunning", g_bot.running, FALSE);
    sb_append_kv_bool(&sb, L"diagRunning", g_diag.running, FALSE);
    sb_append_kv_bool(&sb, L"backendPortOpen", port_open(g_backend.running ? g_backend.port : current_backend_port()), FALSE);
    sb_append(&sb, L",\"checks\":");
    append_checks_json(&sb);
    sb_append(&sb, L"}");
    send_json(&sb);
    sb_free(&sb);
}

/* ------------------------------------------------------------------------- */
/* Команды Backend / Telegram-бот / Диагностика                              */
/* ------------------------------------------------------------------------- */
static BOOL ensure_logs_dir(void) {
    wchar_t logs_dir[MAX_PATH];
    path_join(logs_dir, MAX_PATH, g_root, L"logs");
    ensure_dir(logs_dir);
    return dir_exists(logs_dir);
}

static void start_backend(void) {
    wchar_t backend_dir[MAX_PATH], python_exe[MAX_PATH], env_path[MAX_PATH], logs_dir[MAX_PATH], log_path[MAX_PATH];
    path_join(backend_dir, MAX_PATH, g_root, L"backend");
    path_join(python_exe, MAX_PATH, backend_dir, L".venv\\Scripts\\python.exe");
    path_join(env_path, MAX_PATH, backend_dir, L".env");
    path_join(logs_dir, MAX_PATH, g_root, L"logs");
    path_join(log_path, MAX_PATH, logs_dir, L"backend.log");
    if (g_backend.running) {
        send_toast(L"info", tr(L"Backend уже запущен.", L"Backend is already running."));
        return;
    }
    if (!file_exists(python_exe)) {
        send_toast(L"error", tr(L"Не найден Python venv: backend\\.venv\\Scripts\\python.exe.", L"Python venv not found: backend\\.venv\\Scripts\\python.exe."));
        return;
    }
    if (!file_exists(env_path)) {
        send_toast(L"error", tr(L"Не найден backend\\.env. Откройте «Настройки» и сохраните файл.", L"backend\\.env not found. Open “Settings” and save the file."));
        return;
    }
    ensure_logs_dir();
    log_reset_file(0);
    SetEnvironmentVariableW(L"PLAYWRIGHT_BROWSERS_PATH", g_browsers);
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");
    SetEnvironmentVariableW(L"PYTHONUNBUFFERED", L"1");

    wchar_t host[128] = L"127.0.0.1";
    EnvField *fh = find_field(L"APP_HOST");
    if (fh && fh->value[0]) wcscpy(host, fh->value);
    int port = current_backend_port();
    g_backend.port = port;

    wchar_t cmd[4096];
    _snwprintf(cmd, 4096, L"cmd.exe /d /s /c \"\"%ls\" -m uvicorn app.main:app --host %ls --port %d > \"%ls\" 2>&1\"",
               python_exe, host, port, log_path);
    cmd[4095] = 0;
    if (!spawn_hidden_job(cmd, backend_dir, &g_backend)) {
        send_toast(L"error", tr(L"Не удалось запустить процесс Backend.", L"Failed to start the Backend process."));
        return;
    }
    wchar_t msg[512];
    _snwprintf(msg, 512, tr(L"Backend запускается: http://127.0.0.1:%d\r\n", L"Backend starting: http://127.0.0.1:%d\n\n"), port);
    log_push(0, msg);
    send_status();
}

static void stop_backend(void) {
    if (!g_backend.running) return;
    finish_child(&g_backend);
    log_push(0, tr(L"Backend остановлен.\r\n", L"Backend stopped.\n\n"));
    send_status();
}

static void open_login_helper(void) {
    wchar_t backend_dir[MAX_PATH], python_exe[MAX_PATH], cmd[2048];
    path_join(backend_dir, MAX_PATH, g_root, L"backend");
    path_join(python_exe, MAX_PATH, backend_dir, L".venv\\Scripts\\python.exe");
    if (!file_exists(python_exe)) {
        send_toast(L"error", tr(L"Не найден Python venv: backend\\.venv\\Scripts\\python.exe.", L"Python venv not found: backend\\.venv\\Scripts\\python.exe."));
        return;
    }
    SetEnvironmentVariableW(L"PLAYWRIGHT_BROWSERS_PATH", g_browsers);
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");
    _snwprintf(cmd, 2048, L"cmd.exe /d /k \"\"%ls\" -m app.bridge.login_helper --session ds-main\"",
               python_exe);
    cmd[2047] = 0;
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, CREATE_NEW_CONSOLE, NULL, backend_dir, &si, &pi)) {
        send_toast(L"error", tr(L"Не удалось открыть окно входа в DeepSeek.", L"Failed to open the DeepSeek login window."));
        return;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    send_toast(L"info", tr(L"Открыто окно входа в DeepSeek. Войдите в аккаунт и нажмите Enter в консоли.", L"DeepSeek login window opened. Sign in and press Enter in the console."));
}

static BOOL run_capture(const wchar_t *cmdline, const wchar_t *workdir, wchar_t *out, size_t out_n) {
    if (out_n == 0) return FALSE;
    out[0] = 0;
    SECURITY_ATTRIBUTES sa;
    ZeroMemory(&sa, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;
    HANDLE rd = NULL, wr = NULL;
    if (!CreatePipe(&rd, &wr, &sa, 0)) return FALSE;
    SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);
    HANDLE nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, NULL);
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = nul;
    si.hStdOutput = wr;
    si.hStdError = wr;
    wchar_t cmdbuf[4096];
    wcsncpy(cmdbuf, cmdline, 4095);
    cmdbuf[4095] = 0;
    BOOL ok = CreateProcessW(NULL, cmdbuf, NULL, NULL, TRUE, CREATE_NO_WINDOW, NULL, workdir, &si, &pi);
    CloseHandle(wr);
    if (nul != INVALID_HANDLE_VALUE) CloseHandle(nul);
    if (!ok) {
        CloseHandle(rd);
        return FALSE;
    }
    char buf[1024];
    size_t pos = 0;
    DWORD got = 0;
    while (pos < sizeof(buf) - 1 && ReadFile(rd, buf + pos, (DWORD)(sizeof(buf) - 1 - pos), &got, NULL) && got > 0) {
        pos += got;
    }
    buf[pos] = 0;
    WaitForSingleObject(pi.hProcess, 15000);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    CloseHandle(rd);
    wchar_t *w = wide_from_cp(buf, (int)pos, CP_UTF8);
    if (!w) w = wide_from_cp(buf, (int)pos, CP_ACP);
    if (w) {
        wcsncpy(out, w, out_n - 1);
        out[out_n - 1] = 0;
        free(w);
        trim_inplace(out);
    }
    return TRUE;
}

static BOOL is_module_name_char(wchar_t c) {
    return (c >= L'a' && c <= L'z') || (c >= L'A' && c <= L'Z') || (c >= L'0' && c <= L'9') || c == L'_' ||
           c == L'-' || c == L'.';
}

static BOOL get_missing_bot_libs(wchar_t *out, size_t out_n) {
    if (out_n == 0) return FALSE;
    out[0] = 0;
    wchar_t backend_dir[MAX_PATH], python_exe[MAX_PATH], cmd[2048], output[512] = L"";
    path_join(backend_dir, MAX_PATH, g_root, L"backend");
    path_join(python_exe, MAX_PATH, backend_dir, L".venv\\Scripts\\python.exe");
    if (!file_exists(python_exe)) return FALSE;
    _snwprintf(cmd, 2048,
               L"cmd.exe /d /s /c \"\"%ls\" -c \"import importlib.util; print('MISSING=' + ','.join(m for m in "
               L"['aiogram','openai'] if importlib.util.find_spec(m) is None))\"\"",
               python_exe);
    cmd[2047] = 0;
    if (!run_capture(cmd, backend_dir, output, 512)) return FALSE;
    trim_inplace(output);
    const wchar_t *marker = L"MISSING=";
    wchar_t *found = NULL;
    for (wchar_t *p = output; *p; p++) {
        if (wcsncmp(p, marker, wcslen(marker)) == 0) {
            found = p + wcslen(marker);
            break;
        }
    }
    if (!found) return FALSE;
    trim_inplace(found);

    wchar_t cleaned[256] = L"";
    wchar_t *cursor = found;
    while (cursor && *cursor) {
        wchar_t *comma = wcschr(cursor, L',');
        if (comma) *comma = 0;
        trim_inplace(cursor);
        BOOL valid = cursor[0] != 0;
        for (wchar_t *c = cursor; *c; c++) {
            if (!is_module_name_char(*c)) {
                valid = FALSE;
                break;
            }
        }
        if (valid) {
            if (cleaned[0]) wcscat(cleaned, L",");
            wcscat(cleaned, cursor);
        }
        cursor = comma ? comma + 1 : NULL;
    }
    wcsncpy(out, cleaned, out_n - 1);
    out[out_n - 1] = 0;
    return TRUE;
}

static void send_need_libraries(const wchar_t *missing) {
    StrBuf sb;
    sb_init(&sb, 512);
    sb_append(&sb, L"{");
    sb_append_kv_str(&sb, L"event", L"needLibraries", TRUE);
    sb_append(&sb, L",\"libs\":[");
    wchar_t tmp[256];
    wcsncpy(tmp, missing, 255);
    tmp[255] = 0;
    BOOL first = TRUE;
    wchar_t *cursor = tmp;
    wchar_t packages[256] = L"";
    while (cursor && *cursor) {
        wchar_t *comma = wcschr(cursor, L',');
        if (comma) *comma = 0;
        trim_inplace(cursor);
        if (cursor[0]) {
            if (!first) sb_append(&sb, L",");
            sb_append_json_str(&sb, cursor);
            first = FALSE;
            if (packages[0]) wcscat(packages, L" ");
            wcscat(packages, cursor);
        }
        cursor = comma ? comma + 1 : NULL;
    }
    sb_append(&sb, L"]");
    sb_append_kv_str(&sb, L"packages", packages, FALSE);
    sb_append(&sb, L"}");
    send_json(&sb);
    sb_free(&sb);
}

static void save_bot_config_to_ini(void) {
    wchar_t flat[2048];
    wcsncpy(flat, g_bot_system_prompt, 2047);
    flat[2047] = 0;
    for (wchar_t *q = flat; *q; q++) {
        if (*q == L'\r' || *q == L'\n') *q = L' ';
    }
    WritePrivateProfileStringW(L"telegram", L"token", g_bot_token, g_ini_path);
    WritePrivateProfileStringW(L"telegram", L"base_url", g_bot_base_url, g_ini_path);
    WritePrivateProfileStringW(L"telegram", L"api_key", g_bot_api_key, g_ini_path);
    WritePrivateProfileStringW(L"telegram", L"model", g_bot_model, g_ini_path);
    WritePrivateProfileStringW(L"telegram", L"system_prompt", flat, g_ini_path);
}

static void load_bot_config_from_ini(void) {
    GetPrivateProfileStringW(L"telegram", L"token", L"", g_bot_token, 512, g_ini_path);
    GetPrivateProfileStringW(L"telegram", L"base_url", L"http://127.0.0.1:8000/v1", g_bot_base_url, 512, g_ini_path);
    GetPrivateProfileStringW(L"telegram", L"api_key", L"", g_bot_api_key, 512, g_ini_path);
    GetPrivateProfileStringW(L"telegram", L"model", L"deepseek-chat", g_bot_model, 128, g_ini_path);
    GetPrivateProfileStringW(L"telegram", L"system_prompt", DEFAULT_BOT_PROMPT, g_bot_system_prompt, 2048, g_ini_path);
    if (g_bot_system_prompt[0] == 0) wcscpy(g_bot_system_prompt, DEFAULT_BOT_PROMPT);
    if (wcsncmp(g_bot_system_prompt, DEFAULT_BOT_PROMPT, wcslen(DEFAULT_BOT_PROMPT)) == 0) {
        // оставляем значение по умолчанию
    }
    trim_inplace(g_bot_system_prompt);
    if (!g_bot_system_prompt[0]) wcscpy(g_bot_system_prompt, DEFAULT_BOT_PROMPT);
}

static void bot_start_flow(void) {
    if (g_bot.running) {
        send_toast(L"info", tr(L"Telegram-бот уже запущен.", L"Telegram bot is already running."));
        return;
    }
    trim_inplace(g_bot_token);
    trim_inplace(g_bot_base_url);
    trim_inplace(g_bot_api_key);
    trim_inplace(g_bot_model);
    trim_inplace(g_bot_system_prompt);
    if (!wcschr(g_bot_token, L':')) {
        send_toast(L"error", tr(L"Укажите токен Telegram-бота от @BotFather (вида 123456789:ABC...).", L"Enter the Telegram bot token from @BotFather (like 123456789:ABC...)."));
        return;
    }
    if (!g_bot_api_key[0]) {
        send_toast(L"error", tr(L"Укажите API-ключ ds_live_..., созданный в веб-панели (раздел «API-токены»).", L"Enter the ds_live_... API key created in the web panel (API tokens section)."));
        return;
    }
    if (!g_bot_base_url[0]) wcscpy(g_bot_base_url, L"http://127.0.0.1:8000/v1");
    if (!g_bot_model[0]) wcscpy(g_bot_model, L"deepseek-chat");
    if (!g_bot_system_prompt[0]) {
        wcscpy(g_bot_system_prompt,
               L"Ты полезный ассистент в Telegram. Отвечай на языке пользователя, по делу и без лишней воды. "
               L"Если пользователь пишет на русском, отвечай на русском. Не используй сложную разметку.");
    }

    wchar_t backend_dir[MAX_PATH], python_exe[MAX_PATH], logs_dir[MAX_PATH], log_path[MAX_PATH];
    path_join(backend_dir, MAX_PATH, g_root, L"backend");
    path_join(python_exe, MAX_PATH, backend_dir, L".venv\\Scripts\\python.exe");
    path_join(logs_dir, MAX_PATH, g_root, L"logs");
    path_join(log_path, MAX_PATH, logs_dir, L"telegram_bot.log");
    if (!file_exists(python_exe)) {
        send_toast(L"error", tr(L"Не найден Python venv: backend\\.venv\\Scripts\\python.exe.", L"Python venv not found: backend\\.venv\\Scripts\\python.exe."));
        return;
    }
    if (!g_backend.running || !port_open(g_backend.port)) {
        send_toast(L"error", tr(L"Backend не запущен. Сначала нажмите «Запустить Backend» и запустите сессию ds-main в панели.", L"Backend is not running. Click “Start Backend” first and start the ds-main session in the panel."));
        return;
    }

    wchar_t missing[256] = L"";
    if (!get_missing_bot_libs(missing, 256)) {
        send_toast(L"error", tr(L"Не удалось проверить зависимости Telegram-бота (backend\\.venv).", L"Failed to check Telegram bot dependencies (backend\\.venv)."));
        return;
    }
    if (missing[0]) {
        send_need_libraries(missing);
        return;
    }

    save_bot_config_to_ini();
    ensure_logs_dir();
    log_reset_file(1);

    SetEnvironmentVariableW(L"DSB_BOT_TOKEN", g_bot_token);
    SetEnvironmentVariableW(L"DSB_BOT_BASE_URL", g_bot_base_url);
    SetEnvironmentVariableW(L"DSB_BOT_API_KEY", g_bot_api_key);
    SetEnvironmentVariableW(L"DSB_BOT_MODEL", g_bot_model);
    SetEnvironmentVariableW(L"DSB_BOT_SYSTEM_PROMPT", g_bot_system_prompt);
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");
    SetEnvironmentVariableW(L"PYTHONUNBUFFERED", L"1");

    wchar_t cmd[4096];
    _snwprintf(cmd, 4096, L"cmd.exe /d /s /c \"\"%ls\" -m app.telegram_bot.bot > \"%ls\" 2>&1\"", python_exe, log_path);
    cmd[4095] = 0;
    BOOL ok = spawn_hidden_job(cmd, backend_dir, &g_bot);
    SetEnvironmentVariableW(L"DSB_BOT_TOKEN", NULL);
    SetEnvironmentVariableW(L"DSB_BOT_API_KEY", NULL);
    SetEnvironmentVariableW(L"DSB_BOT_SYSTEM_PROMPT", NULL);
    if (!ok) {
        send_toast(L"error", tr(L"Не удалось запустить процесс Telegram-бота.", L"Failed to start the Telegram bot process."));
        return;
    }
    log_push(1, tr(L"Telegram-бот запускается...\r\n", L"Telegram bot starting...\n\n"));
    send_status();
}

static void stop_bot(void) {
    if (!g_bot.running) return;
    finish_child(&g_bot);
    log_push(1, tr(L"Telegram-бот остановлен.\r\n", L"Telegram bot stopped.\n\n"));
    send_status();
}

static BOOL install_bot_libs(const wchar_t *packages_raw) {
    wchar_t packages[256] = L"";
    for (const wchar_t *p = packages_raw; p && *p; p++) {
        if (is_module_name_char(*p) || *p == L' ') {
            size_t len = wcslen(packages);
            if (len + 2 < 256) {
                packages[len] = *p;
                packages[len + 1] = 0;
            }
        }
    }
    trim_inplace(packages);
    if (!packages[0]) {
        send_toast(L"error", tr(L"Список библиотек пуст.", L"The library list is empty."));
        return FALSE;
    }
    wchar_t backend_dir[MAX_PATH], python_exe[MAX_PATH], logs_dir[MAX_PATH], log_path[MAX_PATH], cmd[2048];
    path_join(backend_dir, MAX_PATH, g_root, L"backend");
    path_join(python_exe, MAX_PATH, backend_dir, L".venv\\Scripts\\python.exe");
    path_join(logs_dir, MAX_PATH, g_root, L"logs");
    path_join(log_path, MAX_PATH, logs_dir, L"bot_install.log");
    ensure_logs_dir();
    HANDLE h = CreateFileW(log_path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, CREATE_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    long long offset = 0;
    wchar_t header[512];
    _snwprintf(header, 512, tr(L"\r\nУстановка библиотек: pip install %ls\r\n", L"\n\nInstalling libraries: pip install %ls\n\n"), packages);
    log_push(1, header);

    _snwprintf(cmd, 2048, L"cmd.exe /d /s /c \"\"%ls\" -m pip install %ls > \"%ls\" 2>&1\"", python_exe, packages,
               log_path);
    cmd[2047] = 0;
    ChildProc tmp = {NULL, NULL, FALSE, 0};
    if (!spawn_hidden_job(cmd, backend_dir, &tmp)) {
        send_toast(L"error", tr(L"Не удалось запустить pip install.", L"Failed to run pip install."));
        return FALSE;
    }
    g_installing_libs = TRUE;
    char *buf = (char *)malloc(16385);
    while (WaitForSingleObject(tmp.hProcess, 120) == WAIT_TIMEOUT) {
        if (buf) {
            HANDLE f = CreateFileW(log_path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                                   OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
            if (f != INVALID_HANDLE_VALUE) {
                LARGE_INTEGER sz;
                if (GetFileSizeEx(f, &sz) && sz.QuadPart > offset) {
                    LARGE_INTEGER pos;
                    pos.QuadPart = offset;
                    SetFilePointerEx(f, pos, NULL, FILE_BEGIN);
                    long long remain = sz.QuadPart - offset;
                    DWORD to_read = (DWORD)(remain > 16384 ? 16384 : remain);
                    DWORD got = 0;
                    if (ReadFile(f, buf, to_read, &got, NULL) && got > 0) {
                        buf[got] = 0;
                        offset += got;
                        wchar_t *w = wide_from_cp(buf, (int)got, CP_UTF8);
                        if (!w) w = wide_from_cp(buf, (int)got, CP_ACP);
                        if (w) {
                            log_push(1, w);
                            free(w);
                        }
                    }
                }
                CloseHandle(f);
            }
        }
    }
    free(buf);
    DWORD code = 1;
    GetExitCodeProcess(tmp.hProcess, &code);
    if (tmp.hJob) CloseHandle(tmp.hJob);
    if (tmp.hProcess) CloseHandle(tmp.hProcess);
    tmp.hJob = NULL;
    tmp.hProcess = NULL;
    tmp.running = FALSE;
    g_installing_libs = FALSE;
    wchar_t tail[128];
    _snwprintf(tail, 128, tr(L"\r\nУстановка завершена (код %lu).\r\n", L"\n\nInstallation finished (exit code %lu).\n\n"), (unsigned long)code);
    log_push(1, tail);
    return code == 0;
}

static void run_diag_command(const wchar_t *module_args) {
    wchar_t backend_dir[MAX_PATH], python_exe[MAX_PATH], logs_dir[MAX_PATH], log_path[MAX_PATH];
    path_join(backend_dir, MAX_PATH, g_root, L"backend");
    path_join(python_exe, MAX_PATH, backend_dir, L".venv\\Scripts\\python.exe");
    path_join(logs_dir, MAX_PATH, g_root, L"logs");
    path_join(log_path, MAX_PATH, logs_dir, L"diagnostics.log");
    if (!file_exists(python_exe)) {
        send_toast(L"error", tr(L"Не найден Python venv: backend\\.venv\\Scripts\\python.exe.", L"Python venv not found: backend\\.venv\\Scripts\\python.exe."));
        return;
    }
    if (g_diag.running) {
        log_push(2, tr(L"\r\n[Предыдущая команда ещё выполняется...]\r\n", L"\n\n[The previous command is still running...]\n\n"));
        return;
    }
    ensure_logs_dir();
    log_reset_file(2);
    wchar_t header[512];
    _snwprintf(header, 512, L"$ python %ls\r\n", module_args);
    log_push(2, header);
    HANDLE h = CreateFileW(log_path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, CREATE_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    SetEnvironmentVariableW(L"PLAYWRIGHT_BROWSERS_PATH", g_browsers);
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");
    SetEnvironmentVariableW(L"PYTHONUNBUFFERED", L"1");
    wchar_t cmd[4096];
    _snwprintf(cmd, 4096, L"cmd.exe /d /s /c \"\"%ls\" %ls > \"%ls\" 2>&1\"", python_exe, module_args, log_path);
    cmd[4095] = 0;
    if (!spawn_hidden_job(cmd, backend_dir, &g_diag)) {
        log_push(2, tr(L"Не удалось запустить команду.\r\n", L"Failed to start the command.\n\n"));
        return;
    }
    send_status();
}

/* ------------------------------------------------------------------------- */
/* Обработка команд из веб-интерфейса                                        */
/* ------------------------------------------------------------------------- */
static void handle_settings_save(const wchar_t *json) {
    wchar_t env_text[32768] = L"";
    json_get_string(json, L"envText", env_text, 32768);
    BOOL headless = g_headless;
    json_get_bool(json, L"headless", &headless);
    g_headless = headless;
    wchar_t browsers[MAX_PATH] = L"";
    if (json_get_string(json, L"browsersPath", browsers, MAX_PATH)) {
        trim_inplace(browsers);
        if (browsers[0]) {
            wcscpy(g_browsers, browsers);
            WritePrivateProfileStringW(L"setup", L"browsers_path", g_browsers, g_ini_path);
        }
    }
    // Разбор envText: строки "KEY=value".
    wchar_t *p = env_text;
    while (*p) {
        wchar_t *line = p;
        while (*p && *p != L'\n' && *p != L'\r') p++;
        size_t len = (size_t)(p - line);
        while (*p == L'\r' || *p == L'\n') p++;
        if (len == 0) continue;
        wchar_t tmp[4096];
        if (len >= 4095) len = 4095;
        memcpy(tmp, line, len * sizeof(wchar_t));
        tmp[len] = 0;
        wchar_t *eq = wcschr(tmp, L'=');
        if (!eq) continue;
        *eq = 0;
        trim_inplace(tmp);
        wchar_t *val = eq + 1;
        trim_inplace(val);
        EnvField *f = find_field(tmp);
        if (f) {
            wcsncpy(f->value, val, MAX_PATH_LONG - 1);
            f->value[MAX_PATH_LONG - 1] = 0;
        }
    }
    wchar_t err[512];
    if (!validate_settings_values(err, 512)) {
        send_toast(L"error", err);
        return;
    }
    if (!save_env_to_disk()) {
        send_toast(L"error", tr(L"Не удалось записать backend\\.env. Проверьте права на папку проекта.", L"Failed to write backend\\.env. Check permissions for the project folder."));
        return;
    }
    ensure_logs_dir();
    send_toast(L"info", tr(L"Настройки сохранены в backend\\.env.", L"Settings saved to backend\\.env."));
    send_status();
}

static void handle_command(const wchar_t *json) {
    wchar_t cmd[64] = L"";
    if (!json_get_string(json, L"cmd", cmd, 64)) return;

    if (wcscmp(cmd, L"getState") == 0) {
        if (!g_logs_loaded) {
            log_load_initial();
            g_logs_loaded = TRUE;
        }
        send_state();
        send_status();
    } else if (wcscmp(cmd, L"startBackend") == 0) {
        start_backend();
    } else if (wcscmp(cmd, L"stopBackend") == 0) {
        stop_backend();
    } else if (wcscmp(cmd, L"openLoginHelper") == 0) {
        open_login_helper();
    } else if (wcscmp(cmd, L"openExternal") == 0) {
        wchar_t target[64] = L"";
        json_get_string(json, L"target", target, 64);
        wchar_t path[MAX_PATH], logs_dir[MAX_PATH];
        path_join(logs_dir, MAX_PATH, g_root, L"logs");
        if (wcscmp(target, L"panel") == 0) {
            wchar_t url[128];
            _snwprintf(url, 128, L"http://127.0.0.1:%d/", current_backend_port());
            open_url(url);
        } else if (wcscmp(target, L"swagger") == 0) {
            wchar_t url[128];
            _snwprintf(url, 128, L"http://127.0.0.1:%d/docs", current_backend_port());
            open_url(url);
        } else if (wcscmp(target, L"folder") == 0) {
            open_path(g_root);
        } else if (wcscmp(target, L"readme") == 0) {
            path_join(path, MAX_PATH, g_root, L"README.md");
            if (file_exists(path)) open_path(path);
            else send_toast(L"error", tr(L"README.md не найден в корне проекта.", L"README.md was not found in the project root."));
        } else if (wcscmp(target, L"backendLog") == 0) {
            path_join(path, MAX_PATH, logs_dir, L"backend.log");
            if (file_exists(path)) open_path(path);
            else send_toast(L"info", tr(L"Файл logs\\backend.log ещё не создан.", L"The file logs\\backend.log has not been created yet."));
        } else if (wcscmp(target, L"botLog") == 0) {
            path_join(path, MAX_PATH, logs_dir, L"telegram_bot.log");
            if (file_exists(path)) open_path(path);
            else send_toast(L"info", tr(L"Файл logs\\telegram_bot.log ещё не создан.", L"The file logs\\telegram_bot.log has not been created yet."));
        } else if (wcscmp(target, L"logsDir") == 0) {
            ensure_logs_dir();
            open_path(logs_dir);
        }
    } else if (wcscmp(cmd, L"saveSettings") == 0) {
        handle_settings_save(json);
    } else if (wcscmp(cmd, L"reloadEnv") == 0) {
        load_env_file();
        GetPrivateProfileStringW(L"setup", L"browsers_path", L"D:\\playwright-browsers", g_browsers, MAX_PATH, g_ini_path);
        send_state();
        send_toast(L"info", tr(L"Значения перечитаны из backend\\.env.", L"Values reloaded from backend\\.env."));
    } else if (wcscmp(cmd, L"genSecret") == 0) {
        wchar_t kind[32] = L"";
        json_get_string(json, L"kind", kind, 32);
        wchar_t sec[160];
        if (wcscmp(kind, L"fernet") == 0 && make_secret(32, sec)) {
            EnvField *f = find_field(L"ENCRYPTION_KEY");
            if (f) {
                wcscpy(f->value, sec);
                StrBuf sb;
                sb_init(&sb, 512);
                sb_append(&sb, L"{");
                sb_append_kv_str(&sb, L"event", L"secret", TRUE);
                sb_append_kv_str(&sb, L"field", L"ENCRYPTION_KEY", FALSE);
                sb_append_kv_str(&sb, L"value", sec, FALSE);
                sb_append(&sb, L"}");
                send_json(&sb);
                sb_free(&sb);
            }
        } else if (wcscmp(kind, L"jwt") == 0 && make_secret(48, sec)) {
            EnvField *f = find_field(L"JWT_SECRET");
            if (f) {
                wcscpy(f->value, sec);
                StrBuf sb;
                sb_init(&sb, 512);
                sb_append(&sb, L"{");
                sb_append_kv_str(&sb, L"event", L"secret", TRUE);
                sb_append_kv_str(&sb, L"field", L"JWT_SECRET", FALSE);
                sb_append_kv_str(&sb, L"value", sec, FALSE);
                sb_append(&sb, L"}");
                send_json(&sb);
                sb_free(&sb);
            }
        }
        send_toast(L"info", tr(L"Ключ сгенерирован. Нажмите «Сохранить .env».", L"Key generated. Click “Save .env”."));
    } else if (wcscmp(cmd, L"setTheme") == 0) {
        wchar_t theme[32] = L"";
        json_get_string(json, L"theme", theme, 32);
        if (wcscmp(theme, L"teal") == 0 || wcscmp(theme, L"indigo") == 0 || wcscmp(theme, L"amber") == 0 ||
            wcscmp(theme, L"rose") == 0 || wcscmp(theme, L"graphite") == 0) {
            wcscpy(g_theme_id, theme);
            WritePrivateProfileStringW(L"ui", L"theme", g_theme_id, g_ini_path);
            apply_window_theme();
        }
    } else if (wcscmp(cmd, L"setLanguage") == 0) {
        wchar_t lang[8] = L"";
        json_get_string(json, L"language", lang, 8);
        if (wcscmp(lang, L"ru") == 0 || wcscmp(lang, L"en") == 0) {
            wcscpy(g_lang, lang);
            WritePrivateProfileStringW(L"ui", L"language", g_lang, g_ini_path);
        }
    } else if (wcscmp(cmd, L"startBot") == 0) {
        json_get_string(json, L"token", g_bot_token, 512);
        json_get_string(json, L"baseUrl", g_bot_base_url, 512);
        json_get_string(json, L"apiKey", g_bot_api_key, 512);
        json_get_string(json, L"model", g_bot_model, 128);
        json_get_string(json, L"systemPrompt", g_bot_system_prompt, 2048);
        bot_start_flow();
    } else if (wcscmp(cmd, L"stopBot") == 0) {
        stop_bot();
    } else if (wcscmp(cmd, L"installBotLibs") == 0) {
        if (g_installing_libs) {
            send_toast(L"info", tr(L"Установка библиотек уже выполняется...", L"Libraries are already being installed..."));
            return;
        }
        wchar_t packages[256] = L"";
        json_get_string(json, L"packages", packages, 256);
        send_toast(L"info", tr(L"Устанавливаю библиотеки...", L"Installing libraries..."));
        BOOL ok = install_bot_libs(packages);
        if (ok) {
            send_toast(L"info", tr(L"Библиотеки установлены. Запускаю бота...", L"Libraries installed. Starting the bot..."));
            bot_start_flow();
        } else {
            send_toast(L"error", tr(L"Не удалось установить библиотеки. Подробности в логе бота.", L"Failed to install libraries. See the bot log for details."));
        }
    } else if (wcscmp(cmd, L"clearLog") == 0) {
        wchar_t which[32] = L"";
        json_get_string(json, L"which", which, 32);
        if (wcscmp(which, L"backend") == 0) log_clear(0);
        else if (wcscmp(which, L"bot") == 0) log_clear(1);
        else if (wcscmp(which, L"diag") == 0) log_clear(2);
    } else if (wcscmp(cmd, L"checkEnv") == 0) {
        CheckItem items[8];
        int n = build_checks(items, 8);
        wchar_t text[4096] = L"";
        for (int i = 0; i < n; i++) {
            wcscat(text, items[i].ok ? L"[OK] " : L"[!!] ");
            wcscat(text, items[i].text);
            wcscat(text, L"\r\n");
        }
        log_push(2, text);
    } else if (wcscmp(cmd, L"runDiag") == 0) {
        wchar_t tool[32] = L"";
        json_get_string(json, L"tool", tool, 32);
        if (wcscmp(tool, L"pytest") == 0) {
            run_diag_command(L"-m pytest -q");
        } else if (wcscmp(tool, L"ruff") == 0) {
            run_diag_command(L"-m ruff check app tests");
        }
    } else if (wcscmp(cmd, L"refreshChecks") == 0) {
        send_status();
    } else if (wcscmp(cmd, L"closeApp") == 0) {
        g_force_close = TRUE;
        if (g_backend.running) finish_child(&g_backend);
        if (g_bot.running) finish_child(&g_bot);
        if (g_diag.running) finish_child(&g_diag);
        DestroyWindow(g_main);
    }
}

/* ------------------------------------------------------------------------- */
/* WebView2                                                                  */
/* ------------------------------------------------------------------------- */
static BOOL guid_eq(REFIID a, REFIID b) {
    return memcmp(a, b, sizeof(GUID)) == 0;
}

static HRESULT STDMETHODCALLTYPE env_qi(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *This, REFIID riid,
                                        void **ppv);
static ULONG STDMETHODCALLTYPE env_addref(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *This);
static ULONG STDMETHODCALLTYPE env_release(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *This);
static HRESULT STDMETHODCALLTYPE env_invoke(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *This, HRESULT hr,
                                            ICoreWebView2Environment *env);
static HRESULT STDMETHODCALLTYPE ctrl_qi(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *This, REFIID riid,
                                         void **ppv);
static ULONG STDMETHODCALLTYPE ctrl_addref(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *This);
static ULONG STDMETHODCALLTYPE ctrl_release(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *This);
static HRESULT STDMETHODCALLTYPE ctrl_invoke(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *This, HRESULT hr,
                                             ICoreWebView2Controller *controller);
static HRESULT STDMETHODCALLTYPE msg_qi(ICoreWebView2WebMessageReceivedEventHandler *This, REFIID riid, void **ppv);
static ULONG STDMETHODCALLTYPE msg_addref(ICoreWebView2WebMessageReceivedEventHandler *This);
static ULONG STDMETHODCALLTYPE msg_release(ICoreWebView2WebMessageReceivedEventHandler *This);
static HRESULT STDMETHODCALLTYPE msg_invoke(ICoreWebView2WebMessageReceivedEventHandler *This,
                                            ICoreWebView2 *sender, ICoreWebView2WebMessageReceivedEventArgs *args);

static const ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandlerVtbl g_env_vtbl = {
    env_qi, env_addref, env_release, env_invoke};
static const ICoreWebView2CreateCoreWebView2ControllerCompletedHandlerVtbl g_ctrl_vtbl = {
    ctrl_qi, ctrl_addref, ctrl_release, ctrl_invoke};
static const ICoreWebView2WebMessageReceivedEventHandlerVtbl g_msg_vtbl = {
    msg_qi, msg_addref, msg_release, msg_invoke};

typedef struct {
    const ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandlerVtbl *lpVtbl;
    LONG ref;
} EnvHandlerImpl;
typedef struct {
    const ICoreWebView2CreateCoreWebView2ControllerCompletedHandlerVtbl *lpVtbl;
    LONG ref;
} CtrlHandlerImpl;
typedef struct {
    const ICoreWebView2WebMessageReceivedEventHandlerVtbl *lpVtbl;
    LONG ref;
} MsgHandlerImpl;

static EnvHandlerImpl g_env_handler;
static CtrlHandlerImpl g_ctrl_handler;
static MsgHandlerImpl g_msg_handler;

static HRESULT STDMETHODCALLTYPE env_qi(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *This, REFIID riid, void **ppv) {
    if (!ppv) return E_POINTER;
    if (guid_eq(riid, &IID_IUnknown) || guid_eq(riid, &IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler)) {
        *ppv = This;
        env_addref(This);
        return S_OK;
    }
    *ppv = NULL;
    return E_NOINTERFACE;
}
static ULONG STDMETHODCALLTYPE env_addref(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *This) {
    (void)This;
    return (ULONG)InterlockedIncrement(&g_env_handler.ref);
}
static ULONG STDMETHODCALLTYPE env_release(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *This) {
    (void)This;
    return (ULONG)InterlockedDecrement(&g_env_handler.ref);
}

static HRESULT STDMETHODCALLTYPE ctrl_qi(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *This, REFIID riid, void **ppv) {
    if (!ppv) return E_POINTER;
    if (guid_eq(riid, &IID_IUnknown) || guid_eq(riid, &IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler)) {
        *ppv = This;
        ctrl_addref(This);
        return S_OK;
    }
    *ppv = NULL;
    return E_NOINTERFACE;
}
static ULONG STDMETHODCALLTYPE ctrl_addref(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *This) {
    (void)This;
    return (ULONG)InterlockedIncrement(&g_ctrl_handler.ref);
}
static ULONG STDMETHODCALLTYPE ctrl_release(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *This) {
    (void)This;
    return (ULONG)InterlockedDecrement(&g_ctrl_handler.ref);
}

static HRESULT STDMETHODCALLTYPE msg_qi(ICoreWebView2WebMessageReceivedEventHandler *This, REFIID riid, void **ppv) {
    if (!ppv) return E_POINTER;
    if (guid_eq(riid, &IID_IUnknown) || guid_eq(riid, &IID_ICoreWebView2WebMessageReceivedEventHandler)) {
        *ppv = This;
        msg_addref(This);
        return S_OK;
    }
    *ppv = NULL;
    return E_NOINTERFACE;
}
static ULONG STDMETHODCALLTYPE msg_addref(ICoreWebView2WebMessageReceivedEventHandler *This) {
    (void)This;
    return (ULONG)InterlockedIncrement(&g_msg_handler.ref);
}
static ULONG STDMETHODCALLTYPE msg_release(ICoreWebView2WebMessageReceivedEventHandler *This) {
    (void)This;
    return (ULONG)InterlockedDecrement(&g_msg_handler.ref);
}
static HRESULT STDMETHODCALLTYPE msg_invoke(ICoreWebView2WebMessageReceivedEventHandler *This,
                                            ICoreWebView2 *sender, ICoreWebView2WebMessageReceivedEventArgs *args) {
    (void)This;
    (void)sender;
    LPWSTR json = NULL;
    if (args && SUCCEEDED(args->lpVtbl->get_WebMessageAsJson(args, &json)) && json) {
        handle_command(json);
        CoTaskMemFree(json);
    }
    return S_OK;
}

static void resize_webview(void) {
    if (!g_wv_controller || !g_main) return;
    RECT rc;
    GetClientRect(g_main, &rc);
    g_wv_controller->lpVtbl->put_Bounds(g_wv_controller, rc);
}

static HRESULT STDMETHODCALLTYPE env_invoke(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *This, HRESULT hr,
                                            ICoreWebView2Environment *env) {
    (void)This;
    if (FAILED(hr) || !env) {
        MessageBoxW(g_main, tr(L"Не удалось запустить Microsoft Edge WebView2 Runtime.\nУстановите WebView2 Runtime и повторите попытку.", L"Failed to start Microsoft Edge WebView2 Runtime.\nInstall WebView2 Runtime and try again."),
                    L"DS Bridge Setup", MB_OK | MB_ICONERROR);
        return S_OK;
    }
    g_wv_env = env;
    env->lpVtbl->AddRef(env);
    if (g_main) {
        env->lpVtbl->CreateCoreWebView2Controller(
            env, g_main, (ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *)&g_ctrl_handler);
    }
    return S_OK;
}

static HRESULT STDMETHODCALLTYPE ctrl_invoke(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler *This, HRESULT hr,
                                             ICoreWebView2Controller *controller) {
    (void)This;
    if (FAILED(hr) || !controller) {
        MessageBoxW(g_main, tr(L"Не удалось создать компонент WebView2 для интерфейса.", L"Failed to create the WebView2 component for the interface."), L"DS Bridge Setup", MB_OK | MB_ICONERROR);
        return S_OK;
    }
    g_wv_controller = controller;
    controller->lpVtbl->AddRef(controller);
    ICoreWebView2 *webview = NULL;
    if (SUCCEEDED(controller->lpVtbl->get_CoreWebView2(controller, &webview)) && webview) {
        g_wv_webview = webview;
        ICoreWebView2Settings *settings = NULL;
        if (SUCCEEDED(webview->lpVtbl->get_Settings(webview, &settings)) && settings) {
            settings->lpVtbl->put_IsStatusBarEnabled(settings, FALSE);
            settings->lpVtbl->put_IsZoomControlEnabled(settings, TRUE);
            settings->lpVtbl->put_AreDevToolsEnabled(settings, TRUE);
            settings->lpVtbl->put_AreDefaultContextMenusEnabled(settings, TRUE);
            settings->lpVtbl->Release(settings);
        }
        g_msg_handler.lpVtbl = &g_msg_vtbl;
        g_msg_handler.ref = 1;
        EventRegistrationToken token;
        webview->lpVtbl->add_WebMessageReceived(
            webview, (ICoreWebView2WebMessageReceivedEventHandler *)&g_msg_handler, &token);
        controller->lpVtbl->put_IsVisible(controller, TRUE);
        resize_webview();
        g_wv_ready = TRUE;
        apply_window_theme();
        if (g_setup_url[0]) {
            webview->lpVtbl->Navigate(webview, g_setup_url);
        }
    }
    return S_OK;
}

static void init_webview(void) {
    wchar_t loader[MAX_PATH];
    GetModuleFileNameW(NULL, loader, MAX_PATH);
    strip_filename(loader);
    path_join(loader, MAX_PATH, loader, L"WebView2Loader.dll");
    g_wv_loader = LoadLibraryW(loader);
    if (!g_wv_loader) g_wv_loader = LoadLibraryW(L"WebView2Loader.dll");
    if (!g_wv_loader) {
        MessageBoxW(NULL, tr(L"Не найден WebView2Loader.dll рядом с программой (setup_tool\\bin).", L"WebView2Loader.dll was not found next to the application (setup_tool\\bin)."), L"DS Bridge Setup",
                    MB_OK | MB_ICONERROR);
        return;
    }
    g_create_env_fn = (CreateEnvWithOptionsFn)(void *)GetProcAddress(g_wv_loader, "CreateCoreWebView2EnvironmentWithOptions");
    if (!g_create_env_fn) return;
    wchar_t data_dir[MAX_PATH];
    path_join(data_dir, MAX_PATH, g_root, L"setup_tool\\webview_data");
    ensure_dir(data_dir);
    g_env_handler.lpVtbl = &g_env_vtbl;
    g_env_handler.ref = 1;
    g_ctrl_handler.lpVtbl = &g_ctrl_vtbl;
    g_ctrl_handler.ref = 0;
    g_create_env_fn(NULL, data_dir, NULL, (ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler *)&g_env_handler);
}

/* ------------------------------------------------------------------------- */
/* Оконная процедура                                                         */
/* ------------------------------------------------------------------------- */
static void refresh_process_state(void) {
    BOOL changed = FALSE;
    if (g_backend.running && g_backend.hProcess) {
        if (WaitForSingleObject(g_backend.hProcess, 0) == WAIT_OBJECT_0) {
            g_backend.running = FALSE;
            if (g_backend.hJob) {
                CloseHandle(g_backend.hJob);
                g_backend.hJob = NULL;
            }
            CloseHandle(g_backend.hProcess);
            g_backend.hProcess = NULL;
            log_push(0, tr(L"Backend завершился. Смотрите журнал или logs\\backend.log.\r\n", L"Backend exited. See the log or logs\\backend.log.\n\n"));
            changed = TRUE;
        }
    }
    if (g_bot.running && g_bot.hProcess) {
        if (WaitForSingleObject(g_bot.hProcess, 0) == WAIT_OBJECT_0) {
            g_bot.running = FALSE;
            if (g_bot.hJob) {
                CloseHandle(g_bot.hJob);
                g_bot.hJob = NULL;
            }
            CloseHandle(g_bot.hProcess);
            g_bot.hProcess = NULL;
            log_push(1, tr(L"Telegram-бот завершился. Смотрите лог бота.\r\n", L"Telegram bot exited. See the bot log.\n\n"));
            changed = TRUE;
        }
    }
    if (g_diag.running && g_diag.hProcess) {
        if (WaitForSingleObject(g_diag.hProcess, 0) == WAIT_OBJECT_0) {
            DWORD code = 0;
            GetExitCodeProcess(g_diag.hProcess, &code);
            logbuf_poll(2, TRUE);
            g_diag.running = FALSE;
            if (g_diag.hJob) {
                CloseHandle(g_diag.hJob);
                g_diag.hJob = NULL;
            }
            CloseHandle(g_diag.hProcess);
            g_diag.hProcess = NULL;
            wchar_t tail[128];
            _snwprintf(tail, 128, tr(L"\r\n— Команда завершена (код %lu) —\r\n", L"\n\n— Command finished (exit code %lu) —\n\n"), (unsigned long)code);
            log_push(2, tail);
            changed = TRUE;
        }
    }
    if (changed) send_status();
}

static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_SIZE:
        resize_webview();
        return 0;
    case WM_ERASEBKGND: {
        RECT rc;
        GetClientRect(hwnd, &rc);
        FillRect((HDC)wp, &rc, g_bg_brush ? g_bg_brush : (HBRUSH)GetStockObject(WHITE_BRUSH));
        return 1;
    }
    case WM_TIMER:
        if (wp == 1) {
            static int tick = 0;
            refresh_process_state();
            logbuf_poll(0, TRUE);
            logbuf_poll(1, TRUE);
            if (g_diag.running) logbuf_poll(2, TRUE);
            if (++tick % 4 == 0) send_status();
        }
        return 0;
    case WM_CLOSE:
        if (!g_force_close && (g_backend.running || g_bot.running || g_diag.running)) {
            StrBuf sb;
            sb_init(&sb, 256);
            sb_append(&sb, L"{");
            sb_append_kv_str(&sb, L"event", L"confirmClose", TRUE);
            sb_append_kv_bool(&sb, L"backend", g_backend.running, FALSE);
            sb_append_kv_bool(&sb, L"bot", g_bot.running, FALSE);
            sb_append_kv_bool(&sb, L"diag", g_diag.running, FALSE);
            sb_append(&sb, L"}");
            send_json(&sb);
            sb_free(&sb);
            return 0;
        }
        DestroyWindow(hwnd);
        return 0;
    case WM_DESTROY:
        KillTimer(hwnd, 1);
        if (g_backend.running) finish_child(&g_backend);
        if (g_bot.running) finish_child(&g_bot);
        if (g_diag.running) finish_child(&g_diag);
        PostQuitMessage(0);
        return 0;
    default:
        return DefWindowProcW(hwnd, msg, wp, lp);
    }
}

/* ------------------------------------------------------------------------- */
/* Инициализация                                                             */
/* ------------------------------------------------------------------------- */
static void resolve_root(void) {
    wchar_t exe[MAX_PATH] = L"";
    GetModuleFileNameW(NULL, exe, MAX_PATH);
    strip_filename(exe);
    wchar_t cand[MAX_PATH];
    wcscpy(cand, exe);
    for (int i = 0; i < 5; i++) {
        wchar_t probe[MAX_PATH], probe2[MAX_PATH];
        path_join(probe, MAX_PATH, cand, L"backend\\pyproject.toml");
        path_join(probe2, MAX_PATH, cand, L"frontend\\package.json");
        if (file_exists(probe) || file_exists(probe2)) {
            wcscpy(g_root, cand);
            return;
        }
        if (wcslen(cand) < 4) break;
        parent_dir(cand);
    }
    if (file_exists(L"D:\\deepseek-web-bridge\\backend\\pyproject.toml")) wcscpy(g_root, L"D:\\deepseek-web-bridge");
    else wcscpy(g_root, exe);
}

static void init_paths(void) {
    wchar_t setup_dir[MAX_PATH], ui_path[MAX_PATH];
    path_join(setup_dir, MAX_PATH, g_root, L"setup_tool");
    ensure_dir(setup_dir);
    path_join(g_ini_path, MAX_PATH, setup_dir, L"bridge_setup.ini");
    GetPrivateProfileStringW(L"setup", L"browsers_path", L"D:\\playwright-browsers", g_browsers, MAX_PATH, g_ini_path);
    if (!g_browsers[0]) wcscpy(g_browsers, L"D:\\playwright-browsers");
    GetPrivateProfileStringW(L"ui", L"theme", L"teal", g_theme_id, 32, g_ini_path);
    const wchar_t *default_lang = (PRIMARYLANGID(GetUserDefaultUILanguage()) == LANG_RUSSIAN) ? L"ru" : L"en";
    GetPrivateProfileStringW(L"ui", L"language", default_lang, g_lang, 8, g_ini_path);
    if (wcscmp(g_lang, L"ru") != 0 && wcscmp(g_lang, L"en") != 0) {
        wcsncpy(g_lang, default_lang, 7);
        g_lang[7] = 0;
    }

    path_join(ui_path, MAX_PATH, g_root, L"setup_tool\\ui\\index.html");
    DWORD url_len = 2048;
    if (UrlCreateFromPathW(ui_path, g_setup_url, &url_len, 0) != S_OK) {
        _snwprintf(g_setup_url, 2048, L"file:///%ls", ui_path);
        for (wchar_t *p = g_setup_url; *p; p++) {
            if (*p == L'\\') *p = L'/';
        }
    }
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, PWSTR cmdline, int nShow) {
    (void)hPrev;
    (void)cmdline;
    (void)nShow;
    g_inst = hInst;

    SetProcessDPIAware();
    CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    WSADATA wsa;
    WSAStartup(MAKEWORD(2, 2), &wsa);

    logbuf_init(&g_logs[0], L"backend.log");
    logbuf_init(&g_logs[1], L"telegram_bot.log");
    logbuf_init(&g_logs[2], L"diagnostics.log");
    init_fields();
    resolve_root();
    init_paths();
    load_env_file();
    load_bot_config_from_ini();

    g_icon_big = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(1), IMAGE_ICON, 40, 40, LR_DEFAULTCOLOR);
    g_icon_small = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(1), IMAGE_ICON, GetSystemMetrics(SM_CXSMICON),
                                     GetSystemMetrics(SM_CYSMICON), LR_DEFAULTCOLOR);

    WNDCLASSW wc;
    ZeroMemory(&wc, sizeof(wc));
    wc.lpfnWndProc = WndProc;
    wc.hInstance = g_inst;
    wc.hCursor = LoadCursorW(NULL, IDC_ARROW);
    wc.hIcon = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(1), IMAGE_ICON, GetSystemMetrics(SM_CXICON),
                                 GetSystemMetrics(SM_CYICON), LR_DEFAULTCOLOR);
    const ThemeColors *initial_theme = find_theme_colors(g_theme_id);
    g_theme_surface = initial_theme->surface;
    if (g_bg_brush) DeleteObject(g_bg_brush);
    g_bg_brush = CreateSolidBrush(g_theme_surface);
    wc.hbrBackground = g_bg_brush;
    wc.lpszClassName = L"DSBridgeSetupWnd";
    if (!RegisterClassW(&wc)) {
        MessageBoxW(NULL, tr(L"Не удалось зарегистрировать окно приложения.", L"Failed to register the application window."), L"DS Bridge Setup", MB_OK | MB_ICONERROR);
        return 1;
    }

    int scr_w = GetSystemMetrics(SM_CXSCREEN);
    int scr_h = GetSystemMetrics(SM_CYSCREEN);
    int win_w = 1200;
    int win_h = 820;
    if (win_w > scr_w - 40) win_w = scr_w - 40;
    if (win_h > scr_h - 80) win_h = scr_h - 80;
    g_main = CreateWindowExW(0, L"DSBridgeSetupWnd", L"DS Bridge Setup — DeepSeek Web-to-API Bridge",
                             WS_OVERLAPPEDWINDOW, (scr_w - win_w) / 2, (scr_h - win_h) / 2, win_w, win_h, NULL, NULL,
                             g_inst, NULL);
    if (!g_main) return 1;
    SendMessageW(g_main, WM_SETICON, ICON_BIG, (LPARAM)wc.hIcon);
    SendMessageW(g_main, WM_SETICON, ICON_SMALL, (LPARAM)g_icon_small);
    apply_window_theme();

    init_webview();
    ShowWindow(g_main, SW_SHOW);
    UpdateWindow(g_main);
    SetTimer(g_main, 1, 600, NULL);

    MSG m;
    while (GetMessageW(&m, NULL, 0, 0) > 0) {
        TranslateMessage(&m);
        DispatchMessageW(&m);
    }

    if (g_wv_controller) g_wv_controller->lpVtbl->Release(g_wv_controller);
    if (g_wv_webview) g_wv_webview->lpVtbl->Release(g_wv_webview);
    if (g_wv_env) g_wv_env->lpVtbl->Release(g_wv_env);
    if (g_wv_loader) FreeLibrary(g_wv_loader);
    if (g_icon_big) DestroyIcon(g_icon_big);
    if (g_icon_small) DestroyIcon(g_icon_small);
    if (g_bg_brush) DeleteObject(g_bg_brush);
    for (int i = 0; i < 3; i++) free(g_logs[i].text);
    CoUninitialize();
    WSACleanup();
    return (int)m.wParam;
}
