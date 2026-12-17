"""Short-lived active TTS runs keyed by public number and service date."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from railtwin_core import redis_keys
from railtwin_core.contracts.trajectory import Formation
from railtwin_core.observability import get_logger

if TYPE_CHECKING:
    from redis.asyncio import Redis

_codec = TypeAdapter(dict[str, Formation])
logger = get_logger(__name__)


class FormationStore:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def replace(self, runs: dict[str, Formation]) -> None:
        await self.redis.set(
            redis_keys.TRAIN_FORMATIONS,
            _codec.dump_json(runs),
            ex=redis_keys.TRAIN_FORMATIONS_TTL_SECONDS,
        )

    async def read(self) -> dict[str, Formation]:
        try:
            raw = await self.redis.get(redis_keys.TRAIN_FORMATIONS)
            return _codec.validate_json(raw) if raw else {}
        except Exception:
            logger.warning("formation_snapshot_unavailable")
            return {}
