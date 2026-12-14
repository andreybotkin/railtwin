"""Binding timetable stops to the stations of the train's route."""

from __future__ import annotations

import pytest

from app.domain.schedule.route_binding import (
    RouteStationRef,
    TimetableStopRef,
    bind_stops_to_route,
)

_ROUTE = [
    RouteStationRef(id=101, station_id=1, distance_from_start_km=0.0),
    RouteStationRef(id=102, station_id=2, distance_from_start_km=40.0),
    RouteStationRef(id=103, station_id=3, distance_from_start_km=None),
    RouteStationRef(id=104, station_id=2, distance_from_start_km=80.0),
]


def _stop(
    schedule_id: int, station_id: int | None, km: float | None = None
) -> TimetableStopRef:
    return TimetableStopRef(
        id=schedule_id, station_id=station_id, distance_from_origin_km=km
    )


def test_stops_bind_in_route_order_and_repeat_visits_bind_separately() -> None:
    bindings = bind_stops_to_route(
        [_stop(1, 1), _stop(2, 2), _stop(3, 3), _stop(4, 2)], _ROUTE, 80.0
    )
    assert [b.route_station_id for b in bindings] == [101, 102, 103, 104]
    assert [b.route_progress for b in bindings] == [0.0, 0.5, None, 1.0]


def test_route_distance_fills_only_a_missing_timetable_distance() -> None:
    first, second = bind_stops_to_route(
        [_stop(1, 1, km=0.0), _stop(2, 2)], _ROUTE, 80.0
    )
    assert first.distance_from_origin_km is None
    assert second.distance_from_origin_km == pytest.approx(40.0)


def test_unknown_and_unresolved_stops_are_skipped_and_reversals_fall_back() -> None:
    bindings = bind_stops_to_route(
        [_stop(1, None), _stop(2, 9), _stop(3, 3), _stop(4, 1)], _ROUTE, None
    )
    # Station 1 only occurs before station 3: its first occurrence is used.
    assert [(b.schedule_id, b.route_station_id) for b in bindings] == [
        (3, 103),
        (4, 101),
    ]
    assert all(b.route_progress is None for b in bindings)
