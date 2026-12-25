from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bridge.pool import SessionPoolManager
from app.config import Settings, get_settings
from app.core.security import decrypt_text, encrypt_text
from app.db.models import BridgeEvent, DeepSeekSession, utcnow
from app.db.session import AsyncSessionLocal
from app.schemas.admin import SessionCreate, SessionOut, SessionUpdate

TRANSIENT_STATUSES = ("ready", "busy", "cooldown", "starting", "error")


def serialize_session(row: DeepSeekSession, pool: SessionPoolManager | None = None) -> SessionOut:
    worker = pool.get_worker(row.id) if pool is not None else None
    return SessionOut(
        id=row.id,
        slug=row.slug,
        display_name=row.display_name,
        status=row.status,
        status_reason=row.status_reason,
        is_enabled=row.is_enabled,
        cooldown_seconds=row.cooldown_seconds,
        cooldown_until=row.cooldown_until,
        total_requests=row.total_requests,
        consecutive_errors=row.consecutive_errors,
        last_health_check_at=row.last_health_check_at,
        has_storage_state=bool(row.encrypted_storage_state),
        worker_running=worker is not None and getattr(worker, "state", "stopped") != "stopped",
        last_chat_url=getattr(worker, "last_chat_url", None) if worker is not None else None,
        created_at=row.created_at,
    )


def decrypt_storage_state(row: DeepSeekSession) -> dict[str, Any] | None:
    if not row.encrypted_storage_state:
        return None
    try:
        return json.loads(decrypt_text(row.encrypted_storage_state))
    except Exception:
        return None


class SessionService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def list_sessions(self, db: AsyncSession) -> list[DeepSeekSession]:
        result = await db.execute(select(DeepSeekSession).order_by(DeepSeekSession.created_at.asc()))
        return list(result.scalars().all())

    async def get_session(self, db: AsyncSession, session_id: str) -> DeepSeekSession | None:
        return await db.get(DeepSeekSession, session_id)

    async def create_session(self, db: AsyncSession, payload: SessionCreate) -> DeepSeekSession:
        row = DeepSeekSession(
            slug=payload.slug,
            display_name=payload.display_name,
            status="stopped",
            is_enabled=payload.is_enabled,
            cooldown_seconds=(
                payload.cooldown_seconds
                if payload.cooldown_seconds is not None
                else self.settings.default_session_cooldown_seconds
            ),
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return row

    async def update_session(
        self, db: AsyncSession, row: DeepSeekSession, payload: SessionUpdate, pool: SessionPoolManager | None = None
    ) -> DeepSeekSession:
        data = payload.model_dump(exclude_unset=True)
        for key, value in data.items():
            setattr(row, key, value)
        await db.commit()
        await db.refresh(row)
        if pool is not None:
            await pool.update_settings(
                row.id,
                cooldown_seconds=row.cooldown_seconds,
                is_enabled=row.is_enabled,
                display_name=row.display_name,
            )
        return row

    async def delete_session(
        self, db: AsyncSession, row: DeepSeekSession, pool: SessionPoolManager | None = None
    ) -> None:
        if pool is not None:
            await pool.stop_session(row.id)
        await db.delete(row)
        await db.commit()

    async def import_state(self, db: AsyncSession, row: DeepSeekSession, storage_state: dict[str, Any] | str) -> DeepSeekSession:
        if isinstance(storage_state, str):
            parsed = json.loads(storage_state)
        else:
            parsed = storage_state
        if not isinstance(parsed, dict):
            raise ValueError("storage_state must be a JSON object")
        row.encrypted_storage_state = encrypt_text(json.dumps(parsed))
        await db.commit()
        await db.refresh(row)
        return row


def make_state_callback() -> Any:
    """Create the pool -> database state synchronisation callback."""

    async def _callback(worker: Any, status: str, reason: str | None, cooldown_until: datetime | None) -> None:
        async with AsyncSessionLocal() as db:
            row = await db.get(DeepSeekSession, worker.session_id)
            if row is None:
                return
            previous_status = row.status
            previous_reason = row.status_reason
            row.status = status
            row.status_reason = reason
            row.cooldown_until = cooldown_until
            row.total_requests = int(getattr(worker, "total_requests", row.total_requests) or 0)
            row.consecutive_errors = int(getattr(worker, "consecutive_errors", row.consecutive_errors) or 0)
            if status == "ready" and previous_status in ("needs_attention", "error", "starting", "stopped") and reason is None:
                db.add(
                    BridgeEvent(
                        session_id=worker.session_id,
                        level="info",
                        event_type="session_ready",
                        message=f"Session {getattr(worker, 'slug', row.slug)} is ready.",
                    )
                )
            elif status == "needs_attention" and reason in ("login_required", "challenge_detected"):
                if previous_status != status or previous_reason != reason:
                    db.add(
                        BridgeEvent(
                            session_id=worker.session_id,
                            level="warning",
                            event_type=str(reason),
                            message=(
                                f"Session {getattr(worker, 'slug', row.slug)} requires manual "
                                + (
                                    "login/captcha confirmation."
                                    if reason == "challenge_detected"
                                    else "login confirmation."
                                )
                            ),
                        )
                    )
            elif status == "cooldown" and reason == "rate_limited":
                if previous_reason != "rate_limited":
                    db.add(
                        BridgeEvent(
                            session_id=worker.session_id,
                            level="warning",
                            event_type="rate_limited",
                            message=f"Session {getattr(worker, 'slug', row.slug)}: temporary DeepSeek rate limit, cooling down.",
                        )
                    )
            elif status == "error":
                db.add(
                    BridgeEvent(
                        session_id=worker.session_id,
                        level="error",
                        event_type="worker_error",
                        message=f"Session {getattr(worker, 'slug', row.slug)}: worker error: {reason or 'unknown'}",
                    )
                )
            await db.commit()

    return _callback


async def reset_transient_statuses() -> None:
    """On startup mark sessions that were mid-flight as stopped (workers are gone)."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(DeepSeekSession).where(DeepSeekSession.status.in_(TRANSIENT_STATUSES)))
        for row in result.scalars().all():
            row.status = "stopped"
            row.status_reason = None
            row.cooldown_until = None
        await db.commit()


async def touch_health_check(session_id: str) -> None:
    async with AsyncSessionLocal() as db:
        row = await db.get(DeepSeekSession, session_id)
        if row is not None:
            row.last_health_check_at = utcnow()
            await db.commit()


async def update_session_status(session_id: str, status: str, reason: str | None = None) -> None:
    async with AsyncSessionLocal() as db:
        row = await db.get(DeepSeekSession, session_id)
        if row is not None:
            row.status = status
            row.status_reason = reason
            if status == "stopped":
                row.cooldown_until = None
            await db.commit()


async def register_bridge_event(session_id: str | None, level: str, event_type: str, message: str) -> None:
    async with AsyncSessionLocal() as db:
        db.add(
            BridgeEvent(
                session_id=session_id, level=level, event_type=event_type, message=message
            )
        )
        await db.commit()


def utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()
