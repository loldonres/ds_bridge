from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from app.bridge.attachments import Attachment, is_text_attachment, sanitize_filename
from app.bridge.health_detector import HealthResult, detect_health
from app.bridge.selector_loader import SelectorLoader
from app.bridge.stream_parser import DeepSeekStreamParser, DomDiffTracker, StreamDelta

logger = logging.getLogger("bridge.worker")


class BridgeWorkerError(Exception):
    """Raised by a worker when a request cannot be completed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class WorkerDelta:
    kind: str  # "content" | "reasoning"
    text: str


HEALTH_MESSAGES = {
    "login_required": "DeepSeek session requires manual login or verification.",
    "challenge_detected": "DeepSeek session requires manual verification (security challenge detected).",
    "rate_limited": "DeepSeek reports a temporary rate limit for this session.",
    "unavailable": "DeepSeek session page is not available.",
}

# Injected into every page: wraps window.fetch so streamed response chunks are
# forwarded to Python in real time through the exposed binding.
FETCH_HOOK_SCRIPT = r"""
(() => {
  if (window.__dsBridgeHookInstalled) return;
  window.__dsBridgeHookInstalled = true;
  const origFetch = window.fetch;
  window.fetch = function(input, init) {
    const url = (typeof input === 'string') ? input : ((input && input.url) || '');
    return origFetch.apply(this, arguments).then(function(response) {
      try {
        if (response && response.body && typeof response.body.getReader === 'function' && typeof response.body.tee === 'function') {
          const branches = response.body.tee();
          const streamForBridge = branches[0];
          const streamForPage = branches[1];
          const reader = streamForBridge.getReader();
          const decoder = new TextDecoder();
          const pump = async function() {
            try {
              while (true) {
                const chunk = await reader.read();
                if (chunk.done) break;
                const text = decoder.decode(chunk.value, { stream: true });
                if (text) {
                  try { window.__dsBridgeOnChunk(url, text); } catch (e) {}
                }
              }
            } catch (e) {}
            try { window.__dsBridgeOnStreamEnd(url); } catch (e) {}
          };
          pump();
          return new Response(streamForPage, {
            status: response.status,
            statusText: response.statusText,
            headers: response.headers
          });
        }
      } catch (e) {}
      try { window.__dsBridgeOnStreamEnd(url); } catch (e) {}
      return response;
    });
  };
})();
"""


# Extracts clean visible text (with markdown code fences) from an assistant
# message or reasoning block, stripping interface chrome: buttons, copy-code
# banners, toolbars, citations, tooltips, hidden nodes.
EXTRACT_TEXT_JS = r"""
(root) => {
  if (!root) return '';
  const JUNK_CLASS = /(^|[\s_-])(copy|md-code-block-banner|md-code-block-banner-wrap|code-block-header|ds-code-block-header|code-banner|toolbar|action|actions|feedback|regenerate|avatar|spinner|loading|cite|citation|citations|tooltip|popover|ds-markdown-cite|md-code-block-info)([\s_-]|$)/i;
  const BLOCK_TAGS = new Set([
    'P', 'DIV', 'SECTION', 'ARTICLE', 'MAIN', 'HEADER', 'FOOTER', 'UL', 'OL', 'TABLE',
    'THEAD', 'TBODY', 'TFOOT', 'BLOCKQUOTE', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6',
    'FIGURE', 'FIGCAPTION', 'DL', 'DT', 'DD', 'DETAILS', 'SUMMARY'
  ]);

  function isJunk(el) {
    const tag = el.tagName;
    if (tag === 'BUTTON' || tag === 'SVG' || tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT' || tag === 'TEMPLATE') return true;
    const role = el.getAttribute('role');
    if (role === 'button' || role === 'toolbar' || role === 'tooltip') return true;
    if (el.getAttribute('aria-hidden') === 'true' || el.hidden) return true;
    const cls = el.getAttribute('class') || '';
    if (cls) {
      if (JUNK_CLASS.test(cls)) return true;
      const low = cls.toLowerCase();
      if (low.indexOf('think') !== -1 && (low.indexOf('header') !== -1 || low.indexOf('title') !== -1 || low.indexOf('duration') !== -1 || low.indexOf('status') !== -1)) return true;
      if (low.indexOf('code') !== -1 && (low.indexOf('header') !== -1 || low.indexOf('banner') !== -1 || low.indexOf('toolbar') !== -1)) return true;
    }
    let style;
    try { style = window.getComputedStyle(el); } catch (e) { style = null; }
    if (style) {
      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return true;
      if (style.position === 'absolute' && (style.clip === 'rect(0px, 0px, 0px, 0px)' || style.clipPath === 'inset(50%)')) return true;
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0 && style.overflow === 'hidden') return true;
    }
    return false;
  }

  function codeTextClean(node) {
    if (!node) return '';
    if (node.nodeType === 3) return node.nodeValue || '';
    if (node.nodeType !== 1) return '';
    const el = node;
    const tag = el.tagName;
    if (tag === 'BUTTON' || tag === 'SVG' || tag === 'SCRIPT' || tag === 'STYLE' || tag === 'NOSCRIPT') return '';
    if (isJunk(el)) return '';
    const role = el.getAttribute('role');
    if (role === 'button' || role === 'toolbar') return '';
    let out = '';
    for (const child of el.childNodes) out += codeTextClean(child);
    return out;
  }

  function codeBlock(pre) {
    let code = pre.querySelector('code');
    const languageSource = code || pre;
    let lang = '';
    const cls = (languageSource.getAttribute && languageSource.getAttribute('class')) || '';
    const m = /(?:^|\s)language-([\w+#.-]+)/.exec(cls);
    if (m) lang = m[1];
    if (!lang) {
      const preCls = pre.getAttribute('class') || '';
      const m2 = /(?:^|\s)language-([\w+#.-]+)/.exec(preCls);
      if (m2) lang = m2[1];
    }
    // Take only real code text: UI elements (copy buttons, banners, labels)
    // that DeepSeek may nest inside <pre>/<code> are excluded.
    let codeText = codeTextClean(code || pre);
    codeText = codeText.replace(/\r\n/g, '\n').replace(/\n$/, '');
    return '```' + lang + '\n' + codeText + '\n```';
  }

  const out = [];
  function walk(node) {
    if (!node) return;
    if (node.nodeType === 3) { out.push(node.nodeValue || ''); return; }
    if (node.nodeType !== 1) return;
    const el = node;
    const tag = el.tagName;
    if (tag === 'BR') { out.push('\n'); return; }
    if (tag === 'HR') { out.push('\n\n---\n\n'); return; }
    if (isJunk(el)) return;
    if (tag === 'PRE') { out.push('\n\n' + codeBlock(el) + '\n\n'); return; }
    if (tag === 'CODE') {
      let t = el.textContent || '';
      if (t.indexOf('\n') === -1) { out.push('`' + t + '`'); return; }
      out.push('\n\n```\n' + t.replace(/\n$/, '') + '\n```\n\n');
      return;
    }
    if (tag === 'IMG') {
      const alt = el.getAttribute('alt');
      if (alt) out.push(alt);
      return;
    }
    if (tag === 'TR') {
      out.push('\n');
      const cells = Array.from(el.children).filter(function (c) { return c.tagName === 'TH' || c.tagName === 'TD'; });
      cells.forEach(function (cell, i) {
        if (i > 0) out.push(' | ');
        for (const ch of cell.childNodes) walk(ch);
      });
      return;
    }
    if (tag === 'LI') {
      let depth = 0, p = el.parentElement;
      while (p) { if (p.tagName === 'UL' || p.tagName === 'OL') depth += 1; p = p.parentElement; }
      out.push('\n' + '  '.repeat(Math.max(0, depth - 1)) + '- ');
      for (const ch of el.childNodes) walk(ch);
      return;
    }
    if (tag === 'UL' || tag === 'OL') {
      out.push('\n');
      for (const ch of el.childNodes) walk(ch);
      out.push('\n');
      return;
    }
    const isBlock = BLOCK_TAGS.has(tag);
    if (isBlock) out.push('\n');
    for (const ch of el.childNodes) walk(ch);
    if (isBlock) out.push('\n');
  }

  walk(root);
  let s = out.join('');
  s = s.replace(/\r\n?/g, '\n').replace(/\u00a0/g, ' ');
  s = s.replace(/[ \t]+\n/g, '\n');
  s = s.replace(/\n[ \t]+\n/g, '\n\n');
  s = s.replace(/\n{3,}/g, '\n\n');
  s = s.replace(/\n\n+(```)/g, '\n$1');
  s = s.replace(/(```)\n\n+/g, '$1\n');
  return s.replace(/^\n+/, '').replace(/\n+$/, '');
}
"""


class DeepSeekBridgeWorker:
    """Owns one isolated Playwright BrowserContext wired to a DeepSeek session."""

    def __init__(
        self,
        *,
        session_id: str,
        slug: str,
        display_name: str,
        storage_state: dict[str, Any] | None,
        base_url: str,
        selectors_loader: SelectorLoader,
        headless: bool = True,
        generation_timeout: float = 120.0,
        cooldown_seconds: float = 2.0,
        is_enabled: bool = True,
    ) -> None:
        self.session_id = session_id
        self.slug = slug
        self.display_name = display_name
        self.storage_state = storage_state
        self.base_url = base_url
        self.selectors_loader = selectors_loader
        self.headless = headless
        self.generation_timeout = generation_timeout
        self.cooldown_seconds = cooldown_seconds
        self.is_enabled = is_enabled

        # Pool-managed attributes
        self.state = "stopped"
        self.status_reason: str | None = None
        self.cooldown_until: Any = None
        self.total_requests = 0
        self.consecutive_errors = 0

        # Runtime
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._generation_lock = asyncio.Lock()
        self._queue: asyncio.Queue | None = None
        self._parser: DeepSeekStreamParser | None = None
        self._response_capture: list[str] = []
        self._response_tasks: set[asyncio.Task] = set()
        self._captured_via_hook = False
        self._request_active = False
        self._stream_end_sent = False
        self.last_chat_url: str | None = None
        self.last_source: str | None = None
        self.last_ttft_ms: int | None = None

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        from playwright.async_api import async_playwright

        from app.bridge.browser import launch_chromium

        nav_timeout = int(self.selectors_loader.timings("navigation_timeout_ms", 30000))
        self._playwright = await async_playwright().start()
        try:
            self._browser = await launch_chromium(self._playwright, headless=self.headless)
            context_kwargs: dict[str, Any] = {"viewport": {"width": 1280, "height": 900}}
            if self.storage_state:
                context_kwargs["storage_state"] = self.storage_state
            self._context = await self._browser.new_context(**context_kwargs)
            await self._context.add_init_script(FETCH_HOOK_SCRIPT)
            self._page = await self._context.new_page()
            await self._page.expose_function("__dsBridgeOnChunk", self._on_stream_chunk)
            await self._page.expose_function("__dsBridgeOnStreamEnd", self._on_stream_end)
            self._page.on("response", self._on_response)
            await self._page.goto(self.base_url, wait_until="domcontentloaded", timeout=nav_timeout)
            try:
                await self._page.wait_for_load_state("networkidle", timeout=min(nav_timeout, 5000))
            except Exception:
                pass
        except Exception:
            await self.stop()
            raise

    async def stop(self) -> None:
        self._request_active = False
        for task in list(self._response_tasks):
            task.cancel()
        self._response_tasks.clear()
        for closer in (self._page, self._context, self._browser):
            if closer is not None:
                try:
                    await closer.close()
                except Exception:
                    pass
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                pass
        self._page = None
        self._context = None
        self._browser = None
        self._playwright = None

    def is_alive(self) -> bool:
        return self._page is not None and not self._page.is_closed()

    # ------------------------------------------------------------------ network hooks
    def _url_matches_completion(self, url: str) -> bool:
        try:
            patterns = self.selectors_loader.completion_url_patterns()
        except Exception:
            return False
        return any(pattern in url for pattern in patterns)

    async def _on_stream_chunk(self, url: Any, text: Any) -> None:
        if not self._request_active or self._queue is None or self._parser is None:
            return
        if not self._url_matches_completion(str(url)):
            return
        self._captured_via_hook = True
        for delta in self._parser.feed_chunk(str(text)):
            self._queue.put_nowait(("delta", delta.kind, delta.text))
        # Stream may end with a control marker ({"v":"FINISHED"} / [DONE]) while
        # the HTTP connection is still kept open: finish immediately instead of
        # waiting for the socket to close or the generation timeout.
        if self._parser.done and not self._stream_end_sent:
            self._stream_end_sent = True
            for delta in self._parser.finish():
                self._queue.put_nowait(("delta", delta.kind, delta.text))
            self._queue.put_nowait(("stream_end",))

    async def _on_stream_end(self, url: Any) -> None:
        if not self._request_active or self._queue is None:
            return
        if not self._url_matches_completion(str(url)):
            return
        if self._stream_end_sent:
            return
        if self._parser is not None:
            for delta in self._parser.finish():
                self._queue.put_nowait(("delta", delta.kind, delta.text))
        self._stream_end_sent = True
        self._queue.put_nowait(("stream_end",))

    def _on_response(self, response: Any) -> None:
        try:
            url = response.url
        except Exception:
            return
        if not self._url_matches_completion(url):
            return
        task = asyncio.create_task(self._capture_response_body(response))
        self._response_tasks.add(task)
        task.add_done_callback(self._response_tasks.discard)

    async def _capture_response_body(self, response: Any) -> None:
        try:
            body = await response.text()
        except Exception:
            try:
                raw = await response.body()
                body = raw.decode("utf-8", errors="ignore")
            except Exception:
                return
        if body and self._request_active and not self._captured_via_hook:
            self._response_capture.append(body)

    # ------------------------------------------------------------------ selectors helpers
    async def _find_visible(self, selector: str, *, timeout_ms: int = 0, prefer: str = "first") -> Any:
        if self._page is None:
            return None
        locator = self._page.locator(selector)
        if timeout_ms > 0:
            try:
                await self._page.wait_for_selector(selector, state="visible", timeout=timeout_ms)
            except Exception:
                return None
        try:
            count = await locator.count()
        except Exception:
            return None
        indices = range(count) if prefer == "first" else range(count - 1, -1, -1)
        for index in indices:
            candidate = locator.nth(index)
            try:
                if await candidate.is_visible(timeout=150):
                    return candidate
            except Exception:
                continue
        return None

    async def _is_visible(self, selector: str, *, prefer: str = "first") -> bool:
        return (await self._find_visible(selector, timeout_ms=0, prefer=prefer)) is not None

    async def _read_last_text(self, selector: str) -> str:
        if self._page is None:
            return ""
        locator = None
        try:
            locator = self._page.locator(selector).last
            if await locator.count() == 0:
                return ""
            # Clean extraction: markdown-aware text without interface chrome
            # (copy buttons, code block headers, toolbars, citations, hidden nodes).
            cleaned = await locator.evaluate(EXTRACT_TEXT_JS)
            if isinstance(cleaned, str):
                return cleaned
        except Exception:
            pass
        try:
            if locator is None:
                return ""
            return (await locator.inner_text(timeout=1000)) or ""
        except Exception:
            return ""

    async def _toggle_active(self, element: Any) -> bool:
        for attr in ("aria-pressed", "data-active", "aria-checked"):
            try:
                value = await element.get_attribute(attr)
            except Exception:
                value = None
            if value is not None:
                return value.strip().lower() == "true"
        try:
            classes = (await element.get_attribute("class")) or ""
        except Exception:
            classes = ""
        lowered = classes.lower()
        return any(token in lowered for token in ("active", "selected", "checked"))

    async def _click_new_chat(self) -> None:
        selector = self.selectors_loader.selector("controls", "new_chat_button")
        element = await self._find_visible(selector, timeout_ms=0, prefer="last")
        if element is None:
            try:
                await self._page.goto(self.base_url, wait_until="domcontentloaded", timeout=10000)
            except Exception:
                pass
            return
        try:
            await element.click(timeout=5000)
            await asyncio.sleep(0.15)
            try:
                await self._page.wait_for_load_state("domcontentloaded", timeout=3000)
            except Exception:
                pass
        except Exception as exc:
            logger.warning("New chat click failed for session %s: %s", self.slug, exc)

    async def _set_toggle(self, key: str, desired: bool) -> None:
        selector = self.selectors_loader.selector("controls", key)
        element = await self._find_visible(selector, timeout_ms=0, prefer="last")
        if element is None:
            if desired:
                logger.warning("Toggle %s not found for session %s", key, self.slug)
            return
        active = await self._toggle_active(element)
        if active != desired:
            try:
                await element.click(timeout=5000)
                await asyncio.sleep(0.05)
            except Exception as exc:
                logger.warning("Toggle %s click failed for session %s: %s", key, self.slug, exc)

    # ------------------------------------------------------------------ health
    async def check_health(self) -> HealthResult:
        if not self.is_alive():
            return HealthResult("unavailable", "page_not_started")
        try:
            return await detect_health(self._page, self.selectors_loader.data)
        except Exception as exc:
            logger.warning("Health check failed for session %s: %s", self.slug, exc)
            return HealthResult("unavailable", "health_check_error")

    async def screenshot(self) -> bytes:
        if not self.is_alive():
            raise BridgeWorkerError("selector_error", "Worker page is not open")
        return await self._page.screenshot(type="png", full_page=False)

    # ------------------------------------------------------------------ generation
    async def _ensure_ready(self) -> None:
        if not self.is_alive():
            raise BridgeWorkerError("selector_error", "Worker page is not open")
        health = await self.check_health()
        if not health.ok:
            self.status_reason = health.reason
            raise BridgeWorkerError(health.status, HEALTH_MESSAGES.get(health.status, "DeepSeek session is unavailable."))

    def _append_text_attachments(self, attachments: list[Attachment], prompt: str) -> str:
        parts: list[str] = []
        for attachment in attachments:
            if not is_text_attachment(attachment):
                raise BridgeWorkerError(
                    "selector_error",
                    f"Could not attach file {attachment.name}: the file upload input was not found on the DeepSeek page.",
                )
            text = attachment.data.decode("utf-8", errors="replace")
            parts.append(f"[Файл: {attachment.name}]\n{text}")
        if not parts:
            return prompt
        return "\n\n".join(parts) + ("\n\n" + prompt if prompt else "")

    async def _attach_files(self, attachments: list[Attachment], prompt: str) -> str:
        if not attachments:
            return prompt
        file_input_selector = self.selectors_loader.get("input", "file_input", default="input[type='file']")
        file_input_selector = str(file_input_selector or "input[type='file']")
        locator = None
        try:
            candidate = self._page.locator(file_input_selector).first
            if await candidate.count() > 0:
                locator = candidate
        except Exception:
            locator = None

        if locator is not None:
            payloads: list[dict[str, Any]] = []
            for index, attachment in enumerate(attachments):
                payloads.append(
                    {
                        "name": sanitize_filename(attachment.name, f"file{index}"),
                        "mimeType": attachment.mime or "application/octet-stream",
                        "buffer": attachment.data,
                    }
                )
            try:
                await locator.set_input_files(payloads)
                preview_selector = self.selectors_loader.get("attachments", "preview", default="")
                if preview_selector:
                    try:
                        await self._page.wait_for_selector(str(preview_selector), timeout=15000)
                    except Exception:
                        logger.warning("Attachment preview indicator did not appear for session %s", self.slug)
                await asyncio.sleep(0.25)
                return prompt
            except Exception as exc:
                logger.warning("File upload via input failed for session %s: %s", self.slug, exc)
        return self._append_text_attachments(attachments, prompt)

    async def _prepare_request(
        self, prompt: str, mode: str, chat_url: str | None, attachments: list[Attachment] | None = None
    ) -> str:
        nav_timeout = int(self.selectors_loader.timings("navigation_timeout_ms", 30000))
        if chat_url:
            await self._page.goto(chat_url, wait_until="domcontentloaded", timeout=nav_timeout)
        else:
            await self._click_new_chat()
        await self._set_toggle("deepthink_toggle", mode == "reasoner")
        await self._set_toggle("search_toggle", mode == "web")

        if attachments:
            prompt = await self._attach_files(attachments, prompt)

        textarea_selector = self.selectors_loader.selector("input", "textarea")
        textarea = await self._find_visible(textarea_selector, timeout_ms=nav_timeout, prefer="first")
        if textarea is None:
            raise BridgeWorkerError("selector_error", "DeepSeek input textarea was not found")
        await textarea.click()
        await textarea.fill(prompt)
        await asyncio.sleep(0.05)
        return prompt

    async def _click_send(self) -> None:
        send_selector = self.selectors_loader.selector("input", "send_button")
        button = await self._find_visible(send_selector, timeout_ms=5000, prefer="last")
        if button is not None:
            await button.click(timeout=5000)
            return
        # Fallback: в актуальной вёрстке DeepSeek кнопка отправки может менять
        # классы/обёртку. Отправляем сообщение клавишей Enter из поля ввода.
        textarea_selector = self.selectors_loader.selector("input", "textarea")
        textarea = await self._find_visible(textarea_selector, timeout_ms=3000, prefer="first")
        if textarea is not None:
            logger.warning("Send button not found for session %s; pressing Enter instead", self.slug)
            await textarea.focus()
            await textarea.press("Enter")
            return
        raise BridgeWorkerError("selector_error", "DeepSeek send button was not found")

    def _take_capture_deltas(self) -> list[StreamDelta]:
        deltas: list[StreamDelta] = []
        bodies = list(self._response_capture)
        self._response_capture.clear()
        for body in bodies:
            parser = DeepSeekStreamParser()
            deltas.extend(parser.feed_chunk(body))
            deltas.extend(parser.finish())
        return deltas

    async def _dom_fallback(self, deadline: float) -> AsyncIterator[WorkerDelta]:
        poll = self.selectors_loader.timings("poll_interval_ms", 120) / 1000.0
        idle = self.selectors_loader.timings("idle_finish_ms", 900) / 1000.0
        content_selector = self.selectors_loader.selector("messages", "assistant_container")
        reasoning_selector = self.selectors_loader.selector("messages", "reasoning_container")
        stop_selector = self.selectors_loader.selector("controls", "stop_button")
        content_tracker = DomDiffTracker()
        reasoning_tracker = DomDiffTracker()
        first_poll_done = False
        last_change = time.monotonic()

        while True:
            if time.monotonic() > deadline:
                raise BridgeWorkerError("generation_timeout", "Timed out waiting for DeepSeek response (DOM fallback)")
            content_text = await self._read_last_text(content_selector)
            reasoning_text = await self._read_last_text(reasoning_selector)
            for kind, tracker, text in (
                ("content", content_tracker, content_text),
                ("reasoning", reasoning_tracker, reasoning_text),
            ):
                delta = tracker.update(text)
                if delta:
                    last_change = time.monotonic()
                    yield WorkerDelta(kind, delta)
            stop_visible = await self._is_visible(stop_selector)
            if not stop_visible and first_poll_done:
                since_change = time.monotonic() - last_change
                has_text = bool(content_tracker.accum or reasoning_tracker.accum)
                if has_text and since_change >= idle:
                    break
                if not has_text and since_change >= idle * 2:
                    break
            first_poll_done = True
            await asyncio.sleep(poll)

    async def generate(
        self,
        prompt: str,
        mode: str,
        chat_url: str | None = None,
        attachments: list[Attachment] | None = None,
    ) -> AsyncIterator[WorkerDelta]:
        async with self._generation_lock:
            await self._ensure_ready()
            loop = asyncio.get_running_loop()
            started = loop.time()
            timeout = self.selectors_loader.timings("generation_timeout_seconds", self.generation_timeout)
            deadline = started + timeout
            fallback_delay = min(2.0, max(0.4, timeout / 10.0))

            self._queue = asyncio.Queue()
            self._parser = DeepSeekStreamParser()
            self._response_capture = []
            self._captured_via_hook = False
            self._stream_end_sent = False
            self._request_active = True
            self.last_chat_url = None

            content_chars = 0
            reasoning_chars = 0
            ttft_ms: int | None = None
            source: str | None = None

            def _mark_ttft() -> int:
                nonlocal ttft_ms
                if ttft_ms is None:
                    ttft_ms = int((loop.time() - started) * 1000)
                return ttft_ms

            try:
                effective_prompt = await self._prepare_request(prompt, mode, chat_url, attachments)
                prompt = effective_prompt
                await self._click_send()

                first: Any = None
                try:
                    first = await asyncio.wait_for(
                        self._queue.get(), timeout=max(0.01, min(fallback_delay, deadline - loop.time()))
                    )
                except TimeoutError:
                    first = None

                if first is None:
                    captured = self._take_capture_deltas()
                    if captured:
                        source = "network_sse"
                        for delta in captured:
                            if delta.kind == "reasoning":
                                reasoning_chars += len(delta.text)
                            else:
                                content_chars += len(delta.text)
                            _mark_ttft()
                            yield WorkerDelta(delta.kind, delta.text)
                    else:
                        source = "dom_fallback"
                        async for dom_delta in self._dom_fallback(deadline):
                            if dom_delta.kind == "reasoning":
                                reasoning_chars += len(dom_delta.text)
                            else:
                                content_chars += len(dom_delta.text)
                            _mark_ttft()
                            yield dom_delta
                else:
                    source = "network_sse"
                    item = first
                    while True:
                        kind = item[0]
                        if kind == "delta":
                            _, dkind, dtext = item
                            if dkind == "reasoning":
                                reasoning_chars += len(dtext)
                            else:
                                content_chars += len(dtext)
                            _mark_ttft()
                            yield WorkerDelta(dkind, dtext)
                        elif kind == "stream_error":
                            message = str(item[1]) if len(item) > 1 else "Stream error"
                            raise BridgeWorkerError("selector_error", message)
                        elif kind == "stream_end":
                            # Drain any items queued before the end marker.
                            while not self._queue.empty():
                                nxt = self._queue.get_nowait()
                                if nxt[0] == "delta":
                                    _, dkind, dtext = nxt
                                    if dkind == "reasoning":
                                        reasoning_chars += len(dtext)
                                    else:
                                        content_chars += len(dtext)
                                    _mark_ttft()
                                    yield WorkerDelta(dkind, dtext)
                                elif nxt[0] == "stream_error":
                                    message = str(nxt[1]) if len(nxt) > 1 else "Stream error"
                                    raise BridgeWorkerError("selector_error", message)
                            break

                        remaining = deadline - loop.time()
                        if remaining <= 0:
                            raise BridgeWorkerError("generation_timeout", "Timed out waiting for DeepSeek response")
                        try:
                            item = await asyncio.wait_for(self._queue.get(), timeout=min(remaining, 5.0))
                        except TimeoutError:
                            if loop.time() >= deadline:
                                raise BridgeWorkerError(
                                    "generation_timeout", "Timed out waiting for DeepSeek response"
                                ) from None
                            item = await self._queue.get()

                    for delta in self._parser.finish():
                        if delta.kind == "reasoning":
                            reasoning_chars += len(delta.text)
                        else:
                            content_chars += len(delta.text)
                        _mark_ttft()
                        yield WorkerDelta(delta.kind, delta.text)

                    if content_chars + reasoning_chars == 0:
                        for delta in self._take_capture_deltas():
                            if delta.kind == "reasoning":
                                reasoning_chars += len(delta.text)
                            else:
                                content_chars += len(delta.text)
                            _mark_ttft()
                            yield WorkerDelta(delta.kind, delta.text)

                # Post-generation health check: surface login / challenge screens
                # that appeared while generating.
                health = await self.check_health()
                if not health.ok:
                    self.status_reason = health.reason
                    raise BridgeWorkerError(
                        health.status, HEALTH_MESSAGES.get(health.status, "DeepSeek session is unavailable.")
                    )

                if content_chars + reasoning_chars == 0:
                    raise BridgeWorkerError("selector_error", "DeepSeek returned an empty response")

                self.last_source = source
                self.last_ttft_ms = ttft_ms
                self.last_chat_url = self._page.url if self._page is not None else None
            finally:
                self._request_active = False
                self._queue = None
                self._parser = None
                self._response_capture = []
