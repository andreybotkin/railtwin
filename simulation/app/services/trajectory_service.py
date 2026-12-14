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
from typing import TYPE_CHECKING, Any, cast

from app.domain.consist import resolve_consist
from app.services import geo_utils, schedule_utils
from app.services.train_physics import (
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
from railtwin_core.contracts import (
    ConsistSpec,
    StopSequenceItem,
    StopState,
    Trajectory,
    TrajectoryAnchor,
    TrajectoryFrame,
    TrajectoryMeta,
    TrajectoryStatus,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from app.domain.reference import ScheduleStop, TrainRef

__all__ = [
    "DEFAULT_LOOKAHEAD_SECONDS",
    "DEFAULT_STEP_SECONDS",
    "MINUTES_PER_DAY",
    "build_stop_sequence",
    "build_trajectory",
    "train_type_color",
]

MINUTES_PER_DAY = 24 * 60
DEFAULT_LOOKAHEAD_SECONDS = 600
DEFAULT_STEP_SECONDS = 10
# A stop counts as passed one minute after its (delayed) departure.
_PASSED_GRACE_MINUTES = 1
# Without explicit dwell times a train is "boarding" within ±2 min of the stop.
_BOARDING_WINDOW_MINUTES = 2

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
        return "#2196F3"
    return _TRAIN_TYPE_COLORS.get(train_type.strip().lower(), "#2196F3")


# --------------------------------------------------------------------------- #
# Schedule helpers                                                            #
# --------------------------------------------------------------------------- #


def _station_name(schedule: ScheduleStop) -> str:
    name = schedule.station.name if schedule.station else None
    return name or schedule.station_name or ""


def _station_name_th(schedule: ScheduleStop) -> str | None:
    if schedule.station:
        return schedule.station.name_th or None
    return None


def _is_dwell_window(
    schedule: ScheduleStop,
    *,
    current_minutes: float,
    delay: int,
) -> bool:
    arrival, departure = schedule_utils.get_arrival_departure_minutes(schedule)
    if arrival is None or departure is None or departure <= arrival:
        return False
    return (arrival + delay) <= current_minutes <= (departure + delay)


def _absolute_event_minutes(schedule: ScheduleStop, *, event: str) -> int | None:
    if event == "arrival":
        if schedule.arrival_time is None:
            return None
        return (
            schedule_utils.time_to_minutes(schedule.arrival_time)
            + int(schedule.arrival_day_offset) * MINUTES_PER_DAY
        )
    if schedule.departure_time is None:
        return None
    return (
        schedule_utils.time_to_minutes(schedule.departure_time)
        + int(schedule.departure_day_offset) * MINUTES_PER_DAY
    )


# --------------------------------------------------------------------------- #
# Geometry helpers                                                             #
# --------------------------------------------------------------------------- #


def _bearing_at_fraction(line: geo_utils.Polyline, fraction: float) -> float:
    if len(line.coords) < 2:
        return 0.0
    anchor = max(0.0, min(1.0, fraction))
    delta = 0.002
    if anchor >= 1.0 - delta:
        start = anchor - delta
        end = anchor
    else:
        start = anchor
        end = anchor + delta
    lon_a, lat_a = line.point_at(start)
    lon_b, lat_b = line.point_at(end)
    return geo_utils.great_circle_bearing((lon_a, lat_a), (lon_b, lat_b))


def _station_coord(schedule: ScheduleStop) -> tuple[float, float] | None:
    """Return ``(lon, lat)`` for the schedule's station, if available."""

    station = schedule.station
    if station is None:
        return None
    return station.lon, station.lat


def _stop_fractions(
    schedules: list[ScheduleStop],
    polyline: geo_utils.Polyline,
    route_distance_km: float | None,
    route_stop_positions: list[dict[str, Any]] | None = None,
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
        int(position["schedule_id"]): float(position["distance_m"])
        for position in route_stop_positions or []
        if position.get("schedule_id") is not None
    }
    graph_positions_by_sequence = {
        int(position["sequence"]): float(position["distance_m"])
        for position in route_stop_positions or []
        if position.get("sequence") is not None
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
        _, frac = geo_utils.project_onto_polyline(polyline, *coord)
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


def _find_bounding_stops(
    schedules: list[ScheduleStop],
    *,
    step_minutes: float,
    delay: int,
) -> tuple[int | None, int | None]:
    """Return ``(prev_index, next_index)`` of the stops around ``step_minutes``."""

    if not schedules:
        return None, None

    prev_index: int | None = None
    next_index: int | None = None
    for i, schedule in enumerate(schedules):
        dep_mins = schedule_utils.get_schedule_minutes(schedule, prefer_departure=True)
        if dep_mins is None:
            continue
        if dep_mins + delay > step_minutes:
            next_index = i
            prev_index = (
                i - 1 if i > 0 else 0
            )  # Clamp to start if before the first departure
            break
        prev_index = i

    # If we finished the loop and next_index is still None, it means the train has
    # passed the final scheduled time.
    if next_index is None and prev_index is not None:
        next_index = prev_index  # Clamp to end

    return prev_index, next_index


def _compute_frame(
    *,
    schedules: list[ScheduleStop],
    stop_fractions: list[float],
    route_line: geo_utils.Polyline,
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

    prev_index, next_index = _find_bounding_stops(
        schedules, step_minutes=step_minutes, delay=delay
    )
    if prev_index is None or next_index is None:
        return None

    prev_stop = schedules[prev_index]
    next_stop = schedules[next_index]

    prev_mins = schedule_utils.get_schedule_minutes(prev_stop, prefer_departure=True)
    next_mins = schedule_utils.get_schedule_minutes(next_stop, prefer_departure=False)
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

    lon, lat = route_line.point_at(geom_fraction)
    rotation = _bearing_at_fraction(route_line, geom_fraction)

    return TrajectoryFrame(
        t_ms=step_unix_ms,
        lon=round(lon, 6),
        lat=round(lat, 6),
        geom_fraction=round(geom_fraction, 6),
        head_distance_m=round(head_distance_m, 3),
        rotation_deg=geo_utils.normalize_bearing(rotation),
        speed_kmh=round(
            max(
                0.0,
                min(
                    physics.max_speed_kmh,
                    track_profile.speed_limit_at(head_distance_m),
                    speed_kmh,
                ),
            ),
            2,
        ),
        elevation_m=round(track_profile.elevation_at(head_distance_m), 2),
        grade_permille=round(
            track_profile.grade_at(
                head_distance_m, 1.0 if end_frac >= start_frac else -1.0
            )
            * 1000.0,
            3,
        ),
        speed_limit_kmh=round(
            min(physics.max_speed_kmh, track_profile.speed_limit_at(head_distance_m)),
            2,
        ),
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
                    station_name=_station_name(schedule),
                    event=event,
                    geom_fraction=round(frac, 6),
                    scheduled_minutes=int(scheduled),
                    adjusted_minutes=int(adjusted),
                    delay_minutes=delay,
                )
            )
    anchors.sort(key=lambda a: a.t_ms)
    return anchors


def _compute_bounds(
    frames: Iterable[TrajectoryFrame],
) -> tuple[float, float, float, float]:
    lons = [f.lon for f in frames]
    lats = [f.lat for f in frames]
    return (min(lons), min(lats), max(lons), max(lats))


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
    route_segments: list[dict[str, Any]] | None = None,
    route_stop_positions: list[dict[str, Any]] | None = None,
    lookahead_seconds: int = DEFAULT_LOOKAHEAD_SECONDS,
    step_seconds: int = DEFAULT_STEP_SECONDS,
    leg_cache: LegCache | None = None,
    route_line: geo_utils.Polyline | None = None,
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
        route_line = geo_utils.Polyline(polyline)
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

    # Head frame drives the meta.
    head = frames[0]
    prev_index, next_index = _find_bounding_stops(
        schedules, step_minutes=current_minutes, delay=delay
    )
    prev_name = _station_name(schedules[prev_index]) if prev_index is not None else None
    next_name = _station_name(schedules[next_index]) if next_index is not None else None
    next_name_th = (
        _station_name_th(schedules[next_index]) if next_index is not None else None
    )

    # ETA for next station = first matching anchor or next_stop adjusted minutes.
    eta_next_ms: int | None = None
    for anchor in anchors:
        if (
            next_index is not None
            and anchor.event == "arrival"
            and anchor.station_name == next_name
        ):
            eta_next_ms = anchor.t_ms
            break
    if eta_next_ms is None and next_index is not None:
        next_mins = schedule_utils.get_schedule_minutes(
            schedules[next_index], prefer_departure=False
        )
        if next_mins is not None:
            offset_seconds = (next_mins + delay - current_minutes) * 60
            if offset_seconds >= 0:
                eta_next_ms = now_ms + round(offset_seconds * 1000)

    # Segment progress expressed per-current-segment (0..1 inside active leg).
    # Using |end - start| covers the "backwards" case where the polyline was
    # stored in the opposite direction of travel: both numerator and
    # denominator flip sign so the ratio still lands between 0 and 1.
    if prev_index is not None and next_index is not None:
        start_frac = stop_fractions[prev_index]
        end_frac = stop_fractions[next_index]
        if abs(end_frac - start_frac) > 1e-9:
            segment_progress = max(
                0.0,
                min(
                    1.0,
                    (head.geom_fraction - start_frac) / (end_frac - start_frac),
                ),
            )
        else:
            segment_progress = 1.0
    else:
        segment_progress = 0.0

    origin_name = _station_name(schedules[0]) if schedules else None
    destination_name = _station_name(schedules[-1]) if schedules else None
    origin_name_th = _station_name_th(schedules[0]) if schedules else None
    destination_name_th = _station_name_th(schedules[-1]) if schedules else None

    current_edge_id: int | None = None
    graph_from_station_id: int | None = None
    graph_to_station_id: int | None = None
    if route_segments:
        target_km = head.head_distance_m / 1000.0
        for segment in route_segments:
            start_km = float(segment.get("start_km") or 0.0)
            end_km = float(segment.get("end_km") or start_km)
            if start_km - 1e-6 <= target_km <= end_km + 1e-6:
                current_edge_id = int(segment.get("edge_id") or 0) or None
                graph_from_station_id = segment.get("from_station_id")
                graph_to_station_id = segment.get("to_station_id")
                graph_from_station_id = (
                    int(graph_from_station_id)
                    if graph_from_station_id is not None
                    else None
                )
                graph_to_station_id = (
                    int(graph_to_station_id)
                    if graph_to_station_id is not None
                    else None
                )
                break

    meta = TrajectoryMeta(
        train_id=int(train.id),
        train_number=train.train_number,
        train_type=train.train_type or "",
        train_name=train.name,
        color=train_type_color(train.train_type),
        operator=train.operator or "State Railway of Thailand",
        origin_station=origin_name,
        destination_station=destination_name,
        origin_station_th=origin_name_th,
        destination_station_th=destination_name_th,
        prev_station=prev_name,
        next_station=next_name,
        next_station_th=next_name_th,
        eta_next_ms=eta_next_ms,
        delay_minutes=delay,
        route_id=train.current_route_id,
        route_progress_pct=round(head.geom_fraction * 100.0, 2),
        segment_progress_pct=round(segment_progress * 100.0, 2),
        current_edge_id=current_edge_id,
        graph_from_station_id=graph_from_station_id,
        graph_to_station_id=graph_to_station_id,
        topology_version=topology_version,
    )

    consist: ConsistSpec = resolve_consist(train.train_type)
    bounds = _compute_bounds(frames)
    valid_until_ms = frames[-1].t_ms

    return Trajectory(
        train_id=int(train.id),
        generated_at_ms=now_ms,
        valid_until_ms=valid_until_ms,
        route_coords=[(round(p[0], 6), round(p[1], 6)) for p in polyline],
        route_length_m=round(route_length_m, 3),
        frames=frames,
        anchors=anchors,
        consist=consist,
        meta=meta,
        bounds=bounds,
    )


# --------------------------------------------------------------------------- #
# Stop sequence                                                                #
# --------------------------------------------------------------------------- #


def build_stop_sequence(
    schedules: list[ScheduleStop],
    *,
    delay: int,
    current_minutes: float,
) -> list[StopSequenceItem]:
    """Annotate every timetable stop with its live state (passed, boarding, pending)."""
    result: list[StopSequenceItem] = []
    for schedule in schedules:
        arrival, departure = schedule_utils.get_arrival_departure_minutes(schedule)
        stop_mins = departure if departure is not None else arrival
        if stop_mins is None:
            continue

        adjusted_arrival = arrival + delay if arrival is not None else None
        adjusted_departure = departure + delay if departure is not None else None
        adjusted_stop = stop_mins + delay
        adjusted_reference = (
            adjusted_departure if adjusted_departure is not None else adjusted_arrival
        )

        if (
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
                station_name=_station_name(schedule),
                station_name_th=_station_name_th(schedule),
                sequence=schedule.sequence,
                aimed_arrival_minutes=(
                    arrival % MINUTES_PER_DAY if arrival is not None else None
                ),
                aimed_departure_minutes=(
                    departure % MINUTES_PER_DAY if departure is not None else None
                ),
                arrival_day_offset=schedule.arrival_day_offset,
                departure_day_offset=schedule.departure_day_offset,
                delay_minutes=delay,
                state=state,
            )
        )
    return result
