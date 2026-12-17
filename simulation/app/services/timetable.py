"""Planned movement of every timetabled train, from the Redis read model.

The live map shows only trains under way. This service answers for any train
in the timetable: when it runs next, where it stops and the track it follows,
so a train can be looked up before it departs or after it arrives.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from app.domain.geometry.simplify import simplify_lonlat
from app.domain.timetable.clock import MINUTES_PER_DAY, bangkok_now
from app.domain.timetable.service_days import (
    ServicePattern,
    next_departures,
    running_service_start,
)
from app.schemas.timetable import (
    TimetableCatalogResponse,
    TimetableDetailResponse,
    TimetableStation,
    TimetableStop,
    TimetableSummary,
)

if TYPE_CHECKING:
    from datetime import datetime

    from app.domain.geometry.train_route import TrainGeometry
    from app.repositories.reference_snapshot import RedisReferenceReader

#: Departures listed on a train's planned-movement card.
NEXT_DEPARTURES = 5


def _minutes(value: str | None, day_offset: int) -> int | None:
    if not value:
        return None
    parts = value.split(":")
    return int(parts[0]) * 60 + int(parts[1]) + day_offset * MINUTES_PER_DAY


def _hhmm(value: str | None) -> str | None:
    return value[:5] if value else None


def _event(stop: dict[str, Any], *, departure: bool) -> tuple[str | None, int]:
    """The stop's departure (or arrival), falling back to the other one."""
    first, second = ("departure", "arrival") if departure else ("arrival", "departure")
    for kind in (first, second):
        value = stop.get(f"{kind}_time")
        if value:
            return value, int(stop.get(f"{kind}_day_offset") or 0)
    return None, 0


def _station(stop: dict[str, Any]) -> TimetableStation:
    resolved = stop.get("station") or {}
    return TimetableStation(
        station_id=stop.get("station_id"),
        name=resolved.get("name") or stop.get("station_name") or "",
        name_th=resolved.get("name_th"),
        code=resolved.get("code"),
    )


def _lonlat(stop: dict[str, Any]) -> tuple[float | None, float | None]:
    location = (stop.get("station") or {}).get("location")
    if isinstance(location, str):
        try:
            location = json.loads(location)
        except ValueError:
            location = None
    coordinates = location.get("coordinates") if isinstance(location, dict) else None
    if not coordinates or len(coordinates) < 2:
        return None, None
    return float(coordinates[0]), float(coordinates[1])


def _pattern(stops: list[dict[str, Any]]) -> ServicePattern | None:
    if not stops:
        return None
    dep_value, dep_offset = _event(stops[0], departure=True)
    arr_value, arr_offset = _event(stops[-1], departure=False)
    first = _minutes(dep_value, dep_offset)
    last = _minutes(arr_value, arr_offset)
    if first is None or last is None or last < first:
        return None
    days = stops[0].get("day_of_week") or []
    return ServicePattern(first, last, frozenset(int(d) for d in days))


def _summary(
    train: dict[str, Any],
    stops: list[dict[str, Any]],
    geometry: TrainGeometry | None,
    now: datetime,
) -> TimetableSummary:
    pattern = _pattern(stops)
    dep_value, _ = _event(stops[0], departure=True) if stops else (None, 0)
    arr_value, arr_offset = _event(stops[-1], departure=False) if stops else (None, 0)
    upcoming = next_departures(pattern, now) if pattern else []
    days = stops[0].get("day_of_week") if stops else None
    distance = geometry.distance_km if geometry and geometry.valid else None
    return TimetableSummary(
        train_id=int(train["id"]),
        train_number=str(train["train_number"]),
        train_type=str(train.get("train_type") or ""),
        name=train.get("name"),
        origin=_station(stops[0]) if stops else None,
        destination=_station(stops[-1]) if stops else None,
        departure_time=_hhmm(dep_value),
        arrival_time=_hhmm(arr_value),
        arrival_day_offset=arr_offset,
        duration_minutes=(
            pattern.last_arrival_minutes - pattern.first_departure_minutes
            if pattern
            else None
        ),
        days_of_week=sorted(days) if days else None,
        stop_count=len(stops),
        distance_km=round(distance, 1) if distance is not None else None,
        running_now=bool(pattern and running_service_start(pattern, now)),
        next_departure=upcoming[0] if upcoming else None,
    )


def _number_key(summary: TimetableSummary) -> tuple[int, str]:
    digits = "".join(ch for ch in summary.train_number if ch.isdigit())
    return (int(digits) if digits else 1_000_000, summary.train_number)


class TimetableService:
    """Read-only planned movement of timetabled trains."""

    def __init__(self, reader: RedisReferenceReader) -> None:
        self.reader = reader

    async def catalog(self, now: datetime | None = None) -> TimetableCatalogResponse:
        now = now or bangkok_now()
        trains = await self.reader.list_all_trains()
        ids = [int(train["id"]) for train in trains]
        schedules = await self.reader.get_schedules_by_trains(ids)
        geometries = await self.reader.get_train_geometry_bulk(ids)
        items = [
            _summary(
                train,
                _ordered(schedules.get(int(train["id"]), [])),
                geometries.get(int(train["id"])),
                now,
            )
            for train in trains
        ]
        items.sort(key=_number_key)
        return TimetableCatalogResponse(generated_at=now, items=items)

    async def detail(
        self, train_id: int, now: datetime | None = None
    ) -> TimetableDetailResponse | None:
        now = now or bangkok_now()
        train = await self.reader.get_train(train_id)
        if not train:
            return None
        stops = _ordered(await self.reader.get_train_schedule(train_id))
        geometry = (await self.reader.get_train_geometry_bulk([train_id])).get(train_id)
        summary = _summary(train, stops, geometry, now)
        pattern = _pattern(stops)

        stop_km: dict[int, float] = {}
        if geometry and geometry.valid:
            for position in geometry.stop_positions:
                if position.sequence is not None:
                    stop_km[position.sequence] = round(position.distance_m / 1000, 1)

        out_stops = []
        for stop in stops:
            sequence = int(stop.get("sequence") or 0)
            lon, lat = _lonlat(stop)
            km = stop_km.get(sequence, stop.get("distance_from_origin_km"))
            out_stops.append(
                TimetableStop(
                    sequence=sequence,
                    station=_station(stop),
                    lon=lon,
                    lat=lat,
                    arrival_time=_hhmm(stop.get("arrival_time")),
                    departure_time=_hhmm(stop.get("departure_time")),
                    arrival_day_offset=int(stop.get("arrival_day_offset") or 0),
                    departure_day_offset=int(stop.get("departure_day_offset") or 0),
                    distance_km=float(km) if km is not None else None,
                    platform=stop.get("platform"),
                )
            )

        valid = bool(geometry and geometry.valid and geometry.coords)
        return TimetableDetailResponse(
            **summary.model_dump(),
            stops=out_stops,
            route_coords=simplify_lonlat(geometry.coords) if valid and geometry else [],
            route_valid=valid,
            next_departures=(
                next_departures(pattern, now, NEXT_DEPARTURES) if pattern else []
            ),
            source_url=train.get("source_url"),
        )


def _ordered(stops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(stops, key=lambda item: int(item.get("sequence") or 0))
