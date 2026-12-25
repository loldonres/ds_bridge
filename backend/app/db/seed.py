from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.config import Settings, get_settings
from app.core.security import hash_password
from app.db.base import Base
from app.db.models import AdminUser, DeepSeekSession, utcnow
from app.db.session import AsyncSessionLocal, engine


async def init_db_schema() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def seed_database(settings: Settings | None = None) -> None:
    """Create tables if missing and idempotently seed the admin and default session."""
    settings = settings or get_settings()
    await init_db_schema()

    async with AsyncSessionLocal() as db:
        admin = (
            await db.execute(select(AdminUser).where(AdminUser.email == settings.admin_email))
        ).scalar_one_or_none()
        if admin is None:
            db.add(
                AdminUser(
                    email=settings.admin_email,
                    password_hash=hash_password(settings.admin_password),
                    created_at=utcnow(),
                )
            )

        session = (
            await db.execute(select(DeepSeekSession).where(DeepSeekSession.slug == "ds-main"))
        ).scalar_one_or_none()
        if session is None:
            db.add(
                DeepSeekSession(
                    slug="ds-main",
                    display_name="DeepSeek Main",
                    status="stopped",
                    is_enabled=True,
                    cooldown_seconds=settings.default_session_cooldown_seconds,
                    created_at=utcnow(),
                )
            )
        await db.commit()


async def _main() -> None:
    await seed_database()
    print("Seed completed: admin user and default session 'ds-main' are ready.")


if __name__ == "__main__":
    asyncio.run(_main())
