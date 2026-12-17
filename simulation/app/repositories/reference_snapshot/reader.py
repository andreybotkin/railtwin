"""Read the active reference-data snapshot from Redis."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.domain.geometry.train_route import TrainGeometry
from app.repositories.reference_snapshot.keys import (
    DEFAULT_NAMESPACE,
    ReferenceDataKeys,
)
from app.repositories.reference_snapshot.payloads import (
    TOKEN_RE,
    as_text,
    json_loads,
    movement_plan_to_domain,
    normalise_text,
    schedule_sort_key,
    time_from_str,
)
from railtwin_core import redis_keys
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from datetime import time

    from redis.asyncio import Redis

    from app.domain.movement_plan import PlannedTrainRun

logger = get_logger(__name__)


class RedisReferenceReader:
    """Read reference data from Redis."""

    def __init__(
        self,
        redis_client: Redis,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        cache_network: bool = False,
    ) -> None:
        self._redis = redis_client
        self._namespace = namespace
        # A slot never changes once active, so values parsed from it stay
        # valid until the pointer moves. Callers must not mutate them.
        self._cache_network = cache_network
        self._cache_slot: str | None = None
        self._cache: dict[str, Any] = {}

    async def _active_keys(self) -> ReferenceDataKeys:
        """Keys of the snapshot slot the active pointer names right now.

        Without a pointer the snapshot predates slots (or was seeded
        directly by tests) and lives flat under the namespace.
        """
        slot = await self._redis.get(ReferenceDataKeys.active_pointer(self._namespace))
        return ReferenceDataKeys(self._namespace, slot=as_text(slot) if slot else None)

    async def is_ready(self) -> bool:
        meta = await self.get_meta()
        return meta.get("load_status") == "ready"

    async def is_current(self) -> bool:
        """Ready *and* built from the latest raildbsetup generation."""
        meta = await self.get_meta()
        if meta.get("load_status") != "ready":
            return False
        generation = await self._redis.get(redis_keys.REFERENCE_DATA_GENERATION)
        return generation is None or meta.get("source_generation") == generation

    async def get_meta(self) -> dict[str, Any]:
        keys = await self._active_keys()
        return json_loads(await self._redis.get(keys.meta), {})

    async def get_station(self, station_id: int) -> dict[str, Any] | None:
        keys = await self._active_keys()
        raw = await self._redis.hget(keys.stations_by_id, str(station_id))
        return json_loads(raw, None)

    async def get_station_by_code(self, code: str) -> dict[str, Any] | None:
        keys = await self._active_keys()
        station_id = await self._redis.hget(keys.stations_by_code, code)
        if station_id is None:
            return None
        return await self.get_station(int(station_id))

    async def list_stations(
        self, page: int, size: int
    ) -> tuple[list[dict[str, Any]], int]:
        keys = await self._active_keys()
        ids = await self._get_ids(keys.station_ids)
        total = len(ids)
        page_ids = ids[(page - 1) * size : (page - 1) * size + size]
        return await self._get_hash_payloads(keys.stations_by_id, page_ids), total

    async def search_stations(self, query: str, limit: int) -> list[dict[str, Any]]:
        keys = await self._active_keys()
        tokens = list(dict.fromkeys(TOKEN_RE.findall(query.lower())))
        if not tokens:
            return []
        station_ids: set[str] | None = None
        for token in tokens:
            members = {
                member.decode() if isinstance(member, bytes) else str(member)
                for member in await self._redis.smembers(keys.station_search(token))
            }
            station_ids = members if station_ids is None else station_ids & members
        if not station_ids:
            return []
        payloads = await self._get_hash_payloads(
            keys.stations_by_id,
            sorted(int(station_id) for station_id in station_ids),
        )
        normalised_query = normalise_text(query)
        payloads.sort(
            key=lambda payload: (
                0 if payload["code"].lower() == query.lower() else 1,
                (
                    0
                    if normalise_text(payload["name"]).startswith(normalised_query)
                    else 1
                ),
                payload["name"],
            )
        )
        return payloads[:limit]

    async def get_route(self, route_id: int) -> dict[str, Any] | None:
        keys = await self._active_keys()
        raw = await self._redis.hget(keys.routes_by_id, str(route_id))
        return json_loads(raw, None)

    async def list_routes(
        self,
        page: int,
        size: int,
        route_type: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        keys = await self._active_keys()
        if route_type:
            ids = await self._get_set_ids(keys.routes_by_type(route_type))
        else:
            ids = await self._get_ids(keys.route_ids)
        total = len(ids)
        page_ids = ids[(page - 1) * size : (page - 1) * size + size]
        return await self._get_hash_payloads(keys.routes_by_id, page_ids), total

    async def get_train(self, train_id: int) -> dict[str, Any] | None:
        keys = await self._active_keys()
        raw = await self._redis.hget(keys.trains_by_id, str(train_id))
        return json_loads(raw, None)

    async def get_train_by_number(self, train_number: str) -> dict[str, Any] | None:
        keys = await self._active_keys()
        train_id = await self._redis.hget(keys.trains_by_number, train_number)
        if train_id is None:
            return None
        return await self.get_train(int(train_id))

    async def list_trains(
        self,
        page: int,
        size: int,
        train_type: str | None = None,
        route_id: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        keys = await self._active_keys()
        if train_type:
            ids = await self._get_set_ids(keys.trains_by_type(train_type))
        elif route_id is not None:
            ids = await self._get_set_ids(keys.trains_by_route(route_id))
        else:
            ids = await self._get_ids(keys.train_ids)
        total = len(ids)
        page_ids = ids[(page - 1) * size : (page - 1) * size + size]
        return await self._get_hash_payloads(keys.trains_by_id, page_ids), total

    async def list_all_trains(self) -> list[dict[str, Any]]:
        """Every train of the active snapshot, in load order."""
        keys = await self._active_keys()
        ids = await self._get_ids(keys.train_ids)
        return await self._get_hash_payloads(keys.trains_by_id, ids)

    async def get_schedule(self, schedule_id: int) -> dict[str, Any] | None:
        keys = await self._active_keys()
        raw = await self._redis.hget(keys.schedules_by_id, str(schedule_id))
        return json_loads(raw, None)

    async def list_schedules(
        self,
        page: int,
        size: int,
        train_id: int | None = None,
        station_id: int | None = None,
        day_of_week: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        keys = await self._active_keys()
        if train_id is not None:
            payloads: list[dict[str, Any]] = json_loads(
                await self._redis.get(keys.schedules_by_train(train_id)),
                [],
            )
        elif station_id is not None:
            payloads = json_loads(
                await self._redis.get(keys.schedules_by_station(station_id)),
                [],
            )
        else:
            ids = await self._get_ids(keys.schedule_ids)
            payloads = await self._get_hash_payloads(keys.schedules_by_id, ids)
        if day_of_week is not None:
            payloads = [
                payload
                for payload in payloads
                if payload.get("day_of_week") is None
                or day_of_week in payload["day_of_week"]
            ]
        payloads.sort(key=schedule_sort_key)
        total = len(payloads)
        return payloads[(page - 1) * size : (page - 1) * size + size], total

    async def get_train_schedule(
        self,
        train_id: int,
        day_of_week: int | None = None,
    ) -> list[dict[str, Any]]:
        keys = await self._active_keys()
        payloads: list[dict[str, Any]] = json_loads(
            await self._redis.get(keys.schedules_by_train(train_id)), []
        )
        if day_of_week is not None:
            payloads = [
                payload
                for payload in payloads
                if payload.get("day_of_week") is None
                or day_of_week in payload["day_of_week"]
            ]
        payloads.sort(key=lambda item: int(item.get("sequence") or 0))
        return payloads

    async def get_station_schedule(
        self,
        station_id: int,
        day_of_week: int | None = None,
    ) -> list[dict[str, Any]]:
        keys = await self._active_keys()
        payloads: list[dict[str, Any]] = json_loads(
            await self._redis.get(keys.schedules_by_station(station_id)),
            [],
        )
        if day_of_week is not None:
            payloads = [
                payload
                for payload in payloads
                if payload.get("day_of_week") is None
                or day_of_week in payload["day_of_week"]
            ]
        payloads.sort(key=schedule_sort_key)
        return payloads

    async def get_station_ids_with_schedules(self) -> set[int]:
        keys = await self._active_keys()
        ids = await self._get_ids(keys.schedule_ids)
        if not ids:
            return set()
        payloads = await self._get_hash_payloads(keys.schedules_by_id, ids)
        station_ids: set[int] = set()
        for payload in payloads:
            station_id = payload.get("station_id")
            if isinstance(station_id, int):
                station_ids.add(station_id)
        return station_ids

    async def get_upcoming_departures(
        self,
        station_id: int,
        current_time: time,
        day_of_week: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        payloads = await self.get_station_schedule(station_id, day_of_week)
        current_minutes = current_time.hour * 60 + current_time.minute
        result = []
        for payload in payloads:
            departure = time_from_str(payload.get("departure_time"))
            if departure is None:
                continue
            departure_minutes = departure.hour * 60 + departure.minute
            if departure_minutes >= current_minutes:
                result.append(payload)
        return result[:limit]

    async def get_schedules_by_trains(
        self,
        train_ids: list[int],
    ) -> dict[int, list[dict[str, Any]]]:
        keys = await self._active_keys()
        grouped: dict[int, list[dict[str, Any]]] = {}
        if not train_ids:
            return grouped
        pipe = self._redis.pipeline()
        for train_id in train_ids:
            pipe.get(keys.schedules_by_train(train_id))
        raw_payloads = await pipe.execute()
        for train_id, raw in zip(train_ids, raw_payloads, strict=False):
            grouped[train_id] = json_loads(raw, [])
        return grouped

    async def get_train_geometry_bulk(
        self,
        train_ids: list[int],
    ) -> dict[int, TrainGeometry]:
        keys = await self._active_keys()
        if not train_ids:
            return {}
        pipe = self._redis.pipeline()
        for train_id in train_ids:
            pipe.get(keys.train_geometry(train_id))
        raw_payloads = await pipe.execute()
        return {
            train_id: TrainGeometry.from_payload(json_loads(raw, {}))
            for train_id, raw in zip(train_ids, raw_payloads, strict=False)
        }

    async def get_network_edges(self) -> list[dict[str, Any]]:
        keys = await self._active_keys()
        edges: list[dict[str, Any]] = await self._slot_json(
            keys, keys.network_edges, []
        )
        return edges

    async def get_network_nodes(self) -> list[dict[str, Any]]:
        keys = await self._active_keys()
        nodes: list[dict[str, Any]] = await self._slot_json(
            keys, keys.network_nodes, []
        )
        return nodes

    async def get_topology(self) -> dict[str, Any]:
        keys = await self._active_keys()
        topology: dict[str, Any] = await self._slot_json(keys, keys.topology, {})
        return topology

    async def get_adjacency(
        self, *, include_synthetic: bool = True
    ) -> dict[str, list[int]]:
        keys = await self._active_keys()
        key = keys.adjacency if include_synthetic else keys.physical_adjacency
        adjacency: dict[str, list[int]] = await self._slot_json(keys, key, {})
        return adjacency

    async def _slot_json(self, keys: ReferenceDataKeys, key: str, default: Any) -> Any:
        """``key``'s parsed value, cached per slot when ``cache_network`` is on.

        The flat pre-slot layout is rewritten in place, so it is never cached;
        an empty value is not cached either, in case it is still being written.
        """
        if not self._cache_network or keys.slot is None:
            return json_loads(await self._redis.get(key), default)
        if keys.slot != self._cache_slot:
            self._cache_slot, self._cache = keys.slot, {}
        if key not in self._cache:
            raw = await self._redis.get(key)
            if raw is None:
                return default
            self._cache[key] = json_loads(raw, default)
        return self._cache[key]

    async def get_route_edges(self, route_id: int) -> list[dict[str, Any]]:
        keys = await self._active_keys()
        return json_loads(await self._redis.get(keys.route_edges(route_id)), [])

    async def get_all_trains_for_simulation(
        self,
        *,
        skip: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        keys = await self._active_keys()
        ids = await self._get_ids(keys.train_ids)
        return await self._get_hash_payloads(
            keys.trains_by_id,
            ids[skip : skip + limit],
        )

    async def _get_ids(self, key: str) -> list[int]:
        values: list[Any] = json_loads(await self._redis.get(key), [])
        return [int(value) for value in values]

    async def _get_set_ids(self, key: str) -> list[int]:
        members = await self._redis.smembers(key)
        values = [
            int(member.decode() if isinstance(member, bytes) else member)
            for member in members
        ]
        values.sort()
        return values

    async def _get_hash_payloads(
        self, key: str, ids: list[int]
    ) -> list[dict[str, Any]]:
        if not ids:
            return []
        raw_values = await self._redis.hmget(key, [str(item) for item in ids])
        return [json_loads(raw, {}) for raw in raw_values if raw is not None]

    # ------------------------------------------------------------------ #
    # Movement plan reader methods                                         #
    # ------------------------------------------------------------------ #

    async def get_movement_plans_bulk(
        self, train_ids: list[int]
    ) -> dict[int, PlannedTrainRun | None]:
        """Return best :class:`PlannedTrainRun` for each train ID (pipeline, no N+1).

        Values are ``None`` for trains without a usable plan.
        """
        keys = await self._active_keys()
        if not train_ids:
            return {}
        pipe = self._redis.pipeline()
        for train_id in train_ids:
            pipe.get(keys.movement_plan_by_train(train_id))
        raw_values = await pipe.execute()
        result: dict[int, PlannedTrainRun | None] = {}
        for train_id, raw in zip(train_ids, raw_values, strict=False):
            payload: dict[str, Any] | None = json_loads(raw, None)
            result[train_id] = None
            if payload:
                try:
                    result[train_id] = movement_plan_to_domain(payload)
                except KeyError, TypeError, ValueError:
                    logger.warning("movement_plan_payload_invalid", train_id=train_id)
        return result
