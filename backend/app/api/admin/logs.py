from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import verify_admin
from app.db.models import BridgeEvent, RequestLog
from app.db.session import get_db
from app.schemas.admin import EventOut, LogOut, LogsPage

router = APIRouter(tags=["admin-logs"], dependencies=[Depends(verify_admin)])

CSV_COLUMNS = [
    "id",
    "token_id",
    "session_id",
    "session_slug",
    "requested_model",
    "mode",
    "conversation_id",
    "is_stream",
    "capture_source",
    "status_code",
    "error_type",
    "error_message",
    "queue_wait_ms",
    "ttft_ms",
    "latency_ms",
    "prompt_chars",
    "completion_chars",
    "estimated_tokens",
    "created_at",
]


def _apply_filters(
    stmt: Any,
    *,
    session_id: str | None,
    status_code: int | None,
    mode: str | None,
    capture_source: str | None,
    error_type: str | None,
) -> Any:
    if session_id:
        stmt = stmt.where(RequestLog.session_id == session_id)
    if status_code is not None:
        stmt = stmt.where(RequestLog.status_code == status_code)
    if mode:
        stmt = stmt.where(RequestLog.mode == mode)
    if capture_source:
        stmt = stmt.where(RequestLog.capture_source == capture_source)
    if error_type:
        stmt = stmt.where(RequestLog.error_type == error_type)
    return stmt


@router.get("/logs", response_model=LogsPage)
async def get_logs(
    session_id: str | None = None,
    status_code: int | None = None,
    mode: str | None = None,
    capture_source: str | None = None,
    error_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
) -> LogsPage:
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    filters: dict[str, Any] = {
        "session_id": session_id,
        "status_code": status_code,
        "mode": mode,
        "capture_source": capture_source,
        "error_type": error_type,
    }
    count_stmt = _apply_filters(select(func.count()).select_from(RequestLog), **filters)
    total = int((await db.execute(count_stmt)).scalar_one() or 0)
    stmt = _apply_filters(select(RequestLog), **filters).order_by(RequestLog.created_at.desc())
    stmt = stmt.limit(limit).offset(offset)
    rows = list((await db.execute(stmt)).scalars().all())
    return LogsPage(items=[LogOut.model_validate(row) for row in rows], total=total, limit=limit, offset=offset)


@router.get("/logs/export.csv")
async def export_logs_csv(
    session_id: str | None = None,
    status_code: int | None = None,
    mode: str | None = None,
    capture_source: str | None = None,
    error_type: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> Response:
    filters: dict[str, Any] = {
        "session_id": session_id,
        "status_code": status_code,
        "mode": mode,
        "capture_source": capture_source,
        "error_type": error_type,
    }
    stmt = _apply_filters(select(RequestLog), **filters).order_by(RequestLog.created_at.asc())
    rows = list((await db.execute(stmt)).scalars().all())
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        writer.writerow([getattr(row, column) for column in CSV_COLUMNS])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="request_logs.csv"'},
    )


@router.get("/events", response_model=list[EventOut])
async def get_events(limit: int = 50, db: AsyncSession = Depends(get_db)) -> list[EventOut]:
    limit = max(1, min(limit, 500))
    stmt = select(BridgeEvent).order_by(BridgeEvent.created_at.desc()).limit(limit)
    rows = list((await db.execute(stmt)).scalars().all())
    return [EventOut.model_validate(row) for row in rows]
