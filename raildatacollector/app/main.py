"""RailDataCollector application.

Periodically pulls live train lateness from the SRT Train Tracking System and
publishes it to Redis (``railtwin_core.redis_keys.TRAIN_DELAYS``), where the
simulation worker applies it to every trajectory. The service is internal: it
is not exposed through the ingress.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import APIRouter, BackgroundTasks, FastAPI, Request, status
from pydantic import BaseModel
from redis.asyncio import Redis

from app.collector import DelayCollector, RunStatus
from app.config import Settings, get_settings
from app.formations import collect_formations
from app.live_tts import collect_live_tts
from app.tts import TtsClient
from railtwin_core.delays import DelayStore
from railtwin_core.observability import configure_logging, get_logger
from railtwin_core.observability.health import health_router
from railtwin_core.observability.http import install_observability

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = get_logger(__name__)

JOB_ID = "collect_delays"


class CollectorStatus(BaseModel):
    interval_seconds: int
    running: bool
    next_run_at: datetime | None
    last_run: RunStatus


class TriggerAccepted(BaseModel):
    message: str


def _collector(request: Request) -> DelayCollector:
    collector: DelayCollector = request.app.state.collector
    return collector


api = APIRouter(prefix="/api/v1", tags=["Collector"])


@api.get("/status", response_model=CollectorStatus)
async def get_status(request: Request) -> CollectorStatus:
    scheduler: AsyncIOScheduler = request.app.state.scheduler
    settings: Settings = request.app.state.settings
    job = scheduler.get_job(JOB_ID)
    collector = _collector(request)
    return CollectorStatus(
        interval_seconds=settings.delays_update_interval_seconds,
        running=collector.is_running,
        next_run_at=job.next_run_time if job else None,
        last_run=collector.last_run,
    )


@api.post(
    "/collect/delays",
    response_model=TriggerAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run a delay collection now (operators only, not exposed publicly).",
)
async def trigger_delays(
    request: Request, background_tasks: BackgroundTasks
) -> TriggerAccepted:
    background_tasks.add_task(_collector(request).run)
    return TriggerAccepted(message="Delay collection scheduled")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(
        level=settings.log_level, fmt=settings.log_format, service=settings.service_name
    )
    redis = Redis.from_url(settings.redis_url, decode_responses=True)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        source = TtsClient(settings)

        async def refresh_formations() -> None:
            try:
                await collect_formations(
                    redis,
                    source.runs,
                    settings.effective_consist_token,
                    settings.tts_consist_dir,
                )
            except Exception:
                logger.warning("formation_collection_failed")
            payload = getattr(source, "last_payload", None)
            if payload is not None:
                await collect_live_tts(redis, payload, settings)

        collector = DelayCollector(source, DelayStore(redis), refresh_formations)
        scheduler = AsyncIOScheduler(timezone="UTC")
        scheduler.add_job(
            collector.run,
            IntervalTrigger(seconds=settings.delays_update_interval_seconds),
            id=JOB_ID,
            # First run right after start-up instead of one interval later.
            next_run_time=datetime.now(UTC) + timedelta(seconds=1),
            max_instances=1,
            coalesce=True,
            misfire_grace_time=settings.delays_update_interval_seconds,
        )
        scheduler.start()
        app.state.settings = settings
        app.state.collector = collector
        app.state.scheduler = scheduler
        logger.info(
            "collector_started", interval=settings.delays_update_interval_seconds
        )
        try:
            yield
        finally:
            scheduler.shutdown(wait=False)
            await redis.aclose()

    async def redis_ping() -> None:
        await redis.ping()

    app = FastAPI(
        title="RailTwin Data Collector",
        version="2.0.0",
        description="Collects real-time train delays from the SRT tracking system.",
        lifespan=lifespan,
    )
    install_observability(app)
    app.include_router(health_router(redis_ping))
    app.include_router(api)
    return app


app = create_app()
