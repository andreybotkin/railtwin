"""The worker's publish loop and its HTTP surface (health, readiness)."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import pytest
from fakeredis import FakeAsyncRedis
from fastapi.testclient import TestClient

from app import worker
from app.config import Settings
from app.services.publisher import TickResult
from app.worker import PublishLoop, create_app

if TYPE_CHECKING:
    from collections.abc import Callable

INTERVAL = 0.01


class FakeLease:
    """Leadership scripted per call; the last answer repeats."""

    def __init__(self, *answers: bool) -> None:
        self._answers = list(answers)
        self.is_leader = False
        self.released = False

    async def acquire_or_renew(self) -> bool:
        self.is_leader = (
            self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        )
        return self.is_leader

    async def release(self) -> None:
        self.released = True
        self.is_leader = False


class FakePublisher:
    def __init__(self, *results: TickResult | Exception) -> None:
        self._results = list(results)
        self.ticks = 0

    async def tick(self) -> TickResult:
        self.ticks += 1
        result = self._results.pop(0) if len(self._results) > 1 else self._results[0]
        if isinstance(result, Exception):
            raise result
        return result


def _loop(publisher: FakePublisher, lease: FakeLease) -> PublishLoop:
    return PublishLoop(publisher, lease, interval=INTERVAL)  # type: ignore[arg-type]


async def _run_until(loop: PublishLoop, done: Callable[[], bool]) -> None:
    task = asyncio.create_task(loop.run())
    try:
        async with asyncio.timeout(2):
            # Polls the fakes' state; there is no event to wait on.
            while not done():  # noqa: ASYNC110
                await asyncio.sleep(INTERVAL / 2)
    finally:
        loop.stop()
        await task


async def test_standby_never_publishes_and_counts_as_healthy() -> None:
    lease = FakeLease(False)
    publisher = FakePublisher(TickResult(published=True))
    loop = _loop(publisher, lease)
    calls = 0

    def polled_a_few_times() -> bool:
        nonlocal calls
        calls += 1
        return calls > 5

    await _run_until(loop, polled_a_few_times)
    assert publisher.ticks == 0
    assert loop.is_fresh()


async def test_leader_publishes_and_releases_the_lease_on_stop() -> None:
    lease = FakeLease(True)
    publisher = FakePublisher(TickResult(published=True, trajectories=3))
    loop = _loop(publisher, lease)

    await _run_until(loop, lambda: publisher.ticks >= 2)
    assert loop.last_success_monotonic is not None
    assert lease.released


async def test_a_failing_tick_does_not_stop_the_loop() -> None:
    lease = FakeLease(True)
    publisher = FakePublisher(
        RuntimeError("redis went away"), TickResult(published=True)
    )
    loop = _loop(publisher, lease)

    await _run_until(loop, lambda: loop.last_success_monotonic is not None)
    assert publisher.ticks >= 2


async def test_a_tick_that_publishes_nothing_does_not_refresh() -> None:
    lease = FakeLease(True)
    publisher = FakePublisher(TickResult(published=False, reason="no_reference"))
    loop = _loop(publisher, lease)

    await _run_until(loop, lambda: publisher.ticks >= 2)
    assert loop.last_success_monotonic is None


async def test_freshness_expires_after_three_intervals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lease = FakeLease(True)
    lease.is_leader = True
    loop = _loop(FakePublisher(TickResult(published=True)), lease)
    now = 1000.0
    monkeypatch.setattr(worker.time, "monotonic", lambda: now)
    assert not loop.is_fresh()  # a leader that never published is not ready
    loop.last_success_monotonic = now - 2 * INTERVAL
    assert loop.is_fresh()
    loop.last_success_monotonic = now - 4 * INTERVAL
    assert not loop.is_fresh()


def test_worker_app_serves_health_and_reports_a_stalled_leader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = FakeAsyncRedis(decode_responses=True)
    monkeypatch.setattr(worker.Redis, "from_url", lambda *_a, **_k: redis)

    async def failing_tick(self: Any) -> TickResult:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(worker.ReadModelPublisher, "tick", failing_tick)
    settings = Settings(
        database_url="postgresql+asyncpg://u:p@127.0.0.1:1/none",  # type: ignore[arg-type]
        redis_url="redis://unused",
    )

    with TestClient(create_app(settings)) as client:
        assert client.get("/health").json() == {"status": "ok", "detail": None}
        # The worker took the lease but has not published: not ready.
        ready = client.get("/ready")
        assert ready.status_code == 503
        assert ready.json()["detail"] == "publishing"
        metrics = client.get("/metrics")
        assert metrics.status_code == 200
