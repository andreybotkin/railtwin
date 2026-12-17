"""Real-time delay store shared by the collector (writer) and simulation (reader).

Delays are keyed by public train number. Negative values are trains running
*ahead* of the timetable and are kept on purpose: dropping them would make the
simulation show early trains at their scheduled positions.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import structlog

from railtwin_core import redis_keys
from railtwin_core.contracts import LiveTtsSnapshot

if TYPE_CHECKING:
    from collections.abc import Mapping

    from redis.asyncio import Redis

logger = structlog.get_logger(__name__)


class DelayStore:
    """Read/write access to the ``{train_number: delay_minutes}`` snapshot."""

    def __init__(
        self,
        redis: Redis,
        *,
        key: str = redis_keys.TRAIN_DELAYS,
        ttl_seconds: int = redis_keys.TRAIN_DELAYS_TTL_SECONDS,
    ) -> None:
        self._redis = redis
        self._key = key
        self._ttl_seconds = ttl_seconds

    async def replace(self, delays: Mapping[str, int]) -> int:
        """Atomically replace the snapshot; zero delays are not stored.

        An empty mapping is still written so a stale snapshot never outlives a
        successful fetch that reports every train on time.
        """
        payload = {number: minutes for number, minutes in delays.items() if minutes}
        await self._redis.set(self._key, json.dumps(payload), ex=self._ttl_seconds)
        return len(payload)

    async def read(self) -> dict[str, int]:
        """Return the current snapshot; failures degrade to "no delays"."""
        try:
            raw = await self._redis.get(self._key)
        except Exception as exc:
            logger.warning("delay_store_read_failed", error=str(exc))
            return {}
        if not raw:
            return {}
        data = json.loads(raw)
        return {str(number): int(minutes) for number, minutes in data.items()}


class LiveTtsStore:
    """Read/write access to the full ``LiveTtsSnapshot`` in Redis."""

    def __init__(
        self,
        redis: Redis,
        *,
        key: str = redis_keys.LIVE_TTS_SNAPSHOT,
        ttl_seconds: int = redis_keys.LIVE_TTS_SNAPSHOT_TTL_SECONDS,
    ) -> None:
        self._redis = redis
        self._key = key
        self._ttl_seconds = ttl_seconds

    async def replace(self, snapshot: LiveTtsSnapshot) -> int:
        """Atomically replace the live TTS snapshot; returns tracked train count."""
        await self._redis.set(
            self._key, snapshot.model_dump_json(), ex=self._ttl_seconds
        )
        return len(snapshot.trains)

    async def read(self) -> LiveTtsSnapshot | None:
        """Return the current snapshot; failures degrade to ``None``."""
        try:
            raw = await self._redis.get(self._key)
        except Exception as exc:
            logger.warning("live_tts_store_read_failed", error=str(exc))
            return None
        if not raw:
            return None
        try:
            return LiveTtsSnapshot.model_validate_json(raw)
        except Exception as exc:
            logger.warning("live_tts_store_decode_failed", error=str(exc))
            return None
