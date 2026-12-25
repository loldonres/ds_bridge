from __future__ import annotations

from pydantic import BaseModel


class MetricsSummary(BaseModel):
    range: str
    total_requests: int
    success_rate: float
    avg_ttft_ms: float | None
    avg_latency_ms: float
    avg_queue_wait_ms: float
    errors: int
    modes: dict[str, int]


class TimeseriesPoint(BaseModel):
    ts: str
    requests: int
    errors: int
    avg_ttft_ms: float | None
    avg_latency_ms: float | None
    avg_queue_wait_ms: float | None


class TimeseriesResponse(BaseModel):
    range: str
    bucket_seconds: int
    points: list[TimeseriesPoint]
