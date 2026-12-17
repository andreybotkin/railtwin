import json

import fakeredis
import pytest

from railtwin_core import redis_keys
from railtwin_core.contracts import LiveStopUpdate, LiveTrainState, LiveTtsSnapshot
from railtwin_core.delays import DelayStore, LiveTtsStore


@pytest.fixture
def redis() -> fakeredis.FakeAsyncRedis:
    return fakeredis.FakeAsyncRedis(decode_responses=True)


async def test_replace_keeps_early_trains_and_drops_on_time(
    redis: fakeredis.FakeAsyncRedis,
) -> None:
    store = DelayStore(redis)
    stored = await store.replace({"7": 12, "8": -3, "9": 0})

    assert stored == 2
    assert await store.read() == {"7": 12, "8": -3}
    assert await redis.ttl(redis_keys.TRAIN_DELAYS) > 0


async def test_empty_snapshot_overwrites_stale_delays(
    redis: fakeredis.FakeAsyncRedis,
) -> None:
    await redis.set(redis_keys.TRAIN_DELAYS, json.dumps({"7": 30}))
    await DelayStore(redis).replace({})
    assert await DelayStore(redis).read() == {}


async def test_read_degrades_to_empty_when_redis_fails() -> None:
    class BrokenRedis:
        async def get(self, _key: str) -> str:
            raise ConnectionError("redis down")

    assert await DelayStore(BrokenRedis()).read() == {}  # type: ignore[arg-type]


async def test_live_tts_store_roundtrip_and_failure(
    redis: fakeredis.FakeAsyncRedis,
) -> None:
    store = LiveTtsStore(redis)
    snapshot = LiveTtsSnapshot(
        collected_at_ms=1_700_000_000_000,
        trains={
            "9": LiveTrainState(
                train_number="9",
                runhash="lyMHo7e9OZlgDc7G",
                delay_minutes=-6,
                subtype_en="Uttrawithi",
                stops=[LiveStopUpdate(station_code="1000", platform="2", gate="B")],
            )
        },
        cancelled_trains=["9502"],
    )
    assert await store.replace(snapshot) == 1
    assert await store.read() == snapshot
    assert await redis.ttl(redis_keys.LIVE_TTS_SNAPSHOT) > 0

    await redis.set(redis_keys.LIVE_TTS_SNAPSHOT, "{invalid json")
    assert await store.read() is None

    class BrokenRedis:
        async def get(self, _key: str) -> str:
            raise ConnectionError("redis down")

    assert await LiveTtsStore(BrokenRedis()).read() is None  # type: ignore[arg-type]
