from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_pool, verify_admin
from app.bridge.manual_session import run_manual_session
from app.bridge.worker import BridgeWorkerError
from app.db.models import DeepSeekSession
from app.db.session import AsyncSessionLocal, get_db
from app.schemas.admin import (
    ImportStateRequest,
    SessionActionResponse,
    SessionCreate,
    SessionListResponse,
    SessionOut,
    SessionUpdate,
)
from app.services.session_service import (
    SessionService,
    register_bridge_event,
    serialize_session,
    touch_health_check,
)

logger = logging.getLogger("api.sessions")

router = APIRouter(prefix="/sessions", tags=["admin-sessions"], dependencies=[Depends(verify_admin)])
service = SessionService()
_manual_tasks: dict[str, asyncio.Task] = {}


async def shutdown_manual_tasks() -> None:
    tasks = list(_manual_tasks.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _manual_tasks.clear()


async def _get_or_404(db: AsyncSession, session_id: str) -> DeepSeekSession:
    row = await db.get(DeepSeekSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return row


@router.get("", response_model=SessionListResponse)
async def list_sessions(db: AsyncSession = Depends(get_db), pool=Depends(get_pool)) -> SessionListResponse:
    rows = await service.list_sessions(db)
    return SessionListResponse(
        items=[serialize_session(row, pool) for row in rows],
        queue_size=pool.queue_size,
        max_queue_size=pool.max_queue_size,
    )


@router.post("", response_model=SessionOut, status_code=201)
async def create_session(
    payload: SessionCreate, db: AsyncSession = Depends(get_db), pool=Depends(get_pool)
) -> SessionOut:
    try:
        row = await service.create_session(db, payload)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Session slug already exists") from None
    return serialize_session(row, pool)


@router.patch("/{session_id}", response_model=SessionOut)
async def update_session(
    session_id: str,
    payload: SessionUpdate,
    db: AsyncSession = Depends(get_db),
    pool=Depends(get_pool),
) -> SessionOut:
    row = await _get_or_404(db, session_id)
    row = await service.update_session(db, row, payload, pool)
    return serialize_session(row, pool)


@router.delete("/{session_id}", status_code=204)
async def delete_session(
    session_id: str, db: AsyncSession = Depends(get_db), pool=Depends(get_pool)
) -> Response:
    row = await _get_or_404(db, session_id)
    await service.delete_session(db, row, pool)
    return Response(status_code=204)


@router.post("/{session_id}/import-state", response_model=SessionOut)
async def import_state(
    session_id: str,
    payload: ImportStateRequest,
    db: AsyncSession = Depends(get_db),
    pool=Depends(get_pool),
) -> SessionOut:
    row = await _get_or_404(db, session_id)
    try:
        row = await service.import_state(db, row, payload.storage_state)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid storage_state: {exc}") from None
    return serialize_session(row, pool)


@router.post("/{session_id}/start", response_model=SessionActionResponse)
async def start_session(
    session_id: str, db: AsyncSession = Depends(get_db), pool=Depends(get_pool)
) -> SessionActionResponse:
    row = await _get_or_404(db, session_id)
    try:
        await pool.start_session(row)
    except Exception as exc:
        logger.exception("Failed to start session %s", row.slug)
        await db.refresh(row)
        return SessionActionResponse(
            ok=False, session=serialize_session(row, pool), detail=f"Failed to start worker: {exc}"
        )
    await db.refresh(row)
    return SessionActionResponse(ok=True, session=serialize_session(row, pool), detail=row.status_reason)


@router.post("/{session_id}/stop", response_model=SessionActionResponse)
async def stop_session(
    session_id: str, db: AsyncSession = Depends(get_db), pool=Depends(get_pool)
) -> SessionActionResponse:
    row = await _get_or_404(db, session_id)
    stopped = await pool.stop_session(session_id)
    await db.refresh(row)
    return SessionActionResponse(
        ok=True, session=serialize_session(row, pool), detail=None if stopped else "Worker was not running"
    )


@router.post("/{session_id}/check", response_model=SessionActionResponse)
async def check_session(
    session_id: str, db: AsyncSession = Depends(get_db), pool=Depends(get_pool)
) -> SessionActionResponse:
    row = await _get_or_404(db, session_id)
    health = await pool.health_check(session_id)
    if health is None:
        return SessionActionResponse(
            ok=False, session=serialize_session(row, pool), detail="Worker is not running"
        )
    await touch_health_check(session_id)
    await db.refresh(row)
    return SessionActionResponse(
        ok=health.ok, session=serialize_session(row, pool), detail=health.reason or health.status
    )


@router.post("/{session_id}/manual", response_model=SessionActionResponse)
async def manual_intervention(
    session_id: str, db: AsyncSession = Depends(get_db), pool=Depends(get_pool)
) -> SessionActionResponse:
    row = await _get_or_404(db, session_id)
    existing = _manual_tasks.get(session_id)
    if existing is not None and not existing.done():
        return SessionActionResponse(
            ok=True,
            session=serialize_session(row, pool),
            detail="The manual intervention window is already open",
        )
    slug = row.slug
    await pool.stop_session(session_id)
    await db.refresh(row)

    async def _runner() -> None:
        try:
            result = await run_manual_session(slug)
            if result.get("saved"):
                await register_bridge_event(
                    session_id, "info", "manual_session_saved", f"Session {slug} was updated via manual intervention."
                )
                async with AsyncSessionLocal() as db2:
                    fresh = await db2.get(DeepSeekSession, session_id)
                    if fresh is not None:
                        try:
                            await pool.start_session(fresh)
                        except Exception as exc:  # noqa: BLE001
                            logger.error("Failed to restart session %s after manual save: %s", slug, exc)
            else:
                await register_bridge_event(
                    session_id,
                    "info",
                    "manual_session_closed",
                    f"Manual intervention for {slug} was closed without saving.",
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Manual session failed for %s", slug)
            await register_bridge_event(
                session_id, "error", "manual_session_error", f"Manual intervention error: {exc}"
            )
        finally:
            _manual_tasks.pop(session_id, None)

    _manual_tasks[session_id] = asyncio.create_task(_runner(), name=f"manual-{slug}")
    return SessionActionResponse(
        ok=True,
        session=serialize_session(row, pool),
        detail="A browser window has been opened: solve the captcha and click “Save session and reconnect”",
    )


@router.get("/{session_id}/screenshot")
async def screenshot_session(session_id: str, db: AsyncSession = Depends(get_db), pool=Depends(get_pool)):
    await _get_or_404(db, session_id)
    try:
        png = await pool.screenshot(session_id)
    except BridgeWorkerError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from None
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return Response(content=png, media_type="image/png")
