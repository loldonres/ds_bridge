from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.db.models import BridgeEvent
from app.db.session import AsyncSessionLocal

logger = logging.getLogger("bridge.telemetry")


class TelemetryLogger:
    """Background queue that persists request_logs rows without blocking responses."""

    def __init__(self, max_queue: int = 2000) -> None:
        self._queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=max_queue)
        self._task: asyncio.Task | None = None
        self._stopping = False

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stopping = False
            self._task = asyncio.create_task(self._worker(), name="telemetry-writer")

    async def _write_batch(self, batch: list[dict[str, Any]]) -> None:
        from app.db.models import RequestLog

        async with AsyncSessionLocal() as db:
            for record in batch:
                db.add(RequestLog(**record))
            await db.commit()

    async def _worker(self) -> None:
        while True:
            item = await self._queue.get()
            if item is None:
                self._queue.task_done()
                break
            batch = [item]
            stop_after = False
            while len(batch) < 50:
                try:
                    nxt = self._queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                if nxt is None:
                    stop_after = True
                    self._queue.task_done()
                    break
                batch.append(nxt)
            try:
                await self._write_batch(batch)
            except Exception as exc:  # pragma: no cover - defensive logging
                logger.error("Failed to write telemetry batch: %s", exc)
            finally:
                for _ in batch:
                    self._queue.task_done()
            if stop_after:
                break

    def enqueue(self, record: dict[str, Any]) -> None:
        if self._task is None or self._task.done():
            self.start()
        try:
            self._queue.put_nowait(record)
        except asyncio.QueueFull:
            logger.warning("Telemetry queue is full; dropping one log record")

    async def flush(self) -> None:
        """Wait until all currently queued records are written."""
        if self._task is None or self._task.done():
            return
        await self._queue.join()

    async def stop(self) -> None:
        if self._task is None or self._task.done():
            return
        await self.flush()
        try:
            self._queue.put_nowait(None)
        except asyncio.QueueFull:
            await self._queue.put(None)
        try:
            await asyncio.wait_for(self._task, timeout=5)
        except TimeoutError:
            self._task.cancel()
        self._task = None


async def log_bridge_event(
    *,
    session_id: str | None,
    level: str,
    event_type: str,
    message: str,
    db=None,
) -> None:
    """Persist a bridge_events row. Uses the passed session or opens a new one."""
    event = BridgeEvent(
        session_id=session_id, level=level, event_type=event_type, message=message
    )
    if db is not None:
        db.add(event)
        await db.commit()
        return
    try:
        async with AsyncSessionLocal() as own_db:
            own_db.add(event)
            await own_db.commit()
    except Exception as exc:  # pragma: no cover
        logger.error("Failed to persist bridge event: %s", exc)
