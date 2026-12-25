from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.bridge.health_detector import HealthResult
from app.bridge.pool import (
    PoolFull,
    PoolTimeout,
    SessionPoolManager,
    SessionUnavailable,
)


class FakeWorker:
    def __init__(self, row) -> None:
        self.session_id = row.id
        self.slug = row.slug
        self.display_name = row.display_name
        self.cooldown_seconds = row.cooldown_seconds
        self.is_enabled = row.is_enabled
        self.state = "stopped"
        self.status_reason: str | None = None
        self.cooldown_until = None
        self.total_requests = 0
        self.consecutive_errors = 0
        self.started = False
        self.stopped = False
        self.health = HealthResult("ok")

    def is_alive(self) -> bool:
        return self.started and not self.stopped

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def check_health(self) -> HealthResult:
        return self.health

    async def screenshot(self) -> bytes:
        return b"\x89PNG"

    async def generate(self, prompt: str, mode: str, chat_url: str | None = None):
        yield SimpleNamespace(kind="content", text="ok")


def _row(sid: str, cooldown: float = 0.05, is_enabled: bool = True):
    return SimpleNamespace(
        id=sid, slug=sid, display_name=sid, cooldown_seconds=cooldown, is_enabled=is_enabled
    )


def _make_pool(events: list | None = None, **kwargs) -> SessionPoolManager:
    async def on_state(worker, status, reason, cooldown_until) -> None:
        if events is not None:
            events.append((worker.session_id, status, reason))

    return SessionPoolManager(
        worker_factory=FakeWorker,
        on_state_change=on_state,
        queue_timeout_seconds=kwargs.pop("queue_timeout_seconds", 2.0),
        max_queue_size=kwargs.pop("max_queue_size", 10),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_acquire_release_with_cooldown_and_queue_order() -> None:
    events: list = []
    pool = _make_pool(events)
    row = _row("s1", cooldown=0.08)
    await pool.start_session(row)

    first = await pool.acquire()
    assert first.worker.session_id == "s1"
    assert first.queue_wait_ms == 0
    assert pool.queue_size == 0

    order: list[str] = []

    async def waiter(name: str) -> None:
        acquired = await pool.acquire()
        order.append(name)
        await pool.release(acquired.worker, ok=True)

    task_a = asyncio.create_task(waiter("a"))
    await asyncio.sleep(0.02)
    task_b = asyncio.create_task(waiter("b"))
    await asyncio.sleep(0.05)
    assert not task_a.done() and not task_b.done()
    assert pool.queue_size == 2

    await pool.release(first.worker, ok=True)
    assert pool.get_worker("s1").state == "cooldown"

    await asyncio.wait_for(asyncio.gather(task_a, task_b), timeout=2.0)
    assert order == ["a", "b"]
    assert pool.get_worker("s1").total_requests == 3
    assert any(status == "cooldown" for _, status, _ in events)
    await pool.shutdown()


@pytest.mark.asyncio
async def test_queue_timeout() -> None:
    pool = _make_pool(queue_timeout_seconds=0.1)
    await pool.start_session(_row("s1", cooldown=0.5))
    acquired = await pool.acquire()
    with pytest.raises(PoolTimeout):
        await pool.acquire()
    assert pool.queue_size == 0
    await pool.release(acquired.worker, ok=False)
    await pool.shutdown()


@pytest.mark.asyncio
async def test_queue_full() -> None:
    pool = _make_pool(max_queue_size=1, queue_timeout_seconds=1.0)
    await pool.start_session(_row("s1", cooldown=0.1))
    acquired = await pool.acquire()

    waiter = asyncio.create_task(pool.acquire())
    await asyncio.sleep(0.03)
    assert pool.queue_size == 1
    with pytest.raises(PoolFull):
        await pool.acquire()

    await pool.release(acquired.worker, ok=True)
    second = await asyncio.wait_for(waiter, timeout=1.0)
    await pool.release(second.worker, ok=False)
    await pool.shutdown()


@pytest.mark.asyncio
async def test_unavailable_when_needs_attention() -> None:
    pool = _make_pool()
    worker = await pool.start_session(_row("s1"))
    worker.health = HealthResult("challenge_detected", "challenge_detected")
    await pool.mark_needs_attention(worker, "challenge_detected")
    assert worker.state == "needs_attention"
    with pytest.raises(SessionUnavailable) as info:
        await pool.acquire()
    assert info.value.reason == "challenge_detected"
    await pool.shutdown()


@pytest.mark.asyncio
async def test_no_sessions_unavailable() -> None:
    pool = _make_pool()
    with pytest.raises(SessionUnavailable) as info:
        await pool.acquire()
    assert info.value.reason == "no_sessions"
    await pool.shutdown()


@pytest.mark.asyncio
async def test_rate_limiter_minute_hour_day_windows() -> None:
    from app.core.rate_limiter import RateLimiter

    limiter = RateLimiter(redis_url="")
    for _ in range(2):
        assert (await limiter.check("k", rpm_limit=10, rpd_limit=10, rph_limit=2)).allowed
    hour_blocked = await limiter.check("k", rpm_limit=10, rpd_limit=10, rph_limit=2)
    assert hour_blocked.allowed is False
    assert hour_blocked.reason == "rph"
    assert hour_blocked.retry_after >= 1

    limiter.reset()
    assert (await limiter.check("d", rpm_limit=10, rph_limit=10, rpd_limit=1)).allowed
    day_blocked = await limiter.check("d", rpm_limit=10, rph_limit=10, rpd_limit=1)
    assert day_blocked.allowed is False
    assert day_blocked.reason == "rpd"
    limiter.reset()


@pytest.mark.asyncio
async def test_rate_limited_marks_cooldown() -> None:
    pool = _make_pool()
    worker = await pool.start_session(_row("s1"))
    acquired = await pool.acquire()
    await pool.mark_rate_limited(worker, seconds=0.1)
    await pool.release(acquired.worker, ok=False)
    assert worker.state == "cooldown"
    assert worker.status_reason == "rate_limited"
    with pytest.raises(PoolTimeout):
        await pool.acquire(timeout=0.03)
    second = await pool.acquire(timeout=1.0)
    assert second.worker is worker
    await pool.release(worker, ok=False)
    await pool.shutdown()
