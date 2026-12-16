import json

import fakeredis
import pytest

from railtwin_core import redis_keys
from railtwin_core.delays import DelayStore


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
