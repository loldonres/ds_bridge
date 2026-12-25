from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import verify_admin
from app.db.session import get_db
from app.schemas.metrics import MetricsSummary, TimeseriesResponse
from app.services.metrics_service import get_summary, get_timeseries

router = APIRouter(prefix="/metrics", tags=["admin-metrics"], dependencies=[Depends(verify_admin)])


@router.get("/summary", response_model=MetricsSummary)
async def metrics_summary(range: str = "24h", db: AsyncSession = Depends(get_db)) -> MetricsSummary:
    return await get_summary(db, range)


@router.get("/timeseries", response_model=TimeseriesResponse)
async def metrics_timeseries(range: str = "24h", db: AsyncSession = Depends(get_db)) -> TimeseriesResponse:
    return await get_timeseries(db, range)
