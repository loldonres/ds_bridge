from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.bridge.health_detector import HealthResult
from app.config import Settings, get_settings

logger = logging.getLogger("bridge.pool")

StateCallback = Callable[[Any, str, str | None, datetime | None], Awaitable[None]]


class PoolTimeout(Exception):
    """No free worker became available within the queue timeout."""


class PoolFull(Exception):
    """The request queue has reached MAX_QUEUE_SIZE."""


class SessionUnavailable(Exception):
    """No running/ready sessions; immediate failure instead of waiting."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass
class AcquiredWorker:
    worker: Any
    queue_wait_ms: int


class SessionPoolManager:
    """Manages bridge workers, a waiting queue and per-session cooldowns."""

    def __init__(
        self,
        *,
        worker_factory: Callable[[Any], Any],
        selectors_loader: Any = None,
        settings: Settings | None = None,
        on_state_change: StateCallback | None = None,
        max_queue_size: int | None = None,
        queue_timeout_seconds: float | None = None,
    ) -> None:
        self._factory = worker_factory
        self._selectors_loader = selectors_loader
        self.settings = settings or get_settings()
        self._on_state_change = on_state_change
        self.max_queue_size = max_queue_size if max_queue_size is not None else self.settings.max_queue_size
        self.queue_timeout_seconds = (
            queue_timeout_seconds
            if queue_timeout_seconds is not None
            else self.settings.queue_timeout_seconds
        )
        self._workers: dict[str, Any] = {}
        self._cond = asyncio.Condition()
        self._waiters = 0
        self._closed = False
        self._cooldown_tasks: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------------ introspection
    @property
    def queue_size(self) -> int:
        return self._waiters

    @property
    def closed(self) -> bool:
        return self._closed

    def get_worker(self, session_id: str) -> Any | None:
        return self._workers.get(session_id)

    def get_worker_by_slug(self, slug: str) -> Any | None:
        for worker in self._workers.values():
            if getattr(worker, "slug", None) == slug:
                return worker
        return None

    def worker_running(self, session_id: str) -> bool:
        worker = self._workers.get(session_id)
        return worker is not None and getattr(worker, "state", "stopped") != "stopped"

    def list_workers(self) -> list[Any]:
        return list(self._workers.values())

    # ------------------------------------------------------------------ state transitions
    async def _notify(
        self,
        worker: Any,
        status: str,
        *,
        reason: str | None = None,
        cooldown_until: datetime | None = None,
    ) -> None:
        worker.state = status
        worker.status_reason = reason
        if self._on_state_change is not None:
            try:
                await self._on_state_change(worker, status, reason, cooldown_until)
            except Exception as exc:  # pragma: no cover - defensive
                logger.error("State callback failed for session %s: %s", getattr(worker, "slug", "?"), exc)

    def _schedule_cooldown(self, worker: Any, delay: float) -> None:
        previous = self._cooldown_tasks.pop(worker.session_id, None)
        if previous is not None and not previous.done():
            previous.cancel()

        async def _finish() -> None:
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                return
            async with self._cond:
                current = self._workers.get(worker.session_id)
                if current is not worker:
                    return
                if worker.state == "cooldown":
                    await self._notify(worker, "ready")
                    self._cond.notify_all()

        self._cooldown_tasks[worker.session_id] = asyncio.create_task(
            _finish(), name=f"cooldown-{getattr(worker, 'slug', worker.session_id)}"
        )

    # ------------------------------------------------------------------ worker lifecycle
    async def start_session(self, session_row: Any) -> Any:
        if self._closed:
            raise SessionUnavailable("shutdown", "Pool is shutting down")
        existing = self._workers.get(session_row.id)
        if existing is not None and getattr(existing, "state", "stopped") != "stopped":
            return existing

        worker = self._factory(session_row)
        worker.state = "starting"
        worker.status_reason = None
        self._workers[session_row.id] = worker
        await self._notify(worker, "starting")

        try:
            await worker.start()
            health: HealthResult = await worker.check_health()
            if health.ok:
                await self._notify(worker, "ready")
            else:
                await self._notify(worker, "needs_attention", reason=health.reason)
            async with self._cond:
                self._cond.notify_all()
            return worker
        except Exception as exc:
            logger.error("Failed to start worker for session %s: %s", getattr(session_row, "slug", "?"), exc)
            try:
                await worker.stop()
            except Exception:
                pass
            worker.state = "error"
            self._workers.pop(session_row.id, None)
            await self._notify(worker, "error", reason=str(exc)[:255])
            raise

    async def stop_session(self, session_id: str) -> bool:
        task = self._cooldown_tasks.pop(session_id, None)
        if task is not None and not task.done():
            task.cancel()
        worker = self._workers.pop(session_id, None)
        if worker is None:
            return False
        try:
            await worker.stop()
        except Exception as exc:  # pragma: no cover
            logger.warning("Error while stopping worker %s: %s", getattr(worker, "slug", session_id), exc)
        await self._notify(worker, "stopped", reason=None)
        async with self._cond:
            self._cond.notify_all()
        return True

    async def shutdown(self) -> None:
        self._closed = True
        for task in list(self._cooldown_tasks.values()):
            if not task.done():
                task.cancel()
        self._cooldown_tasks.clear()
        workers = list(self._workers.values())
        self._workers.clear()
        for worker in workers:
            try:
                await worker.stop()
            except Exception:
                pass
            worker.state = "stopped"
            if self._on_state_change is not None:
                try:
                    await self._on_state_change(worker, "stopped", None, None)
                except Exception:
                    pass
        async with self._cond:
            self._cond.notify_all()

    # ------------------------------------------------------------------ queue
    def _pick_available(self, now: datetime) -> Any | None:
        for worker in self._workers.values():
            if getattr(worker, "is_enabled", True) is False:
                continue
            state = getattr(worker, "state", "stopped")
            if state == "cooldown":
                cooldown_until = getattr(worker, "cooldown_until", None)
                if cooldown_until is not None and cooldown_until <= now:
                    # Cooldown elapsed; make it available immediately.
                    worker.state = "ready"
                    state = "ready"
            if state == "ready" and getattr(worker, "is_alive", lambda: True)():
                return worker
        return None

    async def acquire(self, timeout: float | None = None) -> AcquiredWorker:
        timeout = self.queue_timeout_seconds if timeout is None else timeout
        loop = asyncio.get_running_loop()
        started = loop.time()

        async with self._cond:
            while True:
                if self._closed:
                    raise SessionUnavailable("shutdown", "Bridge pool is shutting down.")
                now = datetime.now(UTC)
                worker = self._pick_available(now)
                if worker is not None:
                    wait_ms = int((loop.time() - started) * 1000)
                    await self._notify(worker, "busy")
                    return AcquiredWorker(worker=worker, queue_wait_ms=wait_ms)

                running = [w for w in self._workers.values() if getattr(w, "state", "stopped") != "stopped"]
                if not running:
                    raise SessionUnavailable("no_sessions", "No DeepSeek sessions are running.")

                busy = any(getattr(w, "state", "") in ("busy", "cooldown") for w in running)
                if not busy:
                    attention = next(
                        (w for w in running if getattr(w, "state", "") == "needs_attention"), None
                    )
                    if attention is not None:
                        reason = getattr(attention, "status_reason", None) or "needs_attention"
                        raise SessionUnavailable(
                            reason,
                            "DeepSeek session requires manual login or verification."
                            if reason in ("login_required", "challenge_detected")
                            else "No ready DeepSeek sessions available.",
                        )
                    raise SessionUnavailable("unavailable", "No ready DeepSeek sessions available.")

                remaining = timeout - (loop.time() - started)
                if remaining <= 0:
                    raise PoolTimeout()
                if self._waiters >= self.max_queue_size:
                    raise PoolFull()
                self._waiters += 1
                try:
                    await asyncio.wait_for(self._cond.wait(), timeout=remaining)
                except TimeoutError:
                    raise PoolTimeout() from None
                finally:
                    self._waiters -= 1

    async def release(self, worker: Any, *, ok: bool = True) -> None:
        async with self._cond:
            if self._workers.get(worker.session_id) is not worker:
                return
            if ok:
                worker.consecutive_errors = 0
                worker.total_requests = getattr(worker, "total_requests", 0) + 1
                cooldown = float(getattr(worker, "cooldown_seconds", 0.0) or 0.0)
                if cooldown > 0:
                    until = datetime.now(UTC) + timedelta(seconds=cooldown)
                    worker.cooldown_until = until
                    await self._notify(worker, "cooldown", cooldown_until=until)
                    self._schedule_cooldown(worker, cooldown)
                else:
                    worker.cooldown_until = None
                    await self._notify(worker, "ready")
            else:
                worker.consecutive_errors = getattr(worker, "consecutive_errors", 0) + 1
                current_state = getattr(worker, "state", "ready")
                if current_state == "busy":
                    if worker.consecutive_errors >= 3 or not getattr(worker, "is_alive", lambda: True)():
                        await self._notify(
                            worker,
                            "error",
                            reason=f"consecutive_errors={worker.consecutive_errors}",
                        )
                    else:
                        await self._notify(worker, "ready")
            self._cond.notify_all()

    async def mark_needs_attention(self, worker: Any, reason: str) -> None:
        async with self._cond:
            if self._workers.get(worker.session_id) is not worker:
                return
            await self._notify(worker, "needs_attention", reason=reason)
            self._cond.notify_all()

    async def mark_rate_limited(self, worker: Any, seconds: float = 60.0) -> None:
        async with self._cond:
            if self._workers.get(worker.session_id) is not worker:
                return
            until = datetime.now(UTC) + timedelta(seconds=seconds)
            worker.cooldown_until = until
            await self._notify(worker, "cooldown", reason="rate_limited", cooldown_until=until)
            self._schedule_cooldown(worker, seconds)
            self._cond.notify_all()

    async def update_settings(
        self,
        session_id: str,
        *,
        cooldown_seconds: float | None = None,
        is_enabled: bool | None = None,
        display_name: str | None = None,
    ) -> None:
        worker = self._workers.get(session_id)
        if worker is None:
            return
        if cooldown_seconds is not None:
            worker.cooldown_seconds = float(cooldown_seconds)
        if is_enabled is not None:
            worker.is_enabled = bool(is_enabled)
        if display_name is not None:
            worker.display_name = display_name
        async with self._cond:
            self._cond.notify_all()

    # ------------------------------------------------------------------ health / screenshot
    async def health_check(self, session_id: str) -> HealthResult | None:
        worker = self._workers.get(session_id)
        if worker is None or getattr(worker, "state", "stopped") in ("stopped", "starting"):
            return None
        health = await worker.check_health()
        async with self._cond:
            if self._workers.get(session_id) is not worker:
                return health
            if health.ok:
                if getattr(worker, "state", "ready") in ("needs_attention", "error"):
                    await self._notify(worker, "ready")
            else:
                await self._notify(worker, "needs_attention", reason=health.reason)
            self._cond.notify_all()
        return health

    async def screenshot(self, session_id: str) -> bytes:
        worker = self._workers.get(session_id)
        if worker is None or getattr(worker, "state", "stopped") in ("stopped", "starting"):
            raise SessionUnavailable("not_running", "Session worker is not running.")
        return await worker.screenshot()
