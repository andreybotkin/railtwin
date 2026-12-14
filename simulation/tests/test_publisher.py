"""ReadModelPublisher: what one tick writes, and self-healing after data loss."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pytest
from fakeredis import FakeAsyncRedis

import app.services.publisher as publisher_module
from app.services.publisher import ReadModelPublisher
from app.services.reference_data import RedisReferenceReader
from app.services.simulation import SimulationSnapshot
from railtwin_core import redis_keys
from railtwin_core.contracts import StopSequenceItem, StopState
from tests.factories import make_trajectory

NAMESPACE = "test:ref"


@dataclass
class FakeEngine:
    snapshot: SimulationSnapshot = field(default_factory=SimulationSnapshot)
    topology_versions: list[str | None] = field(default_factory=list)

    async def compute(self, *, topology_version: str | None) -> SimulationSnapshot:
        self.topology_versions.append(topology_version)
        return self.snapshot


class FakeLoader:
    loads = 0

    def __init__(self, _session: Any, redis: FakeAsyncRedis, **_: Any) -> None:
        self._redis = redis

    async def load(self) -> dict[str, Any]:
        FakeLoader.loads += 1
        await self._redis.set(f"{NAMESPACE}:meta", json.dumps({"load_status": "ready"}))
        return {"load_status": "ready"}


class FakeSessionFactory:
    def __call__(self) -> FakeSessionFactory:
        return self

    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *_: object) -> None:
        return None


@pytest.fixture
def engine() -> FakeEngine:
    stop = StopSequenceItem(station_name="Bangkok", sequence=1, state=StopState.PASSED)
    return FakeEngine(
        SimulationSnapshot(
            trajectories=[make_trajectory(7)], stop_sequences={7: [stop]}
        )
    )


@pytest.fixture
def publisher(
    redis: FakeAsyncRedis, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> ReadModelPublisher:
    FakeLoader.loads = 0
    monkeypatch.setattr(publisher_module, "RedisReferenceDataLoader", FakeLoader)
    return ReadModelPublisher(
        redis=redis,
        session_factory=FakeSessionFactory(),  # type: ignore[arg-type]
        engine=engine,  # type: ignore[arg-type]
        reader=RedisReferenceReader(redis, namespace=NAMESPACE),
        loader_namespace=NAMESPACE,
        loader_batch_size=10,
        lookahead_seconds=600,
    )


async def _mark_reference_data_ready(redis: FakeAsyncRedis) -> None:
    await redis.set(f"{NAMESPACE}:meta", json.dumps({"load_status": "ready"}))
    await redis.set(
        f"{NAMESPACE}:network:topology", json.dumps({"topology_version": "topo-1"})
    )


async def test_tick_writes_the_read_model_and_notifies_gateways(
    publisher: ReadModelPublisher, redis: FakeAsyncRedis, engine: FakeEngine
) -> None:
    await _mark_reference_data_ready(redis)
    pubsub = redis.pubsub()
    await pubsub.subscribe(redis_keys.TRAJECTORIES_UPDATED_CHANNEL)
    await pubsub.get_message(timeout=1)  # subscription confirmation

    result = await publisher.tick()

    assert result.published is True
    assert result.trajectories == 1
    assert engine.topology_versions == ["topo-1"]
    latest = json.loads(await redis.get(redis_keys.TRAJECTORIES_LATEST))
    assert [t["train_id"] for t in latest] == [7]
    assert await redis.ttl(redis_keys.trajectory_key(7)) > 0
    stops = json.loads(await redis.get(redis_keys.stop_sequence_key(7)))
    assert stops[0]["state"] == "PASSED"
    message = await pubsub.get_message(timeout=1)
    assert message is not None
    assert message["channel"] == redis_keys.TRAJECTORIES_UPDATED_CHANNEL
    await pubsub.aclose()


async def test_missing_reference_data_is_rebuilt_once_under_a_lock(
    publisher: ReadModelPublisher, redis: FakeAsyncRedis
) -> None:
    assert await publisher.ensure_reference_data() is True
    assert await publisher.ensure_reference_data() is True  # already ready

    assert FakeLoader.loads == 1
    assert await redis.exists(redis_keys.REFERENCE_DATA_REBUILD_LOCK) == 0


async def test_rebuild_is_skipped_while_another_worker_holds_the_lock(
    publisher: ReadModelPublisher, redis: FakeAsyncRedis
) -> None:
    await redis.set(redis_keys.REFERENCE_DATA_REBUILD_LOCK, "other-worker")

    result = await publisher.tick()

    assert result.published is False
    assert result.reason == "reference_data_not_ready"
    assert FakeLoader.loads == 0
    assert await redis.get(redis_keys.REFERENCE_DATA_REBUILD_LOCK) == "other-worker"


async def test_snapshot_is_rebuilt_after_raildbsetup_bumps_the_generation(
    publisher: ReadModelPublisher, redis: FakeAsyncRedis
) -> None:
    await redis.set(
        f"{NAMESPACE}:meta",
        json.dumps({"load_status": "ready", "source_generation": "gen-1"}),
    )
    await redis.set(redis_keys.REFERENCE_DATA_GENERATION, "gen-1")
    assert await publisher.ensure_reference_data() is True
    assert FakeLoader.loads == 0

    await redis.set(redis_keys.REFERENCE_DATA_GENERATION, "gen-2")

    assert await publisher.ensure_reference_data() is True
    assert FakeLoader.loads == 1
