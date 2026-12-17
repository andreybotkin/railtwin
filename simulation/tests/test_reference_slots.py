"""The reference snapshot is swapped atomically: readers never see it empty."""

from __future__ import annotations

from typing import Any, ClassVar

import pytest
from fakeredis import FakeAsyncRedis

from app.repositories.reference_snapshot import (
    LOADING_SLOT_TTL_SECONDS,
    RETIRED_SLOT_TTL_SECONDS,
    RedisReferenceDataLoader,
    RedisReferenceReader,
    ReferenceDataKeys,
)
from app.repositories.reference_snapshot import loader as reference_loader

NAMESPACE = "test:ref"


class _FakeRepo:
    """Every repository the loader uses, serving one station and nothing else."""

    stations: ClassVar[list[dict[str, Any]]] = []
    fail_on_stations: ClassVar[bool] = False

    def __init__(self, _session: object) -> None:
        pass

    async def list_with_location(self, *, skip: int, limit: int) -> list[Any]:
        if self.fail_on_stations:
            raise RuntimeError("database went away")
        return self.stations if skip == 0 else []

    async def list_with_stations(self, **_: Any) -> list[Any]:
        return []

    async def saved_consists(self) -> dict[str, Any]:
        return {}

    async def list_with_route(self, **_: Any) -> list[Any]:
        return []

    async def list_with_relations(self, **_: Any) -> list[Any]:
        return []

    async def edge_sequences(self) -> dict[int, Any]:
        return {}

    async def get_topology_metadata(self) -> dict[str, Any]:
        return {}

    async def get_all_edges(self, **_: Any) -> list[Any]:
        return []

    async def get_all_nodes(self) -> list[Any]:
        return []

    async def get_adjacency_list(self, **_: Any) -> dict[str, Any]:
        return {}

    async def get_best_runs_for_all_trains(self) -> list[Any]:
        return []


@pytest.fixture
def redis() -> FakeAsyncRedis:
    return FakeAsyncRedis(decode_responses=True)


@pytest.fixture(autouse=True)
def fake_repositories(monkeypatch: pytest.MonkeyPatch) -> type[_FakeRepo]:
    for name in (
        "StationRepository",
        "RouteRepository",
        "TrainRepository",
        "ScheduleRepository",
        "NetworkRepository",
        "MovementPlanRepository",
    ):
        monkeypatch.setattr(reference_loader, name, _FakeRepo)
    monkeypatch.setattr(reference_loader, "serialize_station", lambda station: station)
    monkeypatch.setattr(_FakeRepo, "stations", [_station(1, "OLD")])
    monkeypatch.setattr(_FakeRepo, "fail_on_stations", False)
    return _FakeRepo


def _station(station_id: int, code: str) -> dict[str, Any]:
    return {"id": station_id, "code": code, "name": f"Station {code}"}


def _loader(redis: FakeAsyncRedis) -> RedisReferenceDataLoader:
    return RedisReferenceDataLoader(None, redis, namespace=NAMESPACE)  # type: ignore[arg-type]


async def _slot_keys(redis: FakeAsyncRedis, slot: str) -> list[str]:
    return [key async for key in redis.scan_iter(match=f"{NAMESPACE}:data:{slot}:*")]


async def test_reload_switches_the_active_slot_and_retires_the_old_one(
    redis: FakeAsyncRedis, fake_repositories: type[_FakeRepo]
) -> None:
    reader = RedisReferenceReader(redis, namespace=NAMESPACE)
    await _loader(redis).load()
    first = await redis.get(ReferenceDataKeys.active_pointer(NAMESPACE))
    assert (await reader.get_station_by_code("OLD") or {})["id"] == 1

    fake_repositories.stations = [_station(2, "NEW")]
    await _loader(redis).load()

    second = await redis.get(ReferenceDataKeys.active_pointer(NAMESPACE))
    assert second != first
    assert await reader.get_station_by_code("OLD") is None
    assert (await reader.get_station_by_code("NEW") or {})["id"] == 2
    assert await reader.is_ready()
    # The old slot lingers briefly for requests that are still reading it.
    old_keys = await _slot_keys(redis, first)
    assert old_keys
    for key in old_keys:
        assert 0 < await redis.ttl(key) <= RETIRED_SLOT_TTL_SECONDS
    for key in await _slot_keys(redis, second):
        assert await redis.ttl(key) == -1


async def test_a_failed_load_leaves_the_previous_snapshot_serving(
    redis: FakeAsyncRedis, fake_repositories: type[_FakeRepo]
) -> None:
    reader = RedisReferenceReader(redis, namespace=NAMESPACE)
    await _loader(redis).load()

    fake_repositories.fail_on_stations = True
    with pytest.raises(RuntimeError):
        await _loader(redis).load()

    assert await reader.is_ready()
    assert (await reader.get_station_by_code("OLD") or {})["id"] == 1


