from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RequestLog
from app.schemas.metrics import MetricsSummary, TimeseriesPoint, TimeseriesResponse

RANGE_DELTAS: dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}
BUCKET_SECONDS: dict[str, int] = {
    "1h": 300,
    "24h": 3600,
    "7d": 86400,
    "30d": 86400,
}


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def normalize_range(range_key: str | None) -> str:
    return range_key if range_key in RANGE_DELTAS else "24h"


async def _fetch_logs(db: AsyncSession, range_key: str) -> tuple[datetime, list[RequestLog]]:
    now = datetime.now(UTC)
    since = now - RANGE_DELTAS[range_key]
    since_naive = since.replace(tzinfo=None)
    result = await db.execute(
        select(RequestLog).where(RequestLog.created_at >= since_naive).order_by(RequestLog.created_at.asc())
    )
    return since, list(result.scalars().all())


def _is_error(log: RequestLog) -> bool:
    return log.status_code >= 400 or bool(log.error_type)


async def get_summary(db: AsyncSession, range_key: str | None) -> MetricsSummary:
    key = normalize_range(range_key)
    _since, logs = await _fetch_logs(db, key)
    total = len(logs)
    errors = sum(1 for log in logs if _is_error(log))
    success = total - errors
    ttft_values = [log.ttft_ms for log in logs if log.ttft_ms is not None]
    modes: dict[str, int] = {}
    for log in logs:
        modes[log.mode] = modes.get(log.mode, 0) + 1
    return MetricsSummary(
        range=key,
        total_requests=total,
        success_rate=round((success / total) * 100.0, 2) if total else 0.0,
        avg_ttft_ms=round(sum(ttft_values) / len(ttft_values), 1) if ttft_values else None,
        avg_latency_ms=round(sum(log.latency_ms for log in logs) / total, 1) if total else 0.0,
        avg_queue_wait_ms=round(sum(log.queue_wait_ms for log in logs) / total, 1) if total else 0.0,
        errors=errors,
        modes=modes,
    )


async def get_timeseries(db: AsyncSession, range_key: str | None) -> TimeseriesResponse:
    key = normalize_range(range_key)
    since, logs = await _fetch_logs(db, key)
    bucket = BUCKET_SECONDS[key]
    now = datetime.now(UTC)
    bucket_count = max(1, int((now - since).total_seconds() // bucket) + 1)

    buckets: list[dict[str, float | int | None]] = [
        {"requests": 0, "errors": 0, "ttft_sum": 0, "ttft_n": 0, "lat_sum": 0, "queue_sum": 0}
        for _ in range(bucket_count)
    ]
    for log in logs:
        created = _as_utc(log.created_at)
        index = int((created - since).total_seconds() // bucket)
        if index < 0 or index >= bucket_count:
            continue
        entry = buckets[index]
        entry["requests"] = int(entry["requests"] or 0) + 1
        if _is_error(log):
            entry["errors"] = int(entry["errors"] or 0) + 1
        if log.ttft_ms is not None:
            entry["ttft_sum"] = (entry["ttft_sum"] or 0) + log.ttft_ms
            entry["ttft_n"] = int(entry["ttft_n"] or 0) + 1
        entry["lat_sum"] = (entry["lat_sum"] or 0) + log.latency_ms
        entry["queue_sum"] = (entry["queue_sum"] or 0) + log.queue_wait_ms

    points: list[TimeseriesPoint] = []
    for index, entry in enumerate(buckets):
        requests = int(entry["requests"] or 0)
        ts = since + timedelta(seconds=bucket * index)
        points.append(
            TimeseriesPoint(
                ts=ts.isoformat(),
                requests=requests,
                errors=int(entry["errors"] or 0),
                avg_ttft_ms=(
                    round(float(entry["ttft_sum"] or 0) / int(entry["ttft_n"] or 1), 1)
                    if int(entry["ttft_n"] or 0)
                    else None
                ),
                avg_latency_ms=round(float(entry["lat_sum"] or 0) / requests, 1) if requests else None,
                avg_queue_wait_ms=round(float(entry["queue_sum"] or 0) / requests, 1) if requests else None,
            )
        )
    return TimeseriesResponse(range=key, bucket_seconds=bucket, points=points)
