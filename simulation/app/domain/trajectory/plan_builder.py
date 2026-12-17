"""Runtime movement plan resolver.

Converts a precomputed :class:`~app.domain.movement_plan.PlannedTrainRun`
into a :class:`~railtwin_core.contracts.Trajectory` without any I/O.

Design principles
-----------------
* **Pure function** — no database, no Redis, no clock access outside of the
  ``now_unix_ms`` keyword (which tests can inject).
* **Returns None on any error** — the caller falls back to
  ``build_trajectory()`` silently.
* **Delay handling** — delays shift the *effective time* backwards relative to
  the planned schedule: ``effective_minutes = current_minutes - delay_minutes``.
  A delayed train is "earlier" against its plan even though its wall-clock time
  is later.
* **Reverse direction** — supported naturally: ``end_geom_fraction`` may be
  less than ``start_geom_fraction``.
* **Overnight trains** — handled through ``absolute_start/end_minutes`` which
  span midnight by adding ``day_offset * 1440``.
* **Meta fields** — station names and ETA are derived from *schedules* (the
  same objects already loaded in the simulation hot path) so the
  :class:`~railtwin_core.contracts.TrajectoryMeta` is identical to the one
  produced by ``build_trajectory()``.
"""

from __future__ import annotations

import time as _time
from typing import TYPE_CHECKING

