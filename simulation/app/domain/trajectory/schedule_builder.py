"""Authoritative trajectory builder.

Given a train, its schedule and the underlying track geometry, this module
produces a :class:`railtwin_core.contracts.Trajectory` covering the next
``lookahead_seconds`` of motion, sampled every ``step_seconds``.

Pure functions — no database, no Redis, no clock access outside of ``_now_ms``
(which is trivially injectable through the ``now_unix_ms`` keyword for tests).
"""

from __future__ import annotations

import time as _time
from itertools import pairwise
from typing import TYPE_CHECKING, cast

from app.domain.geometry import geodesy
from app.domain.physics.train_physics import (
    InfeasibleLegError,
    LegCache,
    MotionState,
    TrackProfile,
    TrainPhysicsSpec,
    build_track_profile,
    resolve_train_physics,
    simulate_leg,
    state_at,
)
from app.domain.timetable import clock
from app.domain.trajectory.assembly import (
    DEFAULT_LOOKAHEAD_SECONDS,
    DEFAULT_STEP_SECONDS,
    Leg,
    TrajectoryInputs,
    assemble_trajectory,
    find_bounding_stops,
    make_frame,
    station_name,
    station_name_th,
    train_type_color,
)
from railtwin_core.contracts import (
    StopSequenceItem,
    StopState,
    Trajectory,
    TrajectoryAnchor,
    TrajectoryFrame,
    TrajectoryStatus,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.domain.geometry.train_route import RouteSegment, StopPosition
    from app.domain.reference import ScheduleStop, TrainRef
    from railtwin_core.contracts import LiveStopUpdate, LiveTrainState

__all__ = [
    "DEFAULT_LOOKAHEAD_SECONDS",
    "DEFAULT_STEP_SECONDS",
    "MINUTES_PER_DAY",
    "build_stop_sequence",
    "build_trajectory",
    "train_type_color",
]

MINUTES_PER_DAY = clock.MINUTES_PER_DAY
# A stop counts as passed one minute after its (delayed) departure.
_PASSED_GRACE_MINUTES = 1
# Without explicit dwell times a train is "boarding" within ±2 min of the stop.
_BOARDING_WINDOW_MINUTES = 2


# --------------------------------------------------------------------------- #
# Schedule helpers                                                            #
# --------------------------------------------------------------------------- #


def _is_dwell_window(
    schedule: ScheduleStop,
    *,
    current_minutes: float,
    delay: int,
) -> bool:
    arrival, departure = clock.get_arrival_departure_minutes(schedule)
    if arrival is None or departure is None or departure <= arrival:
        return False
    return (arrival + delay) <= current_minutes <= (departure + delay)


def _absolute_event_minutes(schedule: ScheduleStop, *, event: str) -> int | None:
    if event == "arrival":
        if schedule.arrival_time is None:
            return None
        return (
            clock.time_to_minutes(schedule.arrival_time)
            + int(schedule.arrival_day_offset) * MINUTES_PER_DAY
        )
    if schedule.departure_time is None:
        return None
    return (
        clock.time_to_minutes(schedule.departure_time)
        + int(schedule.departure_day_offset) * MINUTES_PER_DAY
    )


# --------------------------------------------------------------------------- #
# Geometry helpers                                                             #
# --------------------------------------------------------------------------- #


def _station_coord(schedule: ScheduleStop) -> tuple[float, float] | None:
    """Return ``(lon, lat)`` for the schedule's station, if available."""

    station = schedule.station
    if station is None:
        return None
    return station.lon, station.lat


def _stop_fractions(
    schedules: list[ScheduleStop],
    polyline: geodesy.Polyline,
    route_distance_km: float | None,
    route_stop_positions: Sequence[StopPosition] | None = None,
) -> list[float] | None:
    """Resolve each schedule stop to its fraction along the polyline.

    Strategy:

    1. Build a **reference sequence** from ``get_stop_progress`` — it's
       monotonic by construction (distance-from-start / route-progress /
       linear-by-index) and therefore safe as a fallback.
    2. For every stop with real geometry, project it onto the polyline.
    3. Prefer the real projection and use the reference only when station
       geometry is unavailable.
    4. Reject a sequence that changes direction or collapses distinct stops;
       silently clamping it would make a moving train appear stuck.
    """

    total_stops = len(schedules)

    graph_positions_by_id = {
        position.schedule_id: position.distance_m
        for position in route_stop_positions or ()
        if position.schedule_id is not None
    }
    graph_positions_by_sequence = {
        position.sequence: position.distance_m
        for position in route_stop_positions or ()
        if position.sequence is not None
    }

    # Gather raw route progress, falling back to distance if available
    raw_reference: list[float | None] = []
    graph_positions_complete = True
    for schedule in schedules:
        graph_distance = graph_positions_by_id.get(schedule.id or -1)
        if graph_distance is None:
            graph_distance = graph_positions_by_sequence.get(schedule.sequence)
        if graph_distance is not None and route_distance_km and route_distance_km > 0:
            raw_reference.append(graph_distance / (route_distance_km * 1000.0))
            continue
        if route_stop_positions:
            graph_positions_complete = False
        if route_distance_km and route_distance_km > 0:
            dist = schedule.route_distance_from_start_km
            if dist is not None:
                raw_reference.append(float(dist) / route_distance_km)
                continue

        if schedule.route_progress is not None:
            raw_reference.append(schedule.route_progress)
            continue

        raw_reference.append(None)

    # Interpolate missing values
    reference: list[float]
    if all(p is None for p in raw_reference):
        reference = [float(i) / max(1, total_stops - 1) for i in range(total_stops)]
    else:
        temp_reference: list[float | None] = list(raw_reference)
        for i in range(total_stops):
            if temp_reference[i] is None:
                left_idx = i - 1
                while left_idx >= 0 and raw_reference[left_idx] is None:
                    left_idx -= 1
                right_idx = i + 1
                while right_idx < total_stops and raw_reference[right_idx] is None:
                    right_idx += 1

                left_val = raw_reference[left_idx] if left_idx >= 0 else None
                right_val = (
                    raw_reference[right_idx] if right_idx < total_stops else None
                )

                if left_val is not None and right_val is not None:
                    span = right_idx - left_idx
                    temp_reference[i] = left_val + (right_val - left_val) * (
                        (i - left_idx) / span
                    )
                elif left_val is not None:
                    temp_reference[i] = left_val
                elif right_val is not None:
                    temp_reference[i] = right_val

        reference = [max(0.0, min(1.0, cast("float", r))) for r in temp_reference]

    if total_stops < 2 or len(polyline.coords) < 2:
        return reference

    projected: list[float | None] = []
    for schedule in schedules:
        coord = _station_coord(schedule)
        if coord is None:
            projected.append(None)
            continue
        _, frac = geodesy.project_onto_polyline(polyline, *coord)
        projected.append(max(0.0, min(1.0, float(frac))))

    if route_stop_positions:
        if not graph_positions_complete:
            return None
        resolved = list(reference)
    else:
        resolved = []
        for ref, proj in zip(reference, projected, strict=False):
            resolved.append(proj if proj is not None else ref)

    ascending = resolved[-1] >= resolved[0]
    epsilon = 1e-7
    for index, (left, right) in enumerate(pairwise(resolved)):
        left_station = schedules[index].station_id
        right_station = schedules[index + 1].station_id
        same_station = left_station is not None and left_station == right_station
        delta = right - left
        if same_station:
            continue
        if (
            abs(delta) <= epsilon
            or (ascending and delta < 0)
            or (not ascending and delta > 0)
        ):
            return None

    return resolved


# --------------------------------------------------------------------------- #
# Core builder                                                                 #
# --------------------------------------------------------------------------- #


def _compute_frame(
    *,
    schedules: list[ScheduleStop],
    stop_fractions: list[float],
    route_line: geodesy.Polyline,
    route_length_m: float,
    step_minutes: float,
    step_unix_ms: int,
    delay: int,
    physics: TrainPhysicsSpec,
    track_profile: TrackProfile,
    motion_cache: dict[tuple[int, int], list[MotionState]],
    leg_cache: LegCache | None,
) -> TrajectoryFrame | None:
    """Return a single :class:`TrajectoryFrame` for ``step_minutes`` or ``None``."""

    prev_index, next_index = find_bounding_stops(
        schedules, step_minutes=step_minutes, delay=delay
    )
    if prev_index is None or next_index is None:
        return None

    prev_stop = schedules[prev_index]
    next_stop = schedules[next_index]

    prev_mins = clock.get_schedule_minutes(prev_stop, prefer_departure=True)
    next_mins = clock.get_schedule_minutes(next_stop, prefer_departure=False)
    if prev_mins is None or next_mins is None:
        return None

    prev_mins += delay
    next_mins += delay
    duration = next_mins - prev_mins
    start_frac = stop_fractions[prev_index]
    end_frac = stop_fractions[next_index]
    geom_fraction = start_frac
    head_distance_m = start_frac * route_length_m
    speed_kmh = 0.0

    dwelling = _is_dwell_window(next_stop, current_minutes=step_minutes, delay=delay)

    status: TrajectoryStatus
    if dwelling:
        geom_fraction = end_frac
        head_distance_m = end_frac * route_length_m
        status = "dwelling"
    else:
        if duration > 0 and prev_index != next_index:
            cache_key = (prev_index, next_index)
            states = motion_cache.get(cache_key)
            if states is None:
                try:
                    states = simulate_leg(
                        start_frac * route_length_m,
                        end_frac * route_length_m,
                        duration * 60.0,
                        physics,
                        track_profile,
                        cache=leg_cache,
                    )
                except InfeasibleLegError:
                    return None
                motion_cache[cache_key] = states
            state = state_at(
                states,
                max(0.0, min(duration * 60.0, (step_minutes - prev_mins) * 60.0)),
            )
            head_distance_m = max(0.0, min(route_length_m, state.distance_m))
            geom_fraction = head_distance_m / route_length_m
            speed_kmh = state.speed_mps * 3.6
        status = "moving"

    return make_frame(
        t_ms=step_unix_ms,
        geom_fraction=geom_fraction,
        route_line=route_line,
        route_length_m=route_length_m,
        track=track_profile,
        physics=physics,
        speed_kmh=speed_kmh,
        forward=end_frac >= start_frac,
        status=status,
    )


def _build_anchors(
    *,
    schedules: list[ScheduleStop],
    stop_fractions: list[float],
    current_minutes: float,
    delay: int,
    now_unix_ms: int,
) -> list[TrajectoryAnchor]:
    anchors: list[TrajectoryAnchor] = []
    for index, schedule in enumerate(schedules):
        frac = stop_fractions[index]
        for event in ("arrival", "departure"):
            scheduled = _absolute_event_minutes(schedule, event=event)
            if scheduled is None:
                continue
            adjusted = scheduled + delay
            offset_seconds = (adjusted - current_minutes) * 60
            anchors.append(
                TrajectoryAnchor(
                    t_ms=now_unix_ms + round(offset_seconds * 1000),
                    station_id=schedule.station.id if schedule.station else None,
                    station_name=station_name(schedule),
                    event=event,
                    geom_fraction=round(frac, 6),
                    scheduled_minutes=int(scheduled),
                    adjusted_minutes=int(adjusted),
                    delay_minutes=delay,
                )
            )
    return anchors


def _fallback_route_from_stations(
    schedules: list[ScheduleStop],
) -> list[list[float]] | None:
    coords: list[list[float]] = []
    for schedule in schedules:
        if schedule.station is None:
            return None
        coords.append([schedule.station.lon, schedule.station.lat])
    if len(coords) < 2:
        return None
    return coords


def build_trajectory(
    train: TrainRef,
    schedules: list[ScheduleStop],
    route_coords: list[list[float]] | None,
    route_distance_km: float | None = None,
    *,
    delay: int,
    current_minutes: float,
    now_unix_ms: int | None = None,
    topology_version: str | None = None,
    route_segments: Sequence[RouteSegment] | None = None,
    route_stop_positions: Sequence[StopPosition] | None = None,
    lookahead_seconds: int = DEFAULT_LOOKAHEAD_SECONDS,
    step_seconds: int = DEFAULT_STEP_SECONDS,
    leg_cache: LegCache | None = None,
    route_line: geodesy.Polyline | None = None,
    live_state: LiveTrainState | None = None,
) -> Trajectory | None:
    """Return a :class:`Trajectory` for ``train`` at ``current_minutes`` or ``None``.

    The function performs no I/O.  Callers provide pre-fetched domain objects
    and the server clock in ``now_unix_ms`` (defaults to ``time.time()``).
    A long-lived ``leg_cache`` lets repeated calls reuse solved legs, and
    ``route_line`` is ``route_coords`` already measured by a previous call.
    """

    if not schedules or len(schedules) < 2:
        return None

    # Ensure a usable route polyline.
    polyline: list[list[float]]
    if route_coords and len(route_coords) >= 2:
        # Preserve an optional third ordinate.  DEM importers attach elevation
        # as Z while all horizontal geometry helpers intentionally use lon/lat.
        polyline = [
            (
                [float(value) for value in p[:3]]
                if len(p) > 2
                else [float(p[0]), float(p[1])]
            )
            for p in route_coords
        ]
    else:
        fallback = _fallback_route_from_stations(schedules)
        if fallback is None:
            return None
        polyline = fallback
        route_line = None  # measured for other coordinates

    # Built once per train: every frame samples this line several times.
    if route_line is None:
        route_line = geodesy.Polyline(polyline)
    route_length_m = (
        float(route_distance_km) * 1000.0
        if route_distance_km and route_distance_km > 0
        else route_line.length_km * 1000.0
    )
    if route_length_m <= 0:
        return None

    effective_distance_km = route_length_m / 1000.0
    stop_fractions = _stop_fractions(
        schedules,
        route_line,
        effective_distance_km,
        route_stop_positions,
    )
    if stop_fractions is None:
        return None
    physics = resolve_train_physics(train)
    track_profile = build_track_profile(polyline, route_length_m, route_segments)
    motion_cache: dict[tuple[int, int], list[MotionState]] = {}

    lookahead = lookahead_seconds
    step = step_seconds
    now_ms = now_unix_ms if now_unix_ms is not None else int(_time.time() * 1000)

    frames: list[TrajectoryFrame] = []
    step_count = lookahead // step + 1
    for i in range(step_count):
        step_minutes = current_minutes + i * step / 60.0
        step_unix_ms = now_ms + i * step * 1000
        frame = _compute_frame(
            schedules=schedules,
            stop_fractions=stop_fractions,
            route_line=route_line,
            route_length_m=route_length_m,
            step_minutes=step_minutes,
            step_unix_ms=step_unix_ms,
            delay=delay,
            physics=physics,
            track_profile=track_profile,
            motion_cache=motion_cache,
            leg_cache=leg_cache,
        )
        if frame is None:
            if i == 0:
                return None
            break
        frames.append(frame)

    if not frames:
        return None

    anchors = _build_anchors(
        schedules=schedules,
        stop_fractions=stop_fractions,
        current_minutes=current_minutes,
        delay=delay,
        now_unix_ms=now_ms,
    )

    prev_index, next_index = find_bounding_stops(
        schedules, step_minutes=current_minutes, delay=delay
    )
    leg = (
        Leg(stop_fractions[prev_index], stop_fractions[next_index])
        if prev_index is not None and next_index is not None
        else None
    )
    return assemble_trajectory(
        TrajectoryInputs(
            train=train,
            schedules=schedules,
            current_minutes=current_minutes,
            delay=delay,
            now_ms=now_ms,
            topology_version=topology_version,
            route_segments=tuple(route_segments or ()),
            live_state=live_state,
        ),
        route_coords=polyline,
        route_length_m=route_length_m,
        route_id=train.current_route_id,
        frames=frames,
        anchors=anchors,
        leg=leg,
    )


# --------------------------------------------------------------------------- #
# Stop sequence                                                                #
# --------------------------------------------------------------------------- #


def build_stop_sequence(
    schedules: list[ScheduleStop],
    *,
    delay: int,
    current_minutes: float,
    live_state: LiveTrainState | None = None,
) -> list[StopSequenceItem]:
    """Annotate every timetable stop with its live state (passed, boarding, pending)."""
    live_by_code: dict[str, LiveStopUpdate] = (
        {stop.station_code: stop for stop in live_state.stops}
        if live_state is not None
        else {}
    )
    result: list[StopSequenceItem] = []
    for schedule in schedules:
        arrival, departure = clock.get_arrival_departure_minutes(schedule)
        stop_mins = departure if departure is not None else arrival
        if stop_mins is None:
            continue

        station_code = schedule.station.code if schedule.station else None
        live_stop = live_by_code.get(station_code) if station_code else None
        stop_delay = (
            live_stop.delay_minutes
            if live_stop is not None and live_stop.delay_minutes is not None
            else delay
        )

        adjusted_arrival = arrival + stop_delay if arrival is not None else None
        adjusted_departure = departure + stop_delay if departure is not None else None
        adjusted_stop = stop_mins + stop_delay
        adjusted_reference = (
            adjusted_departure if adjusted_departure is not None else adjusted_arrival
        )

        if live_stop is not None and live_stop.departed:
            state = StopState.PASSED
        elif live_stop is not None and live_stop.at_station:
            state = StopState.BOARDING
        elif (
            adjusted_arrival is not None
            and adjusted_departure is not None
            and adjusted_departure > adjusted_arrival
            and adjusted_arrival <= current_minutes <= adjusted_departure
        ):
            state = StopState.BOARDING
        elif (
            adjusted_reference is not None
            and adjusted_reference + _PASSED_GRACE_MINUTES < current_minutes
        ):
            state = StopState.PASSED
        elif abs(adjusted_stop - current_minutes) <= _BOARDING_WINDOW_MINUTES:
            state = StopState.BOARDING
        else:
            state = StopState.PENDING

        result.append(
            StopSequenceItem(
                station_name=station_name(schedule),
                station_name_th=station_name_th(schedule),
                sequence=schedule.sequence,
                aimed_arrival_minutes=(
                    arrival % MINUTES_PER_DAY if arrival is not None else None
                ),
                aimed_departure_minutes=(
                    departure % MINUTES_PER_DAY if departure is not None else None
                ),
                arrival_day_offset=schedule.arrival_day_offset,
                departure_day_offset=schedule.departure_day_offset,
                delay_minutes=stop_delay,
                platform=(live_stop.platform if live_stop else None) or schedule.platform,
                gate=live_stop.gate if live_stop else None,
                state=state,
            )
        )
    return result
