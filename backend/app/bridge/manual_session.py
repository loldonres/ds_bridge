"""Manual intervention in a DeepSeek session (CAPTCHA, login, security checks).

Opens a visible Chromium window with the session's saved storage_state:
  * tab 1: chat.deepseek.com — the user solves CAPTCHA / completes login manually;
  * tab 2: control panel — «Сохранить сессию и переподключить» or «Закрыть без сохранения».

On save the fresh storage_state is encrypted with Fernet and written back to the
deepseek_sessions table. Can be used from the admin panel (auto restart worker)
or directly as a CLI helper.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from typing import Any

from sqlalchemy import select

from app.bridge.selector_loader import get_selector_loader
from app.config import get_settings
from app.core.security import encrypt_text
from app.db.models import DeepSeekSession, utcnow
from app.db.seed import seed_database
from app.db.session import AsyncSessionLocal, dispose_engine
from app.services.session_service import decrypt_storage_state

logger = logging.getLogger("bridge.manual")


def build_control_html(session_slug: str, target_url: str) -> str:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>DS Bridge — manual session control / ручное управление сессией</title>
<style>
  html,body{{height:100%;margin:0}}
  body{{display:flex;align-items:center;justify-content:center;background:#f1f5f9;color:#0f172a;
    font-family:'Inter','Helvetica Neue',sans-serif}}
  .box{{max-width:620px;padding:28px 32px;background:#fff;border:1px solid #e2e8f0;border-radius:10px}}
  h1{{font-size:18px;margin:0 0 6px;font-weight:600}}
  .meta{{font-size:12px;color:#64748b;word-break:break-all;margin:0 0 16px}}
  ol{{margin:0 0 18px 20px;padding:0;font-size:14px;line-height:1.6;color:#334155}}
  ol span{{color:#64748b;font-size:13px}}
  .row{{display:flex;flex-wrap:wrap;gap:8px}}
  button{{font:inherit;font-size:13px;font-weight:500;padding:9px 14px;border-radius:6px;cursor:pointer;
    border:1px solid #0f766e;background:#0f766e;color:#fff}}
  button.secondary{{background:#fff;color:#0f172a;border-color:#cbd5e1}}
  button:disabled{{opacity:.5;cursor:default}}
  .hint{{font-size:12px;color:#64748b;margin-top:14px}}
</style></head><body>
<div class="box">
  <h1>Ручное управление сессией / Manual session control</h1>
  <p class="meta">Сессия / Session: {session_slug} &nbsp;|&nbsp; {target_url}</p>
  <ol>
    <li>Перейдите на вкладку DeepSeek (соседняя вкладка этого окна) и решите капчу либо завершите вход.<br>
      <span>Switch to the DeepSeek tab (next to this one) and solve the captcha or finish signing in.</span></li>
    <li>Вернитесь на эту вкладку и нажмите «Сохранить сессию и переподключить».<br>
      <span>Return to this tab and click “Save session and reconnect”.</span></li>
  </ol>
  <div class="row">
    <button id="save" onclick="done('save')">Сохранить сессию и переподключить / Save session and reconnect</button>
    <button id="cancel" class="secondary" onclick="done('cancel')">Закрыть без сохранения / Close without saving</button>
  </div>
  <div class="hint">Окно браузера можно закрыть: состояние сессии не изменится. / You can close the browser window: the session state will not change.</div>
</div>
<script>
  function done(action) {{
    document.getElementById('save').disabled = true;
    document.getElementById('cancel').disabled = true;
    try {{ window.__dsManualDone(action); }} catch (e) {{}}
  }}
</script>
</body></html>"""


async def _load_or_create_session(session_slug: str) -> tuple[str, dict[str, Any] | None]:
    settings = get_settings()
    await seed_database(settings)
    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(select(DeepSeekSession).where(DeepSeekSession.slug == session_slug))
        ).scalar_one_or_none()
        if row is None:
            row = DeepSeekSession(
                slug=session_slug,
                display_name=session_slug,
                status="stopped",
                is_enabled=True,
                cooldown_seconds=settings.default_session_cooldown_seconds,
                created_at=utcnow(),
            )
            db.add(row)
            await db.commit()
            await db.refresh(row)
        return row.id, decrypt_storage_state(row)


async def run_manual_session(
    session_slug: str,
    *,
    base_url: str | None = None,
    headless: bool = False,
    auto_action: str | None = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Open a visible browser for manual intervention.

    Returns {"action": "save"|"cancel"|"close"|"timeout", "saved": bool, "session_id": ...}.
    """
    from playwright.async_api import async_playwright

    session_id, storage_state = await _load_or_create_session(session_slug)
    target_url = base_url or get_selector_loader().effective_base_url()
    loop = asyncio.get_running_loop()
    result_future: asyncio.Future[str] = loop.create_future()

    def finish(action: str) -> None:
        if not result_future.done():
            result_future.set_result(action)

    async with async_playwright() as playwright:
        from app.bridge.browser import launch_chromium

        browser = await launch_chromium(playwright, headless=headless)
        context_kwargs: dict[str, Any] = {"viewport": {"width": 1280, "height": 900}}
        if storage_state:
            context_kwargs["storage_state"] = storage_state
        context = await browser.new_context(**context_kwargs)
        context.on("close", lambda *_: finish("close"))

        ds_page = await context.new_page()
        try:
            await ds_page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Manual session: failed to open %s: %s", target_url, exc)

        control_page = await context.new_page()

        async def _on_done(source: Any = None, action: Any = None) -> None:
            finish(str(action or "cancel"))

        await control_page.expose_function("__dsManualDone", _on_done)
        await control_page.set_content(build_control_html(session_slug, target_url), wait_until="domcontentloaded")
        try:
            await control_page.bring_to_front()
        except Exception:
            pass

        if auto_action:
            await asyncio.sleep(0.3)
            finish(auto_action)

        try:
            if timeout_seconds is not None:
                await asyncio.wait_for(asyncio.shield(result_future), timeout=timeout_seconds)
            else:
                await asyncio.shield(result_future)
        except TimeoutError:
            finish("timeout")
        except asyncio.CancelledError:
            finish("cancel")
            raise

        action = result_future.result() if result_future.done() else "cancel"
        saved = False
        if action == "save":
            try:
                state = await context.storage_state()
                encrypted = encrypt_text(json.dumps(state))
                async with AsyncSessionLocal() as db:
                    row = await db.get(DeepSeekSession, session_id)
                    if row is not None:
                        row.encrypted_storage_state = encrypted
                        row.status = "stopped"
                        row.status_reason = None
                        row.cooldown_until = None
                        await db.commit()
                        saved = True
            except Exception as exc:  # noqa: BLE001
                logger.error("Manual session: failed to save storage_state: %s", exc)
                saved = False

        try:
            await context.close()
        except Exception:
            pass
        try:
            await browser.close()
        except Exception:
            pass

    return {"action": action, "saved": saved, "session_id": session_id}


def main() -> None:
    parser = argparse.ArgumentParser(description="Manual intervention in a DeepSeek session (CAPTCHA / login)")
    parser.add_argument("--session", default="ds-main", help="Session slug (default: ds-main)")
    parser.add_argument("--base-url", default=None, help="Override DeepSeek base URL")
    args = parser.parse_args()

    async def _runner() -> int:
        try:
            result = await run_manual_session(args.session, base_url=args.base_url)
            print(f"Результат: {result}")
            return 0 if result.get("saved") else 1
        finally:
            await dispose_engine()

    raise SystemExit(asyncio.run(_runner()))


if __name__ == "__main__":
    main()
