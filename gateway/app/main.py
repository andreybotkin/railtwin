"""Public edge gateway for the Thailand Railway Digital Twin.

Responsibilities (see ``docs/architecture.md``):

* serve live trajectories and stop sequences straight from the Redis read
  model, with viewport filtering;
* stream trajectory updates over WebSocket with a single shared reader per
  process (:mod:`app.broadcaster`);
* serve the static map snapshot with ``ETag`` / ``304`` support;
* forward an allowlist of read-only reference-data endpoints to the
  simulation query API;
* enforce CORS, security headers, gzip and per-client rate limits.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated

import httpx2
from fastapi import (
    APIRouter,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from redis.asyncio import Redis

from app.broadcaster import TrajectoryBroadcaster
from app.config import Settings, get_settings
from app.proxy import proxy_get
from app.rate_limit import RateLimitMiddleware, TokenBucketLimiter
from app.read_model import ReadModel
from app.streams import (
    CLOSE_POLICY_VIOLATION,
    CLOSE_TRY_AGAIN_LATER,
    TrajectorySession,
)
from app.viewport import BBox, ViewportFilter
from railtwin_core.contracts import (
    ConsistSpec,
    MapSnapshot,
    StopSequenceItem,
    TopologyMetadata,
    TrainRoute,
    Trajectory,
)
from railtwin_core.observability import configure_logging, get_logger
from railtwin_core.observability.health import health_router
from railtwin_core.observability.http import install_observability

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = get_logger(__name__)

JSON = "application/json"


@dataclass(slots=True)
class MapCache:
    """The serialized map snapshot, rebuilt only when the topology changes."""

    topology_version: str | None = None
    body: bytes = b""
    etag: str = ""


class SecurityHeadersMiddleware:
    _HEADERS = (
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"permissions-policy", b"geolocation=(), microphone=(), camera=()"),
        (b"cross-origin-resource-policy", b"cross-origin"),
    )

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                names = {name for name, _ in headers}
                headers.extend(h for h in self._HEADERS if h[0] not in names)
                if b"cache-control" not in names:
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _state(request: Request | WebSocket) -> GatewayState:
    state: GatewayState = request.app.state.gateway
    return state


@dataclass(slots=True)
class GatewayState:
    settings: Settings
    read_model: ReadModel
    broadcaster: TrajectoryBroadcaster
    upstream: httpx2.AsyncClient
    viewport: ViewportFilter
    map_cache: MapCache
    open_sessions: int = 0
    sessions_by_client: Counter[str] = field(default_factory=Counter)


api = APIRouter(prefix="/api/v1")


@api.get("/system/topology", response_model=TopologyMetadata, tags=["Map"])
async def get_topology(request: Request) -> Response:
    raw = await _state(request).read_model.topology_raw()
    if raw is None:
        raise HTTPException(404, "Topology metadata not found")
    return Response(raw, media_type=JSON)


@api.get(
    "/map/topology",
    tags=["Map"],
    summary="Stations, track network and topology summary in one cacheable payload",
    responses={200: {"model": MapSnapshot}, 304: {"description": "Not modified"}},
)
async def get_map_snapshot(request: Request) -> Response:
    state = _state(request)
    topology = await state.read_model.topology()
    version = topology.topology_version if topology else None
    cache = state.map_cache
    if version is None or version != cache.topology_version:
        stations, edges = await state.read_model.map_payloads()
        # Assemble the snapshot from pre-serialized JSON fragments: the payloads
        # were validated by the producer and can be large.
        cache.body = b"".join(
            (
                b'{"topology":',
                topology.model_dump_json().encode() if topology else b"null",
                b',"stations":',
                stations or b"[]",
                b',"network_edges":',
                edges or b'{"type":"FeatureCollection","features":[]}',
                b"}",
            )
        )
        cache.etag = f'W/"{hashlib.sha256(cache.body).hexdigest()[:20]}"'
        cache.topology_version = version

    headers = {
        "ETag": cache.etag,
        "Cache-Control": "public, max-age=300, stale-while-revalidate=86400",
        "Vary": "Accept-Encoding",
    }
    if request.headers.get("if-none-match") == cache.etag:
        return Response(status_code=304, headers=headers)
    return Response(cache.body, media_type=JSON, headers=headers)


@api.get(
    "/formations/{number}",
    tags=["Trains"],
    responses={200: {"model": ConsistSpec}, 404: {"description": "No saved formation"}},
)
async def saved_formation(request: Request, number: int) -> Response:
    """Saved TTS report by public number, including trains outside the viewport."""
    raw = await _state(request).read_model.saved_consist(str(number))
    if raw is None:
        raise HTTPException(404, "No saved formation")
    return Response(
        raw, media_type=JSON, headers={"Cache-Control": "public, max-age=300"}
    )


@api.get(
    "/trains/trajectories",
    tags=["Trains"],
    summary="Active trajectories, optionally limited to a viewport",
    responses={200: {"model": list[Trajectory]}},
)
async def list_trajectories(
    request: Request,
    bbox: Annotated[
        str | None,
        Query(description="minLon,minLat,maxLon,maxLat", examples=["98,6,106,20"]),
    ] = None,
) -> Response:
    state = _state(request)
    parsed = BBox.parse(bbox) if bbox is not None else None
    if bbox is not None and parsed is None:
        raise HTTPException(400, "bbox must be minLon,minLat,maxLon,maxLat")
    generation = state.broadcaster.current
    selected = state.viewport.select(generation.heads, parsed)
    body = generation.array(selected)
    return Response(
        body, media_type=JSON, headers={"X-Trajectory-Count": str(len(selected))}
    )


@api.get(
    "/trains/{train_id}/trajectory",
    tags=["Trains"],
    responses={200: {"model": Trajectory}, 404: {"description": "Train not active"}},
)
async def get_trajectory(request: Request, train_id: int) -> Response:
    raw = await _state(request).read_model.trajectory(train_id)
    if raw is None:
        raise HTTPException(404, f"Train {train_id} is not active")
    return Response(raw, media_type=JSON)


@api.get(
    "/trains/{train_id}/route",
    tags=["Trains"],
    summary="The whole route polyline of an active train",
    description=(
        "Trajectories carry only the stretch of route around their train; "
        "fetch this to draw the whole route of a selected train."
    ),
    responses={200: {"model": TrainRoute}, 404: {"description": "Train not active"}},
)
async def get_train_route(request: Request, train_id: int) -> Response:
    raw = await _state(request).read_model.train_route(train_id)
    if raw is None:
        raise HTTPException(404, f"Route of train {train_id} not found")
    return Response(
        raw, media_type=JSON, headers={"Cache-Control": "public, max-age=300"}
    )


@api.get(
    "/trains/{train_id}/stopsequence",
    tags=["Trains"],
    responses={
        200: {"model": list[StopSequenceItem]},
        404: {"description": "Train not active"},
    },
)
async def get_stop_sequence(request: Request, train_id: int) -> Response:
    raw = await _state(request).read_model.stop_sequence(train_id)
    if raw is None:
        raise HTTPException(404, f"Stop sequence for train {train_id} not found")
    return Response(raw, media_type=JSON)


@api.get(
    "/{path:path}",
    tags=["Reference data"],
    summary=(
        "Read-only reference data "
        "(stations, routes, trains, schedules, timetables, network)"
    ),
)
async def proxy_reference_data(request: Request, path: str) -> Response:
    return await proxy_get(_state(request).upstream, path, request)


async def trajectory_stream(websocket: WebSocket) -> None:
    state = _state(websocket)
    raw_bbox = websocket.query_params.get("bbox")
    bbox = BBox.parse(raw_bbox) if raw_bbox is not None else None
    await websocket.accept()
    if raw_bbox is not None and bbox is None:
        await websocket.close(CLOSE_POLICY_VIOLATION, "Invalid bbox")
        return
    if state.open_sessions >= state.settings.ws_max_connections:
        await websocket.close(CLOSE_TRY_AGAIN_LATER, "Too many connections")
        return
    client = websocket.client.host if websocket.client else "unknown"
    if state.sessions_by_client[client] >= state.settings.ws_max_connections_per_client:
        await websocket.close(CLOSE_TRY_AGAIN_LATER, "Too many connections from client")
        return
    state.open_sessions += 1
    state.sessions_by_client[client] += 1
    try:
        await TrajectorySession(
            websocket,
            state.broadcaster,
            state.viewport,
            bbox=bbox,
            keepalive_interval=state.settings.ws_keepalive_interval_seconds,
            min_snapshot_interval=state.settings.ws_min_snapshot_interval_seconds,
            send_timeout=state.settings.ws_send_timeout_seconds,
        ).run()
    finally:
        state.open_sessions -= 1
        state.sessions_by_client[client] -= 1
        if state.sessions_by_client[client] <= 0:
            del state.sessions_by_client[client]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(
        level=settings.log_level, fmt=settings.log_format, service=settings.service_name
    )
    redis = Redis.from_url(settings.redis_url, decode_responses=False)
    read_model = ReadModel(redis)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        broadcaster = TrajectoryBroadcaster(
            redis,
            read_model,
            refresh_interval=settings.trajectory_refresh_interval_seconds,
        )
        upstream = httpx2.AsyncClient(
            base_url=settings.simulation_url,
            timeout=settings.upstream_timeout_seconds,
            limits=httpx2.Limits(max_connections=100, max_keepalive_connections=20),
        )
        app.state.gateway = GatewayState(
            settings=settings,
            read_model=read_model,
            broadcaster=broadcaster,
            upstream=upstream,
            viewport=ViewportFilter(
                settings.viewport_buffer_ratio, settings.viewport_min_buffer_degrees
            ),
            map_cache=MapCache(),
        )
        await broadcaster.start()
        try:
            yield
        finally:
            await broadcaster.stop()
            await upstream.aclose()
            await redis.aclose()

    async def redis_ping() -> None:
        await redis.ping()

    async def topology_published() -> None:
        if await read_model.topology_raw() is None:
            raise RuntimeError("topology metadata is not published yet")

    app = FastAPI(
        title="RailTwin Gateway",
        version="2.0.0",
        description=(
            "Public read-only API of the Thailand Railway Digital Twin. "
            "Live updates are streamed over `WS /ws/trajectory` "
            "(see docs/api/asyncapi.yaml)."
        ),
        lifespan=lifespan,
    )
    # Middleware runs outermost-last-added: observability wraps everything.
    app.add_middleware(GZipMiddleware, minimum_size=settings.gzip_minimum_size)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        limiter=TokenBucketLimiter(
            per_minute=settings.rate_limit_per_minute, burst=settings.rate_limit_burst
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "HEAD", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["ETag", "X-Trajectory-Count", "X-Request-ID"],
    )
    install_observability(app)
    app.include_router(health_router(redis_ping, topology_published))
    app.include_router(api)
    app.add_api_websocket_route("/ws/trajectory", trajectory_stream)
    return app


app = create_app()
