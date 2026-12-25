"""One-time interactive helper for manual DeepSeek login.

Usage:
    python -m app.bridge.login_helper --session ds-main

Opens a visible Chromium window on chat.deepseek.com, waits until the user
finishes logging in manually (and passes any security checks), then saves the
encrypted Playwright storage_state into the deepseek_sessions table.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from sqlalchemy import select

from app.bridge.selector_loader import get_selector_loader
from app.config import get_settings
from app.core.security import encrypt_text
from app.db.models import DeepSeekSession, utcnow
from app.db.seed import seed_database
from app.db.session import AsyncSessionLocal, dispose_engine
from app.services.session_service import decrypt_storage_state


async def run_login(session_slug: str, base_url: str | None = None) -> int:
    from playwright.async_api import async_playwright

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
        session_id = row.id
        storage_state = decrypt_storage_state(row)

    target_url = base_url or get_selector_loader().effective_base_url()
    print("=" * 70)
    print("DeepSeek Web-to-API Bridge — manual session login / ручной вход в сессию")
    print(f"Session: {session_slug}")
    print(f"Opening: {target_url}")
    print("Sign in to your DeepSeek account in the opened browser window.")
    print("Complete all security checks manually.")
    print("Войдите в свой аккаунт DeepSeek в открывшемся окне браузера и пройдите проверки вручную.")
    print("=" * 70)

    async with async_playwright() as playwright:
        from app.bridge.browser import launch_chromium

        browser = await launch_chromium(playwright, headless=False)
        context_kwargs = {"viewport": {"width": 1280, "height": 900}}
        if storage_state:
            context_kwargs["storage_state"] = storage_state
        context = await browser.new_context(**context_kwargs)
        page = await context.new_page()
        await page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
        await asyncio.to_thread(
            input,
            "После успешного входа нажмите Enter в этом терминале для сохранения сессии... "
            "(press Enter here after a successful login to save the session)",
        )
        state = await context.storage_state()
        await context.close()
        await browser.close()

    encrypted = encrypt_text(json.dumps(state))
    async with AsyncSessionLocal() as db:
        row = await db.get(DeepSeekSession, session_id)
        if row is not None:
            row.encrypted_storage_state = encrypted
            row.status = "stopped"
            row.status_reason = None
            await db.commit()
    print(f"Session '{session_slug}' saved (storage_state encrypted with Fernet).")
    print("Start the server and start the session in the dashboard: POST /api/admin/sessions/{id}/start")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Manual DeepSeek login helper")
    parser.add_argument("--session", default="ds-main", help="Session slug (default: ds-main)")
    parser.add_argument("--base-url", default=None, help="Override DeepSeek base URL")
    args = parser.parse_args()

    async def _runner() -> int:
        try:
            return await run_login(args.session, args.base_url)
        finally:
            await dispose_engine()

    raise SystemExit(asyncio.run(_runner()))


if __name__ == "__main__":
    main()
