"""Process-wide trajectory fan-out.

One background task per gateway process reads ``train:trajectories:latest``
when the simulation worker announces a new generation on the
``railtwin:trajectories:updated`` channel (with a periodic refresh as a safety
net for missed notifications). Every WebSocket session then works off the same
immutable :class:`Generation`, which holds each trajectory already serialised
as a JSON fragment and its head position. Redis load, JSON parsing *and*
serialisation are O(1) per tick instead of O(connected clients); a session
only filters ids and joins fragments.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from prometheus_client import Counter, Gauge

from app.viewport import head_position
from railtwin_core import redis_keys
from railtwin_core.observability import get_logger

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from redis.asyncio import Redis

    from app.read_model import ReadModel

logger = get_logger(__name__)

GENERATIONS = Counter(
    "gateway_trajectory_generations_total", "Trajectory generations loaded."
)
ACTIVE_TRAINS = Gauge(
    "gateway_active_trains", "Trains in the latest trajectory generation."
)


def dump_json(value: object) -> str:
    return json.dumps(value, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class Generation:
    """An immutable snapshot of every active trajectory."""

    number: int
    # Each trajectory serialised once, as a compact JSON object.
    fragments: dict[int, str] = field(default_factory=dict)
    # Per-train version used to compute deltas (the producer's generated_at_ms).
    versions: dict[int, int] = field(default_factory=dict)
    heads: dict[int, tuple[float, float] | None] = field(default_factory=dict)
    # Every fragment, by train id, as one JSON array: the unfiltered snapshot.
    all_json: str = "[]"

    @classmethod
    def from_payload(cls, number: int, payload: list[dict[str, Any]]) -> Generation:
        trajectories = {int(item["train_id"]): item for item in payload}
        fragments = {
            train_id: dump_json(trajectories[train_id])
            for train_id in sorted(trajectories)
        }
        return cls(
            number=number,
            fragments=fragments,
            versions={
                train_id: int(item.get("generated_at_ms") or 0)
                for train_id, item in trajectories.items()
            },
            heads={
                train_id: head_position(item) for train_id, item in trajectories.items()
            },
            all_json=join_array(fragments.values()),
        )

    def array(self, train_ids: Collection[int]) -> str:
        """The fragments of ``train_ids`` (all known) as a JSON array, by id."""
        if len(train_ids) == len(self.fragments):
            return self.all_json
        return join_array(self.fragments[i] for i in sorted(train_ids))


def join_array(fragments: Iterable[str]) -> str:
    return "[" + ",".join(fragments) + "]"


class TrajectoryBroadcaster:
    def __init__(
        self, redis: Redis, read_model: ReadModel, *, refresh_interval: float
    ) -> None:
        self._redis = redis
        self._read_model = read_model
        self._refresh_interval = refresh_interval
        self._generation = Generation(number=0)
        self._digest: bytes | None = None
        self._changed = asyncio.Condition()
        self._refresh_lock = asyncio.Lock()
        self._tasks: list[asyncio.Task[None]] = []

    @property
    def current(self) -> Generation:
        return self._generation

    async def start(self) -> None:
        await self.refresh()
        self._tasks = [
            asyncio.create_task(self._listen(), name="trajectory-pubsub"),
            asyncio.create_task(self._poll(), name="trajectory-poll"),
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []

    async def wait_for_change(self, after: int, max_wait: float) -> Generation:
        """Return the next generation after ``after`` (the current one on timeout)."""
        async with self._changed:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(max_wait):
                    await self._changed.wait_for(
                        lambda: self._generation.number > after
                    )
            return self._generation

    async def refresh(self) -> None:
        """Load the latest payload; publish a new generation only if it changed."""
        async with self._refresh_lock:
            raw = await self._read_model.trajectories()
            digest = hashlib.blake2b(raw or b"", digest_size=16).digest()
            if digest == self._digest:
                return
            payload: list[dict[str, Any]] = json.loads(raw) if raw else []
            generation = Generation.from_payload(self._generation.number + 1, payload)
            self._digest = digest
            async with self._changed:
                self._generation = generation
                self._changed.notify_all()
            GENERATIONS.inc()
            ACTIVE_TRAINS.set(len(generation.fragments))

    async def _poll(self) -> None:
        while True:
            await asyncio.sleep(self._refresh_interval)
            await self._safe_refresh()

    async def _listen(self) -> None:
        backoff = 1.0
        while True:
            try:
                async with self._redis.pubsub() as pubsub:
                    await pubsub.subscribe(redis_keys.TRAJECTORIES_UPDATED_CHANNEL)
                    backoff = 1.0
                    async for message in pubsub.listen():
                        if message.get("type") == "message":
                            await self._safe_refresh()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "trajectory_pubsub_error", error=repr(exc), retry_in=backoff
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def _safe_refresh(self) -> None:
        try:
            await self.refresh()
        except Exception as exc:
            logger.warning("trajectory_refresh_failed", error=repr(exc))


def now_ms() -> int:
    return time.time_ns() // 1_000_000
