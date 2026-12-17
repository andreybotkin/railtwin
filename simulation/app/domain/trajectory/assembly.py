"""What every trajectory carries besides its motion.

Two builders produce trajectories: :mod:`.schedule_builder` integrates the
train's physics between timetable stops, :mod:`.plan_builder` replays a
precomputed movement plan. They differ only in how they place the train at
each instant (frames) and how they time its stops (anchors). Everything else
lives here, once: frame construction against the track profile, the meta
(stations, ETA, progress, current edge), the consist and the final
:class:`~railtwin_core.contracts.Trajectory`. Both builders therefore cannot
drift apart in what a client sees.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.domain.consist import resolve_consist
from app.domain.geometry import geodesy
from app.domain.geometry.train_route import find_segment
from app.domain.reference import DEFAULT_OPERATOR
from app.domain.timetable import clock
from railtwin_core.contracts import (
    Trajectory,
    TrajectoryAnchor,
    TrajectoryFrame,
    TrajectoryMeta,
    TrajectoryStatus,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.domain.geometry.train_route import RouteSegment
    from app.domain.physics.train_physics import TrackProfile, TrainPhysicsSpec
    from app.domain.reference import ScheduleStop, TrainRef
    from railtwin_core.contracts import LiveTrainState

__all__ = [
    "DEFAULT_LOOKAHEAD_SECONDS",
    "DEFAULT_STEP_SECONDS",
    "Leg",
    "TrajectoryInputs",
    "assemble_trajectory",
    "find_bounding_stops",
    "make_frame",
    "station_name",
    "station_name_th",
    "train_type_color",
]

DEFAULT_LOOKAHEAD_SECONDS = 600
DEFAULT_STEP_SECONDS = 10
DEFAULT_COLOR = "#2196F3"

# Colour palette mirrors ``frontend/src/lib/utils.ts`` — keep in sync.
_TRAIN_TYPE_COLORS: dict[str, str] = {
    "special_express": "#E53935",
    "express": "#EF6C00",
    "rapid": "#1E88E5",
    "ordinary": "#43A047",
    "commuter": "#8E24AA",
}


def train_type_color(train_type: str | None) -> str:
    if not train_type:
        return DEFAULT_COLOR
    return _TRAIN_TYPE_COLORS.get(train_type.strip().lower(), DEFAULT_COLOR)


def station_name(schedule: ScheduleStop) -> str:
    name = schedule.station.name if schedule.station else None
    return name or schedule.station_name or ""


def station_name_th(schedule: ScheduleStop) -> str | None:
    return (schedule.station.name_th or None) if schedule.station else None


def find_bounding_stops(
    schedules: Sequence[ScheduleStop], *, step_minutes: float, delay: int
) -> tuple[int | None, int | None]:
    """Return ``(prev_index, next_index)`` of the stops around ``step_minutes``.

    Before the first departure both point at the origin; after the last stop
    both point at the terminus.
    """
    prev_index: int | None = None
    for index, schedule in enumerate(schedules):
        departure = clock.get_schedule_minutes(schedule, prefer_departure=True)
        if departure is None:
            continue
        if departure + delay > step_minutes:
            return max(index - 1, 0), index
        prev_index = index
    return prev_index, prev_index


def bearing_at_fraction(line: geodesy.Polyline, fraction: float) -> float:
    if len(line.coords) < 2:
        return 0.0
    anchor = max(0.0, min(1.0, fraction))
    delta = 0.002
    start, end = (
        (anchor - delta, anchor)
        if anchor >= 1.0 - delta
        else (
            anchor,
            anchor + delta,
        )
    )
    return geodesy.great_circle_bearing(line.point_at(start), line.point_at(end))


def make_frame(
    *,
    t_ms: int,
    geom_fraction: float,
    route_line: geodesy.Polyline,
    route_length_m: float,
    track: TrackProfile,
    physics: TrainPhysicsSpec,
    speed_kmh: float,
    forward: bool,
    status: TrajectoryStatus,
) -> TrajectoryFrame:
    """One frame at ``geom_fraction``: position, heading and the track there.

    The reported speed never exceeds the train's top speed or the line's
    limit at that point, whatever produced it.
    """
    fraction = max(0.0, min(1.0, geom_fraction))
    head_distance_m = fraction * route_length_m
    lon, lat = route_line.point_at(fraction)
    speed_limit = min(physics.max_speed_kmh, track.speed_limit_at(head_distance_m))
    return TrajectoryFrame(
        t_ms=t_ms,
        lon=round(lon, 6),
        lat=round(lat, 6),
        geom_fraction=round(fraction, 6),
        head_distance_m=round(head_distance_m, 3),
        rotation_deg=geodesy.normalize_bearing(
            bearing_at_fraction(route_line, fraction)
        ),
        speed_kmh=round(max(0.0, min(speed_limit, speed_kmh)), 2),
        elevation_m=round(track.elevation_at(head_distance_m), 2),
        grade_permille=round(
            track.grade_at(head_distance_m, 1.0 if forward else -1.0) * 1000.0, 3
        ),
        speed_limit_kmh=round(speed_limit, 2),
        status=status,
    )


@dataclass(frozen=True, slots=True)
class Leg:
    """The stretch of route the train is on now, as route fractions."""

    start_fraction: float
    end_fraction: float

    def progress(self, fraction: float) -> float:
        """0 at the start of the leg, 1 at its end, in either direction."""
        span = self.end_fraction - self.start_fraction
        if abs(span) <= 1e-9:
            return 1.0
        return max(0.0, min(1.0, (fraction - self.start_fraction) / span))


@dataclass(frozen=True, slots=True)
class TrajectoryInputs:
    """What both builders know about a train at the moment of the tick."""

    train: TrainRef
    schedules: Sequence[ScheduleStop]
    current_minutes: float
    delay: int
    now_ms: int
    topology_version: str | None = None
    route_segments: tuple[RouteSegment, ...] = ()
    live_state: LiveTrainState | None = None


def _eta_next_ms(
    inputs: TrajectoryInputs,
    anchors: Sequence[TrajectoryAnchor],
    next_index: int | None,
) -> int | None:
    """The next stop's arrival anchor, else its timetable time (if ahead)."""
    if next_index is None:
        return None
    next_stop = inputs.schedules[next_index]
    name = station_name(next_stop)
    for anchor in anchors:
        if anchor.event == "arrival" and anchor.station_name == name:
            return anchor.t_ms
    arrival = clock.get_schedule_minutes(next_stop, prefer_departure=False)
    if arrival is None:
        return None
    offset_seconds = (arrival + inputs.delay - inputs.current_minutes) * 60
    if offset_seconds < 0:
        return None
    return inputs.now_ms + round(offset_seconds * 1000)


