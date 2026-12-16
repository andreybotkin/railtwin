"""Both trajectory builders must describe the same train the same way.

The physics builder and the movement-plan builder differ only in how they
place the train over time. For one train, one route and one instant, every
field a client reads besides the position — meta, anchors, consist, track
data at the head, validity — must match, or the map would change its story
when a plan becomes available.
"""

from __future__ import annotations

from datetime import time

import pytest

from app.domain.geometry.train_route import RouteSegment
from app.domain.movement_plan import PlannedMovementSegment, PlannedTrainRun
from app.domain.reference import ScheduleStop, StationRef, TrainRef
from app.domain.trajectory.plan_builder import resolve_trajectory
from app.domain.trajectory.schedule_builder import build_trajectory
from railtwin_core.contracts import Trajectory

_NOW_MS = 1_700_000_000_000
_ROUTE = [[100.50, 13.75], [100.60, 14.35]]
_TRAIN = TrainRef(
    id=7, train_number="71", train_type="rapid", name="Test", current_route_id=10
)
_SEGMENTS = (
    RouteSegment(
        edge_id=501,
        from_station_id=1,
        to_station_id=2,
        start_km=0.0,
        end_km=80.0,
        max_speed_kmh=100.0,
    ),
)


def _stop(
    schedule_id: int,
    sequence: int,
    station: StationRef,
    *,
    arrival: time | None,
    departure: time | None,
) -> ScheduleStop:
    return ScheduleStop(
        id=schedule_id,
        train_id=_TRAIN.id,
        station_id=station.id,
        station_name=station.name,
        sequence=sequence,
        arrival_time=arrival,
        departure_time=departure,
        station=station,
    )


_ORIGIN = StationRef(id=1, name="Origin", name_th="ต้นทาง", lon=100.50, lat=13.75)
_TERMINUS = StationRef(id=2, name="Terminus", name_th="ปลายทาง", lon=100.60, lat=14.35)
_SCHEDULES = [
    _stop(11, 1, _ORIGIN, arrival=None, departure=time(10, 0)),
    _stop(12, 2, _TERMINUS, arrival=time(11, 20), departure=None),
]


def _plan(route_length_m: float) -> PlannedTrainRun:
    move = PlannedMovementSegment(
        id=1,
        planned_run_id=1,
        sequence=1,
        segment_type="move",
        from_station_id=1,
        to_station_id=2,
        from_schedule_id=11,
        to_schedule_id=12,
        start_time_minutes=600.0,
        end_time_minutes=680.0,
        start_day_offset=0,
        end_day_offset=0,
        start_distance_m=0.0,
        end_distance_m=route_length_m,
        start_geom_fraction=0.0,
        end_geom_fraction=1.0,
        start_edge_id=None,
        end_edge_id=None,
        planned_speed_kmh=None,
        quality_score=1.0,
        warnings=[],
    )
    return PlannedTrainRun(
        id=1,
        train_id=_TRAIN.id,
        route_id=10,
        service_date=None,
        plan_version="v1",
        topology_version="topo",
        quality_score=1.0,
        status="ready",
        warnings=[],
        segments=[move],
    )


def _both(current_minutes: float, delay: int = 0) -> tuple[Trajectory, Trajectory]:
    physics = build_trajectory(
        _TRAIN,
        _SCHEDULES,
        _ROUTE,
        80.0,
        delay=delay,
        current_minutes=current_minutes,
        now_unix_ms=_NOW_MS,
        topology_version="topo",
        route_segments=_SEGMENTS,
    )
    plan = resolve_trajectory(
        planned_run=_plan(80_000.0),
        route_coords=_ROUTE,
        route_length_m=80_000.0,
        current_minutes=current_minutes,
        delay_minutes=delay,
        train=_TRAIN,
        schedules=_SCHEDULES,
        route_segments=_SEGMENTS,
        topology_version="topo",
        now_unix_ms=_NOW_MS,
    )
    assert physics is not None
    assert plan is not None
    return physics, plan


# Before departure, in motion, late, and on the last stretch.
@pytest.mark.parametrize(
    ("current_minutes", "delay"), [(599.0, 0), (630.0, 0), (640.0, 15), (675.0, 0)]
)
def test_builders_agree_on_everything_but_the_motion(
    current_minutes: float, delay: int
) -> None:
    physics, plan = _both(current_minutes, delay)

    position_fields = {"route_progress_pct", "segment_progress_pct"}
    assert physics.meta.model_dump(exclude=position_fields) == plan.meta.model_dump(
        exclude=position_fields
    )
    assert physics.anchors == plan.anchors
    assert physics.consist == plan.consist
    assert physics.route_coords == plan.route_coords
    assert physics.route_length_m == plan.route_length_m
    assert physics.generated_at_ms == plan.generated_at_ms
    assert physics.valid_until_ms == plan.valid_until_ms
    assert [f.t_ms for f in physics.frames] == [f.t_ms for f in plan.frames]
    for left, right in zip(physics.frames, plan.frames, strict=True):
        # The track under the train is the same track for both builders.
        assert left.speed_limit_kmh <= 100.0
        assert right.speed_limit_kmh <= 100.0
        assert left.speed_kmh <= left.speed_limit_kmh
        assert right.speed_kmh <= right.speed_limit_kmh


def test_both_report_the_edge_under_the_head_and_an_eta() -> None:
    physics, plan = _both(630.0)
    for trajectory in (physics, plan):
        assert trajectory.meta.current_edge_id == 501
        assert trajectory.meta.graph_from_station_id == 1
        assert trajectory.meta.next_station == "Terminus"
        assert trajectory.meta.next_station_th == "ปลายทาง"
        assert trajectory.meta.eta_next_ms is not None
