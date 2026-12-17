"""Read access to the Redis read model published by the simulation worker.

Values are returned as raw JSON bytes whenever the gateway only forwards them:
the producer already validated them against ``railtwin_core.contracts``, and
re-parsing hundreds of trajectories per request would dominate CPU time.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from railtwin_core import redis_keys
from railtwin_core.contracts import TopologyMetadata

if TYPE_CHECKING:
    from redis.asyncio import Redis


def _as_bytes(value: bytes | str | None) -> bytes | None:
    return value.encode() if isinstance(value, str) else value


class ReadModel:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def saved_consist(self, number: str) -> bytes | None:
        return _as_bytes(await self._redis.hget(redis_keys.FORMATION_CATALOG, number))

    async def trajectories(self) -> bytes | None:
        return _as_bytes(await self._redis.get(redis_keys.TRAJECTORIES_LATEST))

    async def trajectory(self, train_id: int) -> bytes | None:
        return _as_bytes(await self._redis.get(redis_keys.trajectory_key(train_id)))

    async def stop_sequence(self, train_id: int) -> bytes | None:
        return _as_bytes(await self._redis.get(redis_keys.stop_sequence_key(train_id)))

    async def train_route(self, train_id: int) -> bytes | None:
        return _as_bytes(await self._redis.get(redis_keys.train_route_key(train_id)))

    async def topology_raw(self) -> bytes | None:
        return _as_bytes(await self._redis.get(redis_keys.TOPOLOGY_METADATA))

    async def topology(self) -> TopologyMetadata | None:
        raw = await self.topology_raw()
        return TopologyMetadata.model_validate_json(raw) if raw else None

    async def map_payloads(self) -> tuple[bytes | None, bytes | None]:
        stations, edges = await self._redis.mget(
            redis_keys.MAP_STATIONS, redis_keys.MAP_NETWORK_EDGES
        )
        return _as_bytes(stations), _as_bytes(edges)
