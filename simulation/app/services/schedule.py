"""Schedule query service.

Serves schedules from the Redis reference-data read model. The data is owned by
the ``raildbsetup`` service; this service never writes to PostgreSQL.
"""

from math import ceil
from typing import TYPE_CHECKING, Any

from app.schemas.schedule import (
    ScheduleListResponse,
    ScheduleResponse,
    StationScheduleResponse,
    TrainScheduleResponse,
)
from app.schemas.station import StationSummary
from app.schemas.train import TrainSummary
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from datetime import time

    from app.repositories.reference_snapshot import RedisReferenceReader

logger = get_logger(__name__)


class ScheduleService:
    """Read-only queries over the schedules read model stored in Redis."""

    def __init__(self, reader: RedisReferenceReader) -> None:
        self.reader = reader

    def _payload_to_response(self, schedule: dict[str, Any]) -> ScheduleResponse:
        return ScheduleResponse(
            id=schedule["id"],
            train_id=schedule["train_id"],
            station_id=schedule.get("station_id"),
            station_name=schedule.get("station_name"),
            arrival_time=schedule.get("arrival_time"),
            departure_time=schedule.get("departure_time"),
            arrival_day_offset=schedule.get("arrival_day_offset", 0),
            departure_day_offset=schedule.get("departure_day_offset", 0),
            day_of_week=schedule.get("day_of_week"),
            platform=schedule.get("platform"),
            sequence=schedule.get("sequence", 0),
            route_station_id=schedule.get("route_station_id"),
            distance_from_origin_km=schedule.get("distance_from_origin_km"),
            route_progress=schedule.get("route_progress"),
            train=(
                TrainSummary.model_validate(schedule["train"])
                if schedule.get("train")
                else None
            ),
            station=(
                StationSummary.model_validate(schedule["station"])
                if schedule.get("station")
                else None
            ),
        )

    async def get_schedule(self, schedule_id: int) -> ScheduleResponse | None:
        """Get a single schedule by ID.

        Args:
            schedule_id: Schedule ID.

        Returns:
            ScheduleResponse or None if not found.
        """
        schedule = await self.reader.get_schedule(schedule_id)
        if not schedule:
            return None
        return self._payload_to_response(schedule)

    async def list_schedules(
        self,
        page: int = 1,
        size: int = 50,
        train_id: int | None = None,
        station_id: int | None = None,
        day_of_week: int | None = None,
    ) -> ScheduleListResponse:
        """List schedules with pagination and filtering.

        Args:
            page: Page number (1-indexed).
            size: Number of items per page.
            train_id: Filter by train ID.
            station_id: Filter by station ID.
            day_of_week: Filter by day of week.

        Returns:
            ScheduleListResponse with paginated results.
        """
        schedules, total = await self.reader.list_schedules(
            page=page,
            size=size,
            train_id=train_id,
            station_id=station_id,
            day_of_week=day_of_week,
        )

        return ScheduleListResponse(
            items=[self._payload_to_response(s) for s in schedules],
            total=total,
            page=page,
            size=size,
            pages=ceil(total / size) if size > 0 else 0,
        )

    async def get_train_schedule(
        self,
        train_id: int,
        day_of_week: int | None = None,
    ) -> TrainScheduleResponse | None:
        """Get complete schedule for a train.

        Args:
            train_id: Train ID.
            day_of_week: Filter by day of week.

        Returns:
            TrainScheduleResponse with all stops or None.
        """
        schedules = await self.reader.get_train_schedule(train_id, day_of_week)
        if not schedules:
            return None

        train = schedules[0].get("train")
        if not train:
            return None

        return TrainScheduleResponse(
            train=TrainSummary.model_validate(train),
            stops=[self._payload_to_response(s) for s in schedules],
        )

    async def get_station_schedule(
        self,
        station_id: int,
        day_of_week: int | None = None,
    ) -> StationScheduleResponse | None:
        """Get all arrivals/departures for a station.

        Args:
            station_id: Station ID.
            day_of_week: Filter by day of week.

        Returns:
            StationScheduleResponse with all trains or None.
        """
        schedules = await self.reader.get_station_schedule(station_id, day_of_week)
        if not schedules:
            return None

        station = schedules[0].get("station")
        if not station:
            return None

        runs = await self._runs(sorted({int(s["train_id"]) for s in schedules}))
        responses = []
        for payload in schedules:
            response = self._payload_to_response(payload)
            run = runs.get(response.train_id, [])
            responses.append(
                response.model_copy(update=_place_in_run(run, response.sequence))
            )
        return StationScheduleResponse(
            station=StationSummary.model_validate(station),
            schedules=responses,
        )

    async def _runs(self, train_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
        """Every train's stops in order, from one pipelined Redis read."""
        by_train = await self.reader.get_schedules_by_trains(train_ids)
        return {
            train_id: sorted(stops, key=lambda stop: stop.get("sequence", 0))
            for train_id, stops in by_train.items()
            if stops
        }

    async def get_upcoming_departures(
        self,
        station_id: int,
        current_time: time,
        day_of_week: int,
        limit: int = 10,
    ) -> list[ScheduleResponse]:
        """Get upcoming departures from a station.

        Args:
            station_id: Station ID.
            current_time: Current time.
            day_of_week: Current day of week.
            limit: Maximum results.

        Returns:
            List of upcoming schedules.
        """
        schedules = await self.reader.get_upcoming_departures(
            station_id=station_id,
            current_time=current_time,
            day_of_week=day_of_week,
            limit=limit,
        )
        return [self._payload_to_response(s) for s in schedules]


def _place_in_run(
    run: list[dict[str, Any]], sequence: int
) -> dict[str, StationSummary | None]:
    """Where a stop sits in its train's run: the terminals and its neighbours."""
    if not run:
        return {}
    index = next(
        (i for i, stop in enumerate(run) if stop.get("sequence") == sequence), None
    )
    return {
        "origin": _station_summary(run[0]),
        "destination": _station_summary(run[-1]),
        "previous_station": (
            _station_summary(run[index - 1])
            if index is not None and index > 0
            else None
        ),
        "next_station": (
            _station_summary(run[index + 1])
            if index is not None and index + 1 < len(run)
            else None
        ),
    }


def _station_summary(stop: dict[str, Any]) -> StationSummary | None:
    station = stop.get("station")
    return StationSummary.model_validate(station) if station else None
