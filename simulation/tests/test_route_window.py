"""Trajectories carry the stretch of route around their train, not all of it."""

from __future__ import annotations

import math

import pytest

from app.domain.geometry.geodesy import Polyline, haversine_km
from app.domain.geometry.route_window import (
    ROUTE_MARGIN_M,
    full_route,
    window_trajectory,
)
from railtwin_core.contracts import Trajectory, TrajectoryAnchor, TrajectoryFrame
from tests.factories import NOW_MS, make_trajectory

# About 108 km due east along 13°N, a vertex every ~1.1 km.
ROUTE = [(100.0 + i * 0.01, 13.0) for i in range(101)]


def _on(line: Polyline, fraction: float) -> TrajectoryFrame:
    lon, lat = line.point_at(fraction)
    return TrajectoryFrame(
        t_ms=NOW_MS,
        lon=lon,
        lat=lat,
        geom_fraction=fraction,
        head_distance_m=fraction * line.length_km * 1000,
        rotation_deg=90.0,
        speed_kmh=80.0,
    )


def _trajectory(line: Polyline, fractions: list[float]) -> Trajectory:
    return make_trajectory(7).model_copy(
        update={
            "route_coords": ROUTE,
            "route_length_m": line.length_km * 1000,
            "frames": [_on(line, f) for f in fractions],
            "anchors": [
                TrajectoryAnchor(
                    t_ms=NOW_MS,
                    station_id=3,
                    station_name="Far",
                    event="arrival",
                    geom_fraction=0.9,
                    scheduled_minutes=600,
                    adjusted_minutes=600,
                    delay_minutes=0,
                )
            ],
        }
    )


def _metres(a: tuple[float, float], b: tuple[float, float]) -> float:
    return haversine_km(a[0], a[1], b[0], b[1]) * 1000


def test_slice_cuts_where_point_at_places_the_ends() -> None:
    line = Polyline(ROUTE)

    piece = line.slice(0.255, 0.5)

    assert piece[0] == pytest.approx(line.point_at(0.255))
    assert piece[-1] == pytest.approx(line.point_at(0.5))
    # every vertex strictly between the cut points, and nothing else
    assert piece[1:-1] == ROUTE[26:50]


def test_window_keeps_the_frames_the_consist_and_a_margin() -> None:
    line = Polyline(ROUTE)
    trajectory = _trajectory(line, [0.50, 0.51, 0.52])

    windowed = window_trajectory(trajectory, line)

    length_m = line.length_km * 1000
    pad = (trajectory.consist.total_length_m + ROUTE_MARGIN_M) / length_m
    start, end = windowed.route_window
    assert start == pytest.approx(0.50 - pad)
    assert end == pytest.approx(0.52 + pad)
    assert len(windowed.route_coords) < len(ROUTE) / 10
    assert windowed.route_length_m == trajectory.route_length_m
    assert windowed.frames == trajectory.frames


def test_a_fraction_maps_linearly_into_the_window() -> None:
    """What the client relies on: local = (f - start) / (end - start)."""
    line = Polyline(ROUTE)
    windowed = window_trajectory(_trajectory(line, [0.50, 0.52]), line)
    start, end = windowed.route_window
    piece = Polyline(windowed.route_coords)

    for frame in windowed.frames:
        local = (frame.geom_fraction - start) / (end - start)
        assert _metres(piece.point_at(local), (frame.lon, frame.lat)) < 0.5


def test_anchors_are_pinned_to_the_full_route() -> None:
    line = Polyline(ROUTE)

    windowed = window_trajectory(_trajectory(line, [0.5]), line)

    anchor = windowed.anchors[0]
    assert anchor.lon is not None and anchor.lat is not None
    assert _metres((anchor.lon, anchor.lat), line.point_at(0.9)) < 0.5


def test_window_stops_at_the_ends_of_the_route() -> None:
    line = Polyline(ROUTE)

    windowed = window_trajectory(_trajectory(line, [0.0, 0.001]), line)

    assert windowed.route_window[0] == 0.0
    assert windowed.route_coords[0] == ROUTE[0]


def test_route_is_measured_when_the_caller_has_no_line() -> None:
    line = Polyline(ROUTE)
    trajectory = _trajectory(line, [0.5])

    assert window_trajectory(trajectory, None) == window_trajectory(trajectory, line)
    # a line measured on other geometry is not used
    other = Polyline(ROUTE[:2])
    assert window_trajectory(trajectory, other) == window_trajectory(trajectory, line)


def test_full_route_is_the_unwindowed_polyline() -> None:
    line = Polyline(ROUTE)
    route = full_route(_trajectory(line, [0.5]))

    assert route.train_id == 7
    assert len(route.route_coords) == len(ROUTE)
    assert math.isclose(route.route_length_m, line.length_km * 1000)
