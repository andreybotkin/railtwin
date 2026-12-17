"""Simulation worker: the only writer of live trajectories.

Run with ``python -m app.worker`` (or ``uvicorn app.worker:app``). The process
serves nothing but ``/health``, ``/ready`` and ``/metrics``; its lifespan runs
the publish loop:

1. renew (or try to take) the Redis leader lease;
2. as leader, run one :class:`~app.services.publisher.ReadModelPublisher` tick;
3. sleep until the next interval.

Standby replicas keep polling the lease, so a crashed leader is replaced
within one lease TTL.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import uvicorn
from fastapi import FastAPI
from redis.asyncio import Redis

from app.config import Settings, get_settings
from app.repositories.reference_snapshot import RedisReferenceReader
from app.services.leader import LeaderLease
from app.services.publisher import ReadModelPublisher
from app.services.simulation import EngineOptions, TrajectoryEngine
from railtwin_core import redis_keys
from railtwin_core.db import create_engine, create_session_factory
from railtwin_core.delays import DelayStore, LiveTtsStore
from railtwin_core.formations import FormationStore
from railtwin_core.observability import configure_logging, get_logger
from railtwin_core.observability.health import health_router
from railtwin_core.observability.http import install_observability

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

# Named explicitly: under ``python -m app.worker`` ``__name__`` is "__main__".
logger = get_logger("app.worker")


class PublishLoop:
    """Leader-elected periodic publisher."""

    def __init__(
        self, publisher: ReadModelPublisher, lease: LeaderLease, *, interval: float
    ) -> None:
        self._publisher = publisher
        self._lease = lease
        self._interval = interval
        self._stopping = asyncio.Event()
        self.last_success_monotonic: float | None = None

    @property
    def is_leader(self) -> bool:
        return self._lease.is_leader

    def stop(self) -> None:
        self._stopping.set()

    async def run(self) -> None:
        while not self._stopping.is_set():
            started = time.monotonic()
            try:
                if await self._lease.acquire_or_renew():
                    result = await self._publisher.tick()
                    if result.published:
                        self.last_success_monotonic = time.monotonic()
                    logger.info(
                        "tick_completed",
                        published=result.published,
                        trajectories=result.trajectories,
                        reason=result.reason,
                        duration_ms=round((time.monotonic() - started) * 1000),
                    )
            except Exception:
                logger.exception("tick_failed")
            delay = max(0.0, self._interval - (time.monotonic() - started))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), timeout=delay)
        await self._lease.release()

    def is_fresh(self) -> bool:
        """A leader is healthy while it keeps publishing; a standby always is."""
        if not self.is_leader:
            return True
        if self.last_success_monotonic is None:
            return False
        return time.monotonic() - self.last_success_monotonic < 3 * self._interval


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(
        level=settings.log_level, fmt=settings.log_format, service="simulation-worker"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        db_engine = create_engine(
            str(settings.database_url),
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
        )
        reader = RedisReferenceReader(
            redis, namespace=settings.reference_data_namespace
        )
        engine = TrajectoryEngine(
            reader,
            DelayStore(redis),
            EngineOptions(
                movement_plan_runtime_enabled=settings.movement_plan_runtime_enabled,
                movement_plan_fallback_enabled=settings.movement_plan_fallback_enabled,
                lookahead_seconds=settings.trajectory_lookahead_seconds,
                step_seconds=settings.trajectory_step_seconds,
            ),
            formations=FormationStore(redis),
            live_tts=LiveTtsStore(redis),
        )
        publisher = ReadModelPublisher(
            redis=redis,
            session_factory=create_session_factory(db_engine),
            engine=engine,
            reader=reader,
            loader_namespace=settings.reference_data_namespace,
            loader_batch_size=settings.reference_data_batch_size,
            lookahead_seconds=settings.trajectory_lookahead_seconds,
        )
        lease = LeaderLease(
            redis,
            redis_keys.SIMULATION_WORKER_LEADER_LOCK,
            ttl_seconds=max(
                settings.leader_lock_ttl_seconds, 2 * settings.publish_interval_seconds
            ),
        )
        loop = PublishLoop(publisher, lease, interval=settings.publish_interval_seconds)
        app.state.redis = redis
        app.state.loop = loop
        task = asyncio.create_task(loop.run(), name="publish-loop")
        logger.info(
            "worker_started",
            interval_seconds=settings.publish_interval_seconds,
            movement_plans=settings.movement_plan_runtime_enabled,
        )
        try:
            yield
        finally:
            loop.stop()
            await task
            await redis.aclose()
            await db_engine.dispose()
            logger.info("worker_stopped")

    app = FastAPI(
        title="RailTwin simulation worker",
        version=settings.app_version,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )

    async def redis_ping() -> None:
        await app.state.redis.ping()

    async def publishing() -> None:
        if not app.state.loop.is_fresh():
            raise RuntimeError("no generation published recently")

    app.include_router(health_router(redis_ping, publishing))
    install_observability(app)
    return app


app = create_app()


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        app,
        host="0.0.0.0",  # noqa: S104 - container port
        port=settings.worker_http_port,
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()
