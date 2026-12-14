"""Leader election through a Redis lease.

Several worker replicas may run (rolling updates, or an HPA misconfiguration),
but only one may publish trajectories: two publishers would interleave
generations and double the load. The lease is a ``SET NX PX`` key holding a
random token; the holder renews it every tick, and both renewal and release
are compare-and-set Lua scripts, so a replica can never extend or delete a
lease it no longer owns (for example after a long GC pause).
"""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from redis.asyncio import Redis

_RENEW_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('pexpire', KEYS[1], ARGV[2])
end
return 0
"""

_RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""


class LeaderLease:
    def __init__(self, redis: Redis, key: str, *, ttl_seconds: float) -> None:
        self._redis = redis
        self._key = key
        self._ttl_ms = int(ttl_seconds * 1000)
        self._token = secrets.token_hex(16)
        self.is_leader = False

    async def acquire_or_renew(self) -> bool:
        """Take the lease if it is free, or extend it if this replica holds it."""
        if self.is_leader:
            renewed = await self._redis.eval(
                _RENEW_SCRIPT, 1, self._key, self._token, self._ttl_ms
            )
            self.is_leader = bool(renewed)
        if not self.is_leader:
            acquired = await self._redis.set(
                self._key, self._token, px=self._ttl_ms, nx=True
            )
            self.is_leader = bool(acquired)
        return self.is_leader

    async def release(self) -> None:
        if self.is_leader:
            await self._redis.eval(_RELEASE_SCRIPT, 1, self._key, self._token)
            self.is_leader = False
