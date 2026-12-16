"""Write side of the live read model.

One :meth:`ReadModelPublisher.tick` makes sure the reference snapshot exists
(rebuilding it from PostgreSQL after Redis data loss), runs the
:class:`~app.services.simulation.TrajectoryEngine`, writes every Redis key the
gateway serves in a single pipeline and finally announces the new generation
on :data:`railtwin_core.redis_keys.TRAJECTORIES_UPDATED_CHANNEL`, so gateways
refresh immediately instead of polling.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from prometheus_client import Counter, Gauge, Histogram

from app.repositories.reference_snapshot import (
    RedisReferenceDataLoader,
    RedisReferenceReader,
)
from railtwin_core import redis_keys
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from redis.asyncio import Redis
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.services.simulation import TrajectoryEngine
    from railtwin_core.contracts import TrainRoute

logger = get_logger(__name__)

TICKS = Counter(
    "railtwin_publisher_ticks_total", "Publisher ticks by outcome.", ["outcome"]
)
TICK_SECONDS = Histogram(
    "railtwin_publisher_tick_seconds",
    "Duration of one publisher tick.",
    buckets=(0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 40),
)
ACTIVE_TRAINS = Gauge(
    "railtwin_publisher_active_trains", "Trajectories in the last generation."
)
LAST_SUCCESS = Gauge(
    "railtwin_publisher_last_success_timestamp_seconds",
    "Unix time of the last published generation.",
)

STOP_SEQUENCE_TTL_SECONDS = 60 * 60
TRAIN_ROUTE_TTL_SECONDS = 60 * 60
TOPOLOGY_TTL_SECONDS = 60 * 60
REBUILD_LOCK_TTL_SECONDS = 300

_RELEASE_LOCK_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""


def _dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), default=str)


@dataclass(frozen=True, slots=True)
class TickResult:
    published: bool
    trajectories: int = 0
    reason: str | None = None


class ReadModelPublisher:
    def __init__(
        self,
        *,
        redis: Redis,
        session_factory: async_sessionmaker[AsyncSession],
        engine: TrajectoryEngine,
        reader: RedisReferenceReader,
        loader_namespace: str,
        loader_batch_size: int,
        lookahead_seconds: int,
    ) -> None:
        self._redis = redis
        self._session_factory = session_factory
        self._engine = engine
        self._reader = reader
        self._loader_namespace = loader_namespace
        self._loader_batch_size = loader_batch_size
        # Keys outlive the lookahead window a little, so a slow tick never
        # leaves the gateway without data, yet stale trains disappear quickly.
        self._trajectory_ttl = lookahead_seconds + 60
        self._static_map_version: str | None = None
        # Route geometry changes rarely; a key is rewritten only when its
        # route differs from the one last written (or Redis lost it).
        self._routes_written: dict[int, tuple[Any, ...]] = {}

    async def tick(self) -> TickResult:
        started = time.perf_counter()
        try:
            result = await self._tick()
        except Exception:
            TICKS.labels("error").inc()
            raise
        finally:
            TICK_SECONDS.observe(time.perf_counter() - started)
        TICKS.labels("published" if result.published else "skipped").inc()
        if result.published:
            ACTIVE_TRAINS.set(result.trajectories)
            LAST_SUCCESS.set(time.time())
        return result

    async def _tick(self) -> TickResult:
        if not await self.ensure_reference_data():
            return TickResult(published=False, reason="reference_data_not_ready")

        topology = await self._reader.get_topology()
        topology_version = topology.get("topology_version")
        version = str(topology_version) if topology_version is not None else None

        snapshot = await self._engine.compute(topology_version=version)
        static_map = await self._static_map_payloads(version)

        pipe = self._redis.pipeline()
        dumps = [t.model_dump(mode="json") for t in snapshot.trajectories]
        pipe.set(redis_keys.TRAJECTORIES_LATEST, _dumps(dumps), ex=self._trajectory_ttl)
        for dump in dumps:
            pipe.set(
                redis_keys.trajectory_key(dump["train_id"]),
                _dumps(dump),
                ex=self._trajectory_ttl,
            )
        for train_id, stops in snapshot.stop_sequences.items():
            pipe.set(
                redis_keys.stop_sequence_key(train_id),
                _dumps([stop.model_dump(mode="json") for stop in stops]),
                ex=STOP_SEQUENCE_TTL_SECONDS,
            )
        route_refreshes = self._queue_routes(pipe, snapshot.routes)
        if topology:
            pipe.set(
                redis_keys.TOPOLOGY_METADATA, _dumps(topology), ex=TOPOLOGY_TTL_SECONDS
            )
        if static_map is not None:
            edges, stations = static_map
            pipe.set(redis_keys.MAP_NETWORK_EDGES, _dumps(edges))
            pipe.set(redis_keys.MAP_STATIONS, _dumps(stations))
        results = await pipe.execute()
        for train_id, index in route_refreshes:
            if not results[index]:  # the key was gone: write it again next tick
                self._routes_written.pop(train_id, None)

        await self._redis.publish(
            redis_keys.TRAJECTORIES_UPDATED_CHANNEL, str(int(time.time() * 1000))
        )
        if static_map is not None:
            self._static_map_version = version
        return TickResult(published=True, trajectories=len(dumps))

    def _queue_routes(
        self, pipe: Any, routes: dict[int, TrainRoute]
    ) -> list[tuple[int, int]]:
        """Queue route writes; return (train_id, pipeline index) of TTL refreshes."""
        refreshes: list[tuple[int, int]] = []
        for train_id, route in routes.items():
            coords = route.route_coords
            signature = (len(coords), coords[0], coords[-1], route.route_length_m)
            key = redis_keys.train_route_key(train_id)
            if self._routes_written.get(train_id) == signature:
                pipe.expire(key, TRAIN_ROUTE_TTL_SECONDS)
                refreshes.append((train_id, len(pipe) - 1))
            else:
                pipe.set(key, route.model_dump_json(), ex=TRAIN_ROUTE_TTL_SECONDS)
                self._routes_written[train_id] = signature
        return refreshes

    async def _static_map_payloads(
        self, topology_version: str | None
    ) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
        """Rebuild the map payloads after a topology change or Redis data loss.

        The in-process version marker alone is not enough: it survives a Redis
        restart while the keys do not.
        """
        if topology_version is None:
            return None
        present = await self._redis.exists(
            redis_keys.MAP_NETWORK_EDGES, redis_keys.MAP_STATIONS
        )
        if topology_version == self._static_map_version and int(present) == 2:
            return None

        edges = await self._reader.get_network_edges()
        tracks = [
            edge
            for edge in edges
            if edge.get("properties", {}).get("edge_kind") == "track"
        ]
        _, total = await self._reader.list_stations(page=1, size=1)
        stations, _ = await self._reader.list_stations(page=1, size=max(total, 1))
        scheduled = await self._reader.get_station_ids_with_schedules()
        return (
            {"type": "FeatureCollection", "features": tracks},
            [
                {**station, "has_schedule": int(station["id"]) in scheduled}
                for station in stations
            ],
        )

    async def ensure_reference_data(self) -> bool:
        """(Re)build the PostgreSQL-backed snapshot when it is missing or stale.

        Missing: Redis is a cache, so a restart or eviction must heal itself
        without an operator. Stale: raildbsetup bumped the reference-data
        generation after re-seeding PostgreSQL. A lock keeps concurrent workers
        from loading the same snapshot twice at the same time.
        """
        if await self._reader.is_current():
            return True

        token = secrets.token_hex(16)
        acquired = await self._redis.set(
            redis_keys.REFERENCE_DATA_REBUILD_LOCK,
            token,
            ex=REBUILD_LOCK_TTL_SECONDS,
            nx=True,
        )
        if not acquired:
            logger.info("reference_data_rebuild_in_progress")
            return False
        try:
            logger.warning("reference_data_rebuilding")
            async with self._session_factory() as session:
                loader = RedisReferenceDataLoader(
                    session,
                    self._redis,
                    namespace=self._loader_namespace,
                    batch_size=self._loader_batch_size,
                )
                metadata = await loader.load()
            self._static_map_version = None
            logger.info("reference_data_rebuilt", **metadata)
            return bool(metadata.get("load_status") == "ready")
        finally:
            await self._redis.eval(
                _RELEASE_LOCK_SCRIPT, 1, redis_keys.REFERENCE_DATA_REBUILD_LOCK, token
            )