async def test_readers_keep_the_old_snapshot_while_a_load_is_running(
    redis: FakeAsyncRedis,
    fake_repositories: type[_FakeRepo],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = RedisReferenceReader(redis, namespace=NAMESPACE)
    await _loader(redis).load()
    seen: list[dict[str, Any] | None] = []
    original = _FakeRepo.list_with_location

    async def observe(self: _FakeRepo, *, skip: int, limit: int) -> list[Any]:
        seen.append(await reader.get_station_by_code("OLD"))
        seen.append({"ready": await reader.is_ready()})
        return await original(self, skip=skip, limit=limit)

    monkeypatch.setattr(_FakeRepo, "list_with_location", observe)
    fake_repositories.stations = [_station(2, "NEW")]
    await _loader(redis).load()

    assert seen[0] is not None and seen[0]["id"] == 1
    assert seen[1] == {"ready": True}


async def test_the_loading_slot_expires_if_the_load_dies(
    redis: FakeAsyncRedis,
    fake_repositories: type[_FakeRepo],
) -> None:
    fake_repositories.fail_on_stations = True
    with pytest.raises(RuntimeError):
        await _loader(redis).load()

    metas = [key async for key in redis.scan_iter(match=f"{NAMESPACE}:data:*:meta")]
    assert len(metas) == 1
    assert 0 < await redis.ttl(metas[0]) <= LOADING_SLOT_TTL_SECONDS


async def test_abandoned_slots_are_dropped_but_running_loads_are_kept(
    redis: FakeAsyncRedis,
) -> None:
    abandoned = ReferenceDataKeys(NAMESPACE, slot="dead")
    running = ReferenceDataKeys(NAMESPACE, slot="busy")
    await redis.set(abandoned.station_ids, "[]")  # its meta already expired
    await redis.set(running.meta, "{}", ex=LOADING_SLOT_TTL_SECONDS)
    await redis.set(running.station_ids, "[]")

    await _loader(redis).load()

    assert await _slot_keys(redis, "dead") == []
    assert sorted(await _slot_keys(redis, "busy")) == sorted(
        [running.meta, running.station_ids]
    )


async def test_flat_snapshot_is_read_until_the_first_slot_replaces_it(
    redis: FakeAsyncRedis,
) -> None:
    flat = ReferenceDataKeys(NAMESPACE)
    await redis.set(flat.meta, '{"load_status": "ready"}')
    await redis.hset(flat.stations_by_id, "9", '{"id": 9, "code": "FLAT"}')
    await redis.hset(flat.stations_by_code, "FLAT", "9")
    reader = RedisReferenceReader(redis, namespace=NAMESPACE)
    assert (await reader.get_station_by_code("FLAT") or {})["id"] == 9

    await _loader(redis).load()

    assert await reader.get_station_by_code("FLAT") is None
    assert await redis.exists(flat.meta, flat.stations_by_id) == 0
    assert (await reader.get_station_by_code("OLD") or {})["id"] == 1


async def test_writes_are_sent_in_chunks(redis: FakeAsyncRedis) -> None:
    pipe = reference_loader._ChunkedPipeline(redis, chunk=2)
    for index in range(5):
        pipe.set(f"{NAMESPACE}:chunk:{index}", index)
    assert len(pipe._pipes) == 3
    await pipe.execute()
    assert await redis.get(f"{NAMESPACE}:chunk:4") == "4"
    assert pipe._pipes == []


async def test_network_is_parsed_once_per_slot(
    redis: FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_FakeRepo, "get_all_edges", _edges_returning([{"id": 1}]))
    await _loader(redis).load()
    reader = RedisReferenceReader(redis, namespace=NAMESPACE, cache_network=True)

    first = await reader.get_network_edges()
    assert first == [{"id": 1}]
    assert await reader.get_network_edges() is first

    monkeypatch.setattr(_FakeRepo, "get_all_edges", _edges_returning([{"id": 2}]))
    await _loader(redis).load()

    assert await reader.get_network_edges() == [{"id": 2}]


async def test_the_flat_layout_is_never_cached(redis: FakeAsyncRedis) -> None:
    flat = ReferenceDataKeys(NAMESPACE)
    reader = RedisReferenceReader(redis, namespace=NAMESPACE, cache_network=True)
    await redis.set(flat.network_edges, '[{"id": 1}]')
    assert await reader.get_network_edges() == [{"id": 1}]
    await redis.set(flat.network_edges, '[{"id": 2}]')
    assert await reader.get_network_edges() == [{"id": 2}]


def _edges_returning(edges: list[dict[str, Any]]) -> Any:
    async def get_all_edges(self: _FakeRepo, **_: Any) -> list[Any]:
        return edges

    return get_all_edges


async def test_catalogue_swap_includes_unscheduled_trains(redis, monkeypatch):
    import json

    from railtwin_core import redis_keys
    from railtwin_core.contracts import ConsistSpec

    spec = ConsistSpec.build(locomotive_length_m=20, car_count=7, car_length_m=20)

    async def catalog(self):
        return {"201": spec}

    monkeypatch.setattr(_FakeRepo, "saved_consists", catalog)
    await redis.hset(redis_keys.FORMATION_CATALOG, "stale", "old")
    await _loader(redis).load()
    catalog_data = await redis.hgetall(redis_keys.FORMATION_CATALOG)
    assert list(catalog_data) == ["201"]
    assert json.loads(catalog_data["201"]) == spec.model_dump(mode="json")
