"""The delay-collection job: fetch from TTS, publish to Redis, report status."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

from prometheus_client import Counter, Gauge
from pydantic import BaseModel

from railtwin_core.observability import get_logger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.tts import DelaySource
    from railtwin_core.delays import DelayStore

logger = get_logger(__name__)

RUNS = Counter(
    "collector_delay_runs_total", "Delay collection runs by outcome.", ["outcome"]
)
DELAYED_TRAINS = Gauge(
    "collector_delayed_trains", "Trains with a non-zero delay in the last snapshot."
)
LAST_SUCCESS = Gauge(
    "collector_last_success_timestamp_seconds",
    "Unix time of the last successful delay snapshot.",
)


class RunStatus(BaseModel):
    """Outcome of the most recent collection run."""

    outcome: Literal["never_run", "success", "source_unavailable", "error"]
    started_at: datetime | None = None
    finished_at: datetime | None = None
    delayed_trains: int | None = None
    error: str | None = None


class DelayCollector:
    """Runs one collection at a time and remembers the last outcome."""

    def __init__(
        self,
        source: DelaySource,
        store: DelayStore,
        refresh_formations: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._refresh_formations = refresh_formations
        self._source = source
        self._store = store
        self._lock = asyncio.Lock()
        self.last_run = RunStatus(outcome="never_run")

    @property
    def is_running(self) -> bool:
        return self._lock.locked()

    async def run(self) -> RunStatus:
        """Collect once; concurrent calls wait for the in-flight run."""
        async with self._lock:
            started = datetime.now(UTC)
            try:
                delays = await self._source.fetch_delays()
                if delays is None:
                    # Keep the previous snapshot: it expires by TTL if TTS
                    # stays down, so stale data cannot live forever.
                    status = RunStatus(outcome="source_unavailable", started_at=started)
                else:
                    stored = await self._store.replace(delays)
                    if self._refresh_formations:
                        try:
                            await self._refresh_formations()
                        except Exception:
                            logger.warning("formation_collection_failed")
                    DELAYED_TRAINS.set(stored)
                    LAST_SUCCESS.set(datetime.now(UTC).timestamp())
                    status = RunStatus(
                        outcome="success", started_at=started, delayed_trains=stored
                    )
            except Exception as exc:
                logger.exception("delay_collection_failed")
                status = RunStatus(outcome="error", started_at=started, error=repr(exc))

            status.finished_at = datetime.now(UTC)
            RUNS.labels(status.outcome).inc()
            self.last_run = status
            logger.info("delay_collection_finished", **status.model_dump(mode="json"))
            return status
