"""Bind a train's timetable stops to the stations of its route.

A train assigned to a route stops at some of the route's stations, in route
order. Each stop is bound to the first matching route station *after* the
previous binding, so a route that passes a station twice (a loop, a reversal)
binds each visit to its own occurrence. A stop whose station only occurs
earlier on the route (the timetable runs against the route's direction) falls
back to that station's first occurrence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["RouteStationRef", "StopBinding", "TimetableStopRef", "bind_stops_to_route"]


@dataclass(frozen=True, slots=True)
class RouteStationRef:
    id: int
    station_id: int
    #: Kilometres from the start of the route, when known.
    distance_from_start_km: float | None


@dataclass(frozen=True, slots=True)
class TimetableStopRef:
    id: int
    station_id: int | None
    distance_from_origin_km: float | None


@dataclass(frozen=True, slots=True)
class StopBinding:
    """What a stop learns from its route station."""

    schedule_id: int
    route_station_id: int
    #: Filled from the route only when the timetable had no distance.
    distance_from_origin_km: float | None
    #: Position along the route, 0..1, when the route's length is known.
    route_progress: float | None


def bind_stops_to_route(
    stops: Sequence[TimetableStopRef],
    route_stations: Sequence[RouteStationRef],
    route_distance_km: float | None,
) -> list[StopBinding]:
    """Bind ``stops`` (in timetable order) to ``route_stations`` (route order)."""
    bindings: list[StopBinding] = []
    next_index = 0
    for stop in stops:
        if stop.station_id is None:
            continue
        index = _find(route_stations, stop.station_id, start=next_index)
        if index is None:
            index = _find(route_stations, stop.station_id, start=0)
        if index is None:
            continue
        next_index = index + 1
        route_station = route_stations[index]
        distance = route_station.distance_from_start_km
        progress = (
            max(0.0, min(1.0, distance / route_distance_km))
            if distance is not None and route_distance_km and route_distance_km > 0
            else None
        )
        bindings.append(
            StopBinding(
                schedule_id=stop.id,
                route_station_id=route_station.id,
                distance_from_origin_km=(
                    distance if stop.distance_from_origin_km is None else None
                ),
                route_progress=progress,
            )
        )
    return bindings


def _find(
    route_stations: Sequence[RouteStationRef], station_id: int, *, start: int
) -> int | None:
    return next(
        (
            index
            for index in range(start, len(route_stations))
            if route_stations[index].station_id == station_id
        ),
        None,
    )