from app.domain.geometry import geodesy
from app.domain.physics.train_physics import build_track_profile, resolve_train_physics
from app.domain.trajectory.assembly import (
    DEFAULT_LOOKAHEAD_SECONDS,
    DEFAULT_STEP_SECONDS,
    Leg,
    TrajectoryInputs,
    assemble_trajectory,
    make_frame,
    station_name,
)
from railtwin_core.contracts import (
    Trajectory,
    TrajectoryAnchor,
    TrajectoryFrame,
    TrajectoryStatus,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.domain.geometry.train_route import RouteSegment
    from app.domain.movement_plan import PlannedMovementSegment, PlannedTrainRun
    from app.domain.reference import ScheduleStop, TrainRef
    from railtwin_core.contracts import LiveTrainState

__all__ = ["resolve_trajectory"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _effective_minutes(current_minutes: float, delay_minutes: int) -> float:
    """Shift current wall-clock minutes to the plan timeline.

    Adding a delay means the train departs *later* in wall-clock time, so to
    find the matching planned segment we shift the query *earlier*:
    ``effective = current - delay``.
    """
    return current_minutes - delay_minutes


def _frame_status(segment_type: str) -> TrajectoryStatus:
    return "dwelling" if segment_type == "dwell" else "moving"


def _compute_geom_fraction(
    segment: PlannedMovementSegment,
    effective: float,
) -> float | None:
    """Return the geom_fraction for *effective* within *segment*.

    Returns ``None`` when either bounding fraction is missing — the caller
    must fall back to ``build_trajectory()``.
    """
    start_frac = (
        float(segment.start_geom_fraction)
        if segment.start_geom_fraction is not None
        else None
    )
    end_frac = (
        float(segment.end_geom_fraction)
        if segment.end_geom_fraction is not None
        else None
    )
    if start_frac is None or end_frac is None:
        return None

    abs_start = float(segment.absolute_start_minutes)
    abs_end = float(segment.absolute_end_minutes)

    if segment.segment_type == "dwell":
        # Position is pinned to the arrival (start) fraction for dwell.
        return max(0.0, min(1.0, start_frac))

    duration = abs_end - abs_start
    if duration <= 0:
        return max(0.0, min(1.0, end_frac))

    progress = max(0.0, min(1.0, (effective - abs_start) / duration))
    fraction = start_frac + (end_frac - start_frac) * progress
    # Clamp to the range [min, max] of the two fractions (handles reverse direction).
    lo = min(start_frac, end_frac)
    hi = max(start_frac, end_frac)
    return max(lo, min(hi, fraction))


def _speed_kmh(segment: PlannedMovementSegment, route_length_m: float) -> float:
    """Derive speed for a move segment."""
    if segment.segment_type == "dwell":
        return 0.0
    if segment.planned_speed_kmh is not None:
        return max(0.0, min(400.0, float(segment.planned_speed_kmh)))
    # Fall back to distance/time if available.
    start_dist = (
        float(segment.start_distance_m)
        if segment.start_distance_m is not None
        else None
    )
    end_dist = (
        float(segment.end_distance_m) if segment.end_distance_m is not None else None
    )
    abs_start = float(segment.absolute_start_minutes)
    abs_end = float(segment.absolute_end_minutes)
    duration_h = (abs_end - abs_start) / 60.0
    if duration_h > 0 and start_dist is not None and end_dist is not None:
        return max(0.0, min(400.0, abs(end_dist - start_dist) / 1000.0 / duration_h))
    return 0.0


# ---------------------------------------------------------------------------
# Anchors from movement plan segments
# ---------------------------------------------------------------------------


def _build_plan_anchors(
    *,
    segments: list[PlannedMovementSegment],
    schedules: Sequence[ScheduleStop],
    delay: int,
    current_minutes: float,
    now_unix_ms: int,
) -> list[TrajectoryAnchor]:
    """Build :class:`TrajectoryAnchor` from planned segment boundaries.

    Station names come from *schedules* matched by ``from_schedule_id`` /
    ``to_schedule_id``.  Segments without a name match are skipped.
    """
    # Build fast lookup: schedule.id → (station_name, station_id)
    sched_lookup: dict[int, tuple[str, int | None]] = {}
    for sched in schedules:
        if sched.id is None:
            continue
        sched_lookup[sched.id] = (station_name(sched), sched.station_id)

    anchors: list[TrajectoryAnchor] = []
    for seg in segments:
        abs_start = float(seg.absolute_start_minutes)
        abs_end = float(seg.absolute_end_minutes)

        frac_start = (
            float(seg.start_geom_fraction)
            if seg.start_geom_fraction is not None
            else None
        )
        frac_end = (
            float(seg.end_geom_fraction) if seg.end_geom_fraction is not None else None
        )
        if frac_start is None or frac_end is None:
            continue

        def _emit(
            abs_minutes: float,
            frac: float,
            event: str,
            schedule_id: int | None,
        ) -> None:
            if schedule_id is None:
                return
            entry = sched_lookup.get(int(schedule_id))
            if entry is None:
                return
            station_name, station_id = entry
            if not station_name:
                return
            adjusted = abs_minutes + delay
            offset_s = (adjusted - current_minutes) * 60
            anchors.append(
                TrajectoryAnchor(
                    t_ms=now_unix_ms + round(offset_s * 1000),
                    station_id=station_id,
                    station_name=station_name,
                    event=event,  # type: ignore[arg-type]
                    geom_fraction=round(frac, 6),
                    scheduled_minutes=int(abs_minutes),
                    adjusted_minutes=int(adjusted),
                    delay_minutes=delay,
                )
            )

        if seg.segment_type == "dwell":
            _emit(abs_start, frac_start, "arrival", seg.from_schedule_id)
            _emit(abs_end, frac_end, "departure", seg.to_schedule_id)
        else:
            _emit(abs_start, frac_start, "departure", seg.from_schedule_id)
            _emit(abs_end, frac_end, "arrival", seg.to_schedule_id)

    anchors.sort(key=lambda a: a.t_ms)
    # Deduplicate by (station_name, event) keeping the first occurrence.
    seen: set[tuple[str, str]] = set()
    unique: list[TrajectoryAnchor] = []
    for anchor in anchors:
        key = (anchor.station_name, anchor.event)
        if key not in seen:
            seen.add(key)
            unique.append(anchor)
    return unique


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def resolve_trajectory(
    *,
    planned_run: PlannedTrainRun,
    route_coords: list[list[float]],
    route_length_m: float,
    current_minutes: float,
    delay_minutes: int,
    train: TrainRef,
    schedules: list[ScheduleStop],
    route_segments: Sequence[RouteSegment] | None = None,
    topology_version: str | None = None,
    now_unix_ms: int | None = None,
    lookahead_seconds: int = DEFAULT_LOOKAHEAD_SECONDS,
    step_seconds: int = DEFAULT_STEP_SECONDS,
    route_line: geodesy.Polyline | None = None,
    live_state: LiveTrainState | None = None,
) -> Trajectory | None:
    """Return a :class:`Trajectory` from a precomputed movement plan, or ``None``.

    Returns ``None`` whenever the plan is unusable, geometry data is
    missing, or no active segment can be found — in all cases the caller
    should fall back to ``build_trajectory()``.

    Parameters
    ----------
    planned_run:
        The precomputed run (domain dataclass with ``.segments``).
    route_coords:
        ``[[lon, lat], ...]`` polyline for the route (already loaded from Redis).
    route_length_m:
        Pre-computed polyline length in metres.
    current_minutes:
        Wall-clock Bangkok time in absolute minutes (output of
        ``candidate_current_minutes``).
    delay_minutes:
        TTS delay in minutes.
    train:
        The train whose metadata is attached to the trajectory.
    schedules:
        Schedule entries in sequence order — used only for meta extraction
        (origin/destination/prev/next station names, ETA).
    route_segments:
        Optional edge-aligned segments for ``current_edge_id`` lookup.
    topology_version:
        Topology version string for ``TrajectoryMeta``.
    now_unix_ms:
        Override for ``time.time()`` in milliseconds (useful in tests).
    lookahead_seconds:
        How far ahead frames are generated.
    step_seconds:
        Spacing between consecutive frames.
    route_line:
        ``route_coords`` already measured, e.g. by a previous tick.
    """
    if not planned_run.is_usable():
        return None

    if not route_coords or len(route_coords) < 2 or not schedules:
        return None

    if route_length_m <= 0:
        return None

    if route_line is None:
        route_line = geodesy.Polyline(route_coords)
    lookahead = lookahead_seconds
    step = step_seconds

    now_ms = now_unix_ms if now_unix_ms is not None else int(_time.time() * 1000)
    effective = _effective_minutes(current_minutes, delay_minutes)

    segments = planned_run.segments
    physics = resolve_train_physics(train)
    track = build_track_profile(route_coords, route_length_m, route_segments)

    # ------------------------------------------------------------------ #
    # Build frames                                                         #
    # ------------------------------------------------------------------ #
    frames: list[TrajectoryFrame] = []
    step_count = lookahead // step + 1

    for i in range(step_count):
        step_effective = effective + i * step / 60.0
        step_unix_ms = now_ms + i * step * 1000

        seg = planned_run.find_segment(step_effective)
        if seg is None:
            if (
                planned_run.segments
                and step_effective < planned_run.segments[0].absolute_start_minutes
            ):
                seg = planned_run.segments[0]
            elif (
                planned_run.segments
                and step_effective > planned_run.segments[-1].absolute_end_minutes
            ):
                seg = planned_run.segments[-1]
            else:
                if i == 0:
                    return None
                break

        geom_fraction = _compute_geom_fraction(seg, step_effective)
        if geom_fraction is None:
            # Missing fraction data — cannot resolve; fall back.
            return None

        frames.append(
            make_frame(
                t_ms=step_unix_ms,
                geom_fraction=geom_fraction,
                route_line=route_line,
                route_length_m=route_length_m,
                track=track,
                physics=physics,
                speed_kmh=_speed_kmh(seg, route_length_m),
                forward=(seg.end_geom_fraction or 0.0)
                >= (seg.start_geom_fraction or 0.0),
                status=_frame_status(seg.segment_type),
            )
        )

    if not frames:
        return None

    # ------------------------------------------------------------------ #
    # Anchors                                                              #
    # ------------------------------------------------------------------ #
    anchors = _build_plan_anchors(
        segments=segments,
        schedules=schedules,
        delay=delay_minutes,
        current_minutes=current_minutes,
        now_unix_ms=now_ms,
    )

    active = planned_run.find_segment(effective)
    leg = (
        Leg(
            float(active.start_geom_fraction),
            float(active.end_geom_fraction),
        )
        if active is not None
        and active.start_geom_fraction is not None
        and active.end_geom_fraction is not None
        else None
    )
    return assemble_trajectory(
        TrajectoryInputs(
            train=train,
            schedules=schedules,
            current_minutes=current_minutes,
            delay=delay_minutes,
            now_ms=now_ms,
            topology_version=topology_version,
            route_segments=tuple(route_segments or ()),
            live_state=live_state,
        ),
        route_coords=route_coords,
        route_length_m=route_length_m,
        route_id=planned_run.route_id,
        frames=frames,
        anchors=anchors,
        leg=leg,
    )
