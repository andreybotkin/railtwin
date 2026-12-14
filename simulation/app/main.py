"""Simulation query API.

Read-only HTTP API over the reference data (stations, routes, trains,
timetables, network) served from the Redis read model, plus movement-plan
diagnostics served from PostgreSQL. It is internal: browsers reach it only
through the gateway's allow-listed proxy.

Live trajectories are not computed here. They are published by the worker
process (:mod:`app.worker`) and streamed to browsers by the gateway.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.api.v1.router import api_router
from app.config import Settings, get_settings
from app.repositories.reference_snapshot import RedisReferenceReader
from railtwin_core.db import create_engine, create_session_factory
from railtwin_core.observability import configure_logging, get_logger
from railtwin_core.observability.health import health_router
from railtwin_core.observability.http import install_observability

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = get_logger(__name__)

API_PREFIX = "/api/v1"

DESCRIPTION = """
Reference data of the Thailand railway digital twin.

* **Stations**, **routes**, **trains** and **schedules** — timetable data
  loaded by `raildbsetup` and served from the Redis read model.
* **Network** — the railway topology graph as GeoJSON.
* **Movement plans** — diagnostics of the precomputed train movements.
"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(
        level=settings.log_level, fmt=settings.log_format, service="simulation-api"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        redis = Redis.from_url(settings.redis_url, decode_responses=True)
        engine = create_engine(
            str(settings.database_url),
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
        )
        app.state.settings = settings
        app.state.redis = redis
        app.state.reader = RedisReferenceReader(
            redis, namespace=settings.reference_data_namespace, cache_network=True
        )
        app.state.session_factory = create_session_factory(engine)
        logger.info("api_started", version=settings.app_version)
        try:
            yield
        finally:
            await redis.aclose()
            await engine.dispose()

    app = FastAPI(
        title="RailTwin simulation API",
        description=DESCRIPTION,
        version=settings.app_version,
        lifespan=lifespan,
    )

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        # Log the details, never return them: exception text can leak internals.
        logger.error("unhandled_exception", path=request.url.path, exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error"},
        )

    async def redis_ping() -> None:
        await app.state.redis.ping()

    async def reference_data_loaded() -> None:
        if not await app.state.reader.is_ready():
            raise RuntimeError("reference data is not loaded into Redis yet")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET"],
        allow_headers=["*"],
    )
    install_observability(app)
    app.include_router(health_router(redis_ping, reference_data_loaded))
    app.include_router(api_router, prefix=API_PREFIX)
    return app


app = create_app()
