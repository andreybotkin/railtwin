"""Leader lease: one publisher at a time, and no stealing or freeing others' leases."""

from __future__ import annotations

from fakeredis import FakeAsyncRedis

from app.services.leader import LeaderLease

KEY = "test:leader"


async def test_only_one_replica_holds_the_lease(redis: FakeAsyncRedis) -> None:
    first = LeaderLease(redis, KEY, ttl_seconds=30)
    second = LeaderLease(redis, KEY, ttl_seconds=30)

    assert await first.acquire_or_renew() is True
    assert await second.acquire_or_renew() is False
    assert await first.acquire_or_renew() is True  # renewal


async def test_release_hands_over_to_a_standby(redis: FakeAsyncRedis) -> None:
    first = LeaderLease(redis, KEY, ttl_seconds=30)
    second = LeaderLease(redis, KEY, ttl_seconds=30)
    await first.acquire_or_renew()

    await first.release()

    assert await second.acquire_or_renew() is True


async def test_a_replica_that_lost_its_lease_cannot_renew_or_release_it(
    redis: FakeAsyncRedis,
) -> None:
    stale = LeaderLease(redis, KEY, ttl_seconds=30)
    await stale.acquire_or_renew()
    await redis.delete(KEY)  # lease expired while the replica was paused
    current = LeaderLease(redis, KEY, ttl_seconds=30)
    await current.acquire_or_renew()

    assert await stale.acquire_or_renew() is False
    await stale.release()
    assert await current.acquire_or_renew() is True