def _rolling_stock_subtype(inputs: TrajectoryInputs) -> tuple[str | None, str | None]:
    live = inputs.live_state
    if live and (live.subtype_en or live.subtype_th):
        return live.subtype_en, live.subtype_th
    notes = inputs.train.service_notes
    if isinstance(notes, dict):
        rs = notes.get("rolling_stock_type")
        if isinstance(rs, str) and rs.strip():
            return rs.strip(), None
    return None, None


def _meta(
    inputs: TrajectoryInputs,
    *,
    head: TrajectoryFrame,
    anchors: Sequence[TrajectoryAnchor],
    leg: Leg | None,
    route_id: int | None,
) -> TrajectoryMeta:
    train, schedules = inputs.train, inputs.schedules
    prev_index, next_index = find_bounding_stops(
        schedules, step_minutes=inputs.current_minutes, delay=inputs.delay
    )
    segment = find_segment(inputs.route_segments, head.head_distance_m / 1000.0)
    live = inputs.live_state
    subtype_en, subtype_th = _rolling_stock_subtype(inputs)
    return TrajectoryMeta(
        train_id=int(train.id),
        train_number=train.train_number,
        train_type=train.train_type or "",
        train_name=train.name,
        color=train_type_color(train.train_type),
        operator=train.operator or DEFAULT_OPERATOR,
        origin_station=station_name(schedules[0]),
        destination_station=station_name(schedules[-1]),
        origin_station_th=station_name_th(schedules[0]),
        destination_station_th=station_name_th(schedules[-1]),
        prev_station=(
            station_name(schedules[prev_index]) if prev_index is not None else None
        ),
        next_station=(
            station_name(schedules[next_index]) if next_index is not None else None
        ),
        next_station_th=(
            station_name_th(schedules[next_index]) if next_index is not None else None
        ),
        eta_next_ms=_eta_next_ms(inputs, anchors, next_index),
        delay_minutes=inputs.delay,
        route_id=route_id,
        route_progress_pct=round(head.geom_fraction * 100.0, 2),
        segment_progress_pct=round(
            (leg.progress(head.geom_fraction) if leg else 0.0) * 100.0, 2
        ),
        current_edge_id=segment.edge_id if segment else None,
        graph_from_station_id=segment.from_station_id if segment else None,
        graph_to_station_id=segment.to_station_id if segment else None,
        topology_version=inputs.topology_version,
        subtype_en=subtype_en,
        subtype_th=subtype_th,
        delay_cause_en=live.delay_cause_en if live else None,
        delay_cause_th=live.delay_cause_th if live else None,
        is_diverted=live.diverted if live else False,
        effective_origin_en=live.effective_origin_en if live else None,
        effective_origin_th=live.effective_origin_th if live else None,
        effective_destination_en=live.effective_destination_en if live else None,
        effective_destination_th=live.effective_destination_th if live else None,
    )


def assemble_trajectory(
    inputs: TrajectoryInputs,
    *,
    route_coords: Sequence[Sequence[float]],
    route_length_m: float,
    route_id: int | None,
    frames: Sequence[TrajectoryFrame],
    anchors: Sequence[TrajectoryAnchor],
    leg: Leg | None,
) -> Trajectory:
    """Wrap a builder's frames and anchors into the published trajectory.

    ``frames`` must not be empty and ``inputs.schedules`` must hold at least
    the origin and the terminus. The trajectory is valid until its last
    frame: past it the client has nothing to interpolate.
    """
    head = frames[0]
    return Trajectory(
        train_id=int(inputs.train.id),
        generated_at_ms=inputs.now_ms,
        valid_until_ms=frames[-1].t_ms,
        route_coords=[(round(p[0], 6), round(p[1], 6)) for p in route_coords],
        route_length_m=round(route_length_m, 3),
        frames=list(frames),
        anchors=sorted(anchors, key=lambda anchor: anchor.t_ms),
        consist=resolve_consist(
            inputs.train.train_type,
            train_number=inputs.train.train_number,
            service_notes=inputs.train.service_notes,
            live_state=inputs.live_state,
        ),
        meta=_meta(inputs, head=head, anchors=anchors, leg=leg, route_id=route_id),
        bounds=(
            min(frame.lon for frame in frames),
            min(frame.lat for frame in frames),
            max(frame.lon for frame in frames),
            max(frame.lat for frame in frames),
        ),
    )
