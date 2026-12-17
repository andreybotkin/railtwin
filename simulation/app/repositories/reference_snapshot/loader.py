"""PostgreSQL → Redis: build the reference-data snapshot and switch to it."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from app.domain.geometry.train_route import build_train_route_geometry
from app.repositories.movement_plan import MovementPlanRepository
from app.repositories.network import NetworkRepository
from app.repositories.reference_snapshot.keys import (
    DEFAULT_NAMESPACE,
    LOADING_SLOT_TTL_SECONDS,
    RETIRED_SLOT_TTL_SECONDS,
    SCHEMA_VERSION,
    ReferenceDataKeys,
)
from app.repositories.reference_snapshot.payloads import (
    as_text,
    json_dumps,
    schedule_sort_key,
    serialize_movement_plan,
    serialize_route,
    serialize_schedule,
    serialize_station,
    serialize_train,
    station_search_tokens,
)
from app.repositories.route import RouteGeometry, RouteRepository
from app.repositories.schedule import ScheduleRepository
from app.repositories.station import StationRepository
from app.repositories.train import TrainRepository
from railtwin_core import redis_keys
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from redis.asyncio import Redis
    from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)

_PIPELINE_CHUNK = 5_000
_DELETE_BATCH = 1_000
DEFAULT_BATCH_SIZE = 500


class RedisReferenceDataLoader:
    """Load and refresh reference data from Postgres into Redis."""

    def __init__(
        self,
        session: AsyncSession,
        redis_client: Redis,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        namespace: str = DEFAULT_NAMESPACE,
    ) -> None:
        self._session = session
        self._redis = redis_client
        self._batch_size = batch_size
        self._keys = ReferenceDataKeys(namespace)

    async def load(self) -> dict[str, Any]:
        """Build a complete snapshot in a new slot, then make it the active one.

        The previous snapshot keeps serving readers until the switch, and
        lingers for :data:`RETIRED_SLOT_TTL_SECONDS` after it for requests
        that are still reading it.
        """
        # Read the generation *before* querying PostgreSQL: if raildbsetup
        # bumps it mid-load, the next tick sees a mismatch and reloads again.
        generation = await self._redis.get(redis_keys.REFERENCE_DATA_GENERATION)
        namespace = self._keys.namespace
        await self._drop_abandoned_slots(namespace)
        slot = secrets.token_hex(6)
        self._keys = ReferenceDataKeys(namespace, slot=slot)
        await self._redis.set(
            self._keys.meta,
            json_dumps({"schema_version": SCHEMA_VERSION, "load_status": "loading"}),
            ex=LOADING_SLOT_TTL_SECONDS,
        )

        station_repo = StationRepository(self._session)
        route_repo = RouteRepository(self._session)
        train_repo = TrainRepository(self._session)
        schedule_repo = ScheduleRepository(self._session)
        network_repo = NetworkRepository(self._session)
        movement_plan_repo = MovementPlanRepository(self._session)

        stations: list[dict[str, Any]] = []
        routes: list[dict[str, Any]] = []
        trains: list[dict[str, Any]] = []
        schedules: list[dict[str, Any]] = []
        route_station_distances: dict[int, float | None] = {}
        route_geometry_by_route: dict[int, RouteGeometry] = {}

        offset = 0
        while True:
            station_batch = await station_repo.list_with_location(
                skip=offset, limit=self._batch_size
            )
            if not station_batch:
                break
            stations.extend(serialize_station(station) for station in station_batch)
            if len(station_batch) < self._batch_size:
                break
            offset += self._batch_size

        offset = 0
        while True:
            route_batch = await route_repo.list_with_stations(
                skip=offset, limit=self._batch_size
            )
            if not route_batch:
                break
            batch_geometry = await route_repo.geometry_by_route(
                [route.id for route in route_batch]
            )
            route_geometry_by_route.update(batch_geometry)
            for route in route_batch:
                geometry = batch_geometry.get(route.id)
                route_payload = serialize_route(
                    route, geometry["geojson"] if geometry else None
                )
                routes.append(route_payload)
                for station in route_payload["stations"]:
                    route_station_id = station.get("route_station_id")
                    if route_station_id is not None:
                        route_station_distances[int(route_station_id)] = station.get(
                            "distance_from_start"
                        )
            if len(route_batch) < self._batch_size:
                break
            offset += self._batch_size

        offset = 0
        while True:
            train_batch = await train_repo.list_with_route(
                skip=offset, limit=self._batch_size
            )
            if not train_batch:
                break
            trains.extend(serialize_train(train) for train in train_batch)
            if len(train_batch) < self._batch_size:
                break
            offset += self._batch_size

        offset = 0
        while True:
            schedule_batch = await schedule_repo.list_with_relations(
                skip=offset, limit=self._batch_size
            )
            if not schedule_batch:
                break
            schedules.extend(
                serialize_schedule(
                    schedule,
                    route_station_distances=route_station_distances,
                )
                for schedule in schedule_batch
            )
            if len(schedule_batch) < self._batch_size:
                break
            offset += self._batch_size

        route_edge_sequences = await route_repo.edge_sequences()

        topology = await network_repo.get_topology_metadata()
        network_edges = await network_repo.get_all_edges(include_synthetic=True)
        network_nodes = await network_repo.get_all_nodes()
        adjacency = await network_repo.get_adjacency_list()
        physical_adjacency = await network_repo.get_adjacency_list(
            include_synthetic=False
        )

        schedules_by_train: dict[int, list[dict[str, Any]]] = {}
        schedules_by_station: dict[int, list[dict[str, Any]]] = {}
        for schedule in schedules:
            schedules_by_train.setdefault(int(schedule["train_id"]), []).append(
                schedule
            )
            station_id = schedule.get("station_id")
            if station_id is not None:
                schedules_by_station.setdefault(int(station_id), []).append(schedule)

        for grouped in schedules_by_train.values():
            grouped.sort(key=lambda item: int(item.get("sequence") or 0))
        for grouped in schedules_by_station.values():
            grouped.sort(key=schedule_sort_key)

        train_geometry_by_train = {
            int(train["id"]): build_train_route_geometry(
                schedules_by_train.get(int(train["id"]), []), network_edges
            )
            for train in trains
        }

        pipe = _ChunkedPipeline(self._redis)
        for station in stations:
            station_id = str(station["id"])
            pipe.hset(self._keys.stations_by_id, station_id, json_dumps(station))
            pipe.hset(self._keys.stations_by_code, station["code"], station_id)
            for token in station_search_tokens(station):
                pipe.sadd(self._keys.station_search(token), station_id)

        for route_data in routes:
            route_id = int(route_data["id"])
            pipe.hset(self._keys.routes_by_id, str(route_id), json_dumps(route_data))
            pipe.sadd(self._keys.routes_by_type(route_data["route_type"]), route_id)
            geometry_payload = route_geometry_by_route.get(route_id)
            pipe.set(
                self._keys.route_geometry(route_id), json_dumps(geometry_payload or {})
            )
            pipe.set(
                self._keys.route_edges(route_id),
                json_dumps(route_edge_sequences.get(route_id, [])),
            )

        saved = await train_repo.saved_consists()
        for train in trains:
            if spec := saved.get(train["train_number"]):
                train["saved_consist"] = spec.model_dump(mode="json")
            train_id = str(train["id"])
            pipe.hset(self._keys.trains_by_id, train_id, json_dumps(train))
            pipe.hset(self._keys.trains_by_number, train["train_number"], train_id)
            pipe.sadd(self._keys.trains_by_type(train["train_type"]), train_id)
            if train.get("current_route_id") is not None:
                pipe.sadd(
                    self._keys.trains_by_route(int(train["current_route_id"])), train_id
                )
            pipe.set(
                self._keys.train_geometry(int(train_id)),
                json_dumps(train_geometry_by_train[int(train_id)].to_payload()),
            )

        for schedule in schedules:
            pipe.hset(
                self._keys.schedules_by_id,
                str(schedule["id"]),
                json_dumps(schedule),
            )

        for sched_train_id, grouped in schedules_by_train.items():
            pipe.set(self._keys.schedules_by_train(sched_train_id), json_dumps(grouped))
        for sched_station_id, grouped in schedules_by_station.items():
            pipe.set(
                self._keys.schedules_by_station(sched_station_id), json_dumps(grouped)
            )

        pipe.set(
            self._keys.station_ids, json_dumps([station["id"] for station in stations])
        )
        pipe.set(self._keys.route_ids, json_dumps([route["id"] for route in routes]))
        pipe.set(self._keys.train_ids, json_dumps([train["id"] for train in trains]))
        pipe.set(
            self._keys.schedule_ids,
            json_dumps([schedule["id"] for schedule in schedules]),
        )
        pipe.set(self._keys.network_edges, json_dumps(network_edges))
        pipe.set(self._keys.network_nodes, json_dumps(network_nodes))
        pipe.set(self._keys.topology, json_dumps(topology or {}))
        pipe.set(self._keys.adjacency, json_dumps(adjacency))
        pipe.set(self._keys.physical_adjacency, json_dumps(physical_adjacency))

        # Movement plan snapshot (best usable run per train).
        movement_plan_train_ids: list[int] = []
        try:
            mp_runs = await movement_plan_repo.get_best_runs_for_all_trains()
            for mp_run in mp_runs:
                mp_train_id = int(mp_run.train_id)
                movement_plan_train_ids.append(mp_train_id)
                pipe.set(
                    self._keys.movement_plan_by_train(mp_train_id),
                    json_dumps(serialize_movement_plan(mp_run)),
                )
            pipe.set(
                self._keys.movement_plan_ids,
                json_dumps(movement_plan_train_ids),
            )
        except Exception as exc:
            # Non-fatal: movement plans may not be built yet.
            logger.warning("Could not load movement plans into Redis", error=str(exc))
            movement_plan_train_ids = []

        meta = {
            "schema_version": SCHEMA_VERSION,
            "load_status": "ready",
            "loaded_at": datetime.now(UTC).isoformat(),
            "source_generation": generation,
            "source_topology_version": (topology or {}).get("topology_version"),
            "stations_count": len(stations),
            "routes_count": len(routes),
            "trains_count": len(trains),
            "schedules_count": len(schedules),
            "route_stations_count": sum(len(route["stations"]) for route in routes),
            "movement_plans_count": len(movement_plan_train_ids),
            "valid_train_geometries_count": sum(
                geometry.valid for geometry in train_geometry_by_train.values()
            ),
            "invalid_train_geometries_count": sum(
                not geometry.valid for geometry in train_geometry_by_train.values()
            ),
        }
        pipe.set(self._keys.meta, json_dumps(meta))
        await pipe.execute()
        await self._activate(
            namespace, slot, {n: s.model_dump_json() for n, s in saved.items()}
        )
        logger.info("Reference data loaded into Redis", slot=slot, **meta)
        return meta

    async def _activate(
        self, namespace: str, slot: str, catalog: dict[str, str]
    ) -> None:
        """Point readers at ``slot``; retire the slot they used before."""
        # Expose the catalogue to gateway readers at the same instant as the slot.
        switch = self._redis.pipeline(transaction=True)
        switch.set(ReferenceDataKeys.active_pointer(namespace), slot, get=True)
        switch.delete(redis_keys.FORMATION_CATALOG)
        for number, data in catalog.items():
            switch.hset(redis_keys.FORMATION_CATALOG, number, data)
        previous = (await switch.execute())[0]
        if isinstance(previous, str | bytes):
            retired = ReferenceDataKeys(namespace, slot=as_text(previous))
            await self._expire_matching(f"{retired.ns}:*", RETIRED_SLOT_TTL_SECONDS)
        # The flat pre-slot layout is superseded once a slot is active.
        await self._delete_flat_layout(namespace)

    async def _drop_abandoned_slots(self, namespace: str) -> None:
        """Delete slots of loads that died mid-way.

        A loading slot's meta carries :data:`LOADING_SLOT_TTL_SECONDS`; the
        final meta written on success has none. A slot without meta whose
        keys never got a retirement TTL is therefore an abandoned load,
        while a load still running elsewhere keeps its meta alive.
        """
        active = await self._redis.get(ReferenceDataKeys.active_pointer(namespace))
        prefix = f"{namespace}:data:"
        alive: dict[str, bool] = {}
        doomed: list[Any] = []
        async for key in self._redis.scan_iter(match=f"{prefix}*", count=1000):
            slot = as_text(key)[len(prefix) :].split(":", 1)[0]
            if active is not None and slot == as_text(active):
                continue
            if slot not in alive:
                meta = ReferenceDataKeys(namespace, slot=slot).meta
                alive[slot] = bool(await self._redis.exists(meta))
            if alive[slot] or await self._redis.ttl(key) > 0:
                continue  # a load in progress, or a retired slot on its way out
            doomed.append(key)
            if len(doomed) >= _DELETE_BATCH:
                await self._redis.unlink(*doomed)
                doomed.clear()
        if doomed:
            await self._redis.unlink(*doomed)

    async def _delete_flat_layout(self, namespace: str) -> None:
        slotted = (f"{namespace}:data:", ReferenceDataKeys.active_pointer(namespace))
        doomed: list[Any] = []
        async for key in self._redis.scan_iter(match=f"{namespace}:*", count=1000):
            if as_text(key).startswith(slotted):
                continue
            doomed.append(key)
            if len(doomed) >= _DELETE_BATCH:
                await self._redis.unlink(*doomed)
                doomed.clear()
        if doomed:
            await self._redis.unlink(*doomed)

    async def _expire_matching(self, pattern: str, seconds: int) -> None:
        pipe = _ChunkedPipeline(self._redis)
        async for key in self._redis.scan_iter(match=pattern, count=1000):
            pipe.expire(key, seconds)
        await pipe.execute()


class _ChunkedPipeline:
    """A non-transactional pipeline sent in chunks of ``chunk`` commands.

    One MULTI/EXEC holding the whole snapshot would block Redis for every
    other client while it ran; slot writes need no atomicity, the pointer
    switch provides it.
    """

    def __init__(self, redis_client: Redis, chunk: int = _PIPELINE_CHUNK) -> None:
        self._redis = redis_client
        self._chunk = chunk
        self._pipes: list[Any] = []
        self._queued = chunk  # start a pipeline on the first command

    def __getattr__(self, name: str) -> Any:
        def queue(*args: Any, **kwargs: Any) -> None:
            if self._queued >= self._chunk:
                self._pipes.append(self._redis.pipeline(transaction=False))
                self._queued = 0
            getattr(self._pipes[-1], name)(*args, **kwargs)
            self._queued += 1

        return queue

    async def execute(self) -> None:
        pipes, self._pipes, self._queued = self._pipes, [], self._chunk
        for pipe in pipes:
            await pipe.execute()
