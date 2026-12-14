"""Timetable time arithmetic in Bangkok wall-clock minutes.

Timetable times are *absolute minutes*: minutes since midnight of the day the
service started, plus :data:`MINUTES_PER_DAY` per midnight crossed, so they
grow monotonically along an overnight run. Depends only on the
``ScheduleStop`` domain model; zero I/O apart from reading the wall clock.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from app.domain.reference import ScheduleStop

__all__ = [
    "BANGKOK",
    "MINUTES_PER_DAY",
    "absolute_minutes",
    "bangkok_now",
    "candidate_current_minutes",
    "get_arrival_departure_minutes",
    "get_current_time_minutes",
    "get_schedule_minutes",
    "get_stop_progress",
    "time_to_minutes",
]

#: The State Railway of Thailand runs on Bangkok time (UTC+7, no DST).
BANGKOK = ZoneInfo("Asia/Bangkok")
MINUTES_PER_DAY = 24 * 60


def bangkok_now() -> datetime:
    return datetime.now(UTC).astimezone(BANGKOK)


def time_to_minutes(t: time) -> int:
    """Convert a :class:`datetime.time` to minutes since midnight."""
    return t.hour * 60 + t.minute


def absolute_minutes(t: time, day_offset: int) -> int:
    """``t`` on the ``day_offset``-th day after the service started."""
    return time_to_minutes(t) + int(day_offset) * MINUTES_PER_DAY


def get_current_time_minutes() -> float:
    """Return current Bangkok time as fractional minutes since midnight.

    Uses ``now.second / 60`` so sub-minute movement is visible.
    """
    now = bangkok_now()
    return now.hour * 60 + now.minute + now.second / 60.0


def get_schedule_minutes(
    schedule: ScheduleStop,
    *,
    prefer_departure: bool,
) -> int | None:
    """Return the absolute minutes for a schedule entry, including day offsets.

    Absolute minutes means minutes-since-midnight *of the service start day*
    plus ``day_offset * MINUTES_PER_DAY`` for overnight trains.

    Args:
        schedule: A single :class:`ScheduleStop` row.
        prefer_departure: When ``True``, return departure time if available,
            falling back to arrival.  When ``False``, prefer arrival.

    Returns:
        Absolute minutes, or ``None`` if neither time is set.
    """
    arrival, departure = get_arrival_departure_minutes(schedule)
    if prefer_departure:
        return departure if departure is not None else arrival
    return arrival if arrival is not None else departure


def get_arrival_departure_minutes(
    schedule: ScheduleStop,
) -> tuple[int | None, int | None]:
    """Return absolute arrival/departure minutes for a stop, if available."""
    arrival = (
        absolute_minutes(schedule.arrival_time, schedule.arrival_day_offset)
        if schedule.arrival_time is not None
        else None
    )
    departure = (
        absolute_minutes(schedule.departure_time, schedule.departure_day_offset)
        if schedule.departure_time is not None
        else None
    )
    return arrival, departure


def candidate_current_minutes(
    schedules: list[ScheduleStop],
    current_minutes: float,
    delay: int = 0,
    *,
    weekday: int | None = None,
) -> float | None:
    """Match *current_minutes* against today's or yesterday's service window.

    Overnight trains (day_offset > 0) are matched against the *previous*
    calendar day as well, so a train departing at 23:50 and arriving at
    02:10 (+1) is still tracked after midnight.

    Args:
        schedules: Train schedule entries in sequence order.
        current_minutes: Current Bangkok time as fractional minutes since
            midnight (pre-computed by the caller so that tests can inject a
            fixed value via ``monkeypatch``).
        weekday: Bangkok weekday (Monday is 0) ``current_minutes`` belongs
            to; defaults to today's.

    Returns:
        The absolute-minutes value to compare against schedule times, or
        ``None`` if the train is not currently running.
    """
    first_departure = get_schedule_minutes(schedules[0], prefer_departure=True)
    last_arrival = get_schedule_minutes(schedules[-1], prefer_departure=False)
    if first_departure is None or last_arrival is None:
        return None

    # Expand the service window bounds to include the delay.
    # Note: If delay is negative (early), it expands the window earlier.
    # If delay is positive (late), it expands the window later.
    # We want to ensure the train is visible early and stays visible late.
    if delay > 0:
        last_arrival += delay
    elif delay < 0:
        first_departure += delay

    current_weekday = bangkok_now().weekday() if weekday is None else weekday

    overnight = any(
        s.arrival_day_offset > 0 or s.departure_day_offset > 0 for s in schedules
    )
    service_days = schedules[0].day_of_week

    # Check today first; then yesterday for overnight services.
    candidates: list[tuple[int, float]] = [(current_weekday, current_minutes)]
    if overnight:
        candidates.insert(
            0, ((current_weekday - 1) % 7, current_minutes + MINUTES_PER_DAY)
        )

    for service_weekday, absolute_minutes in candidates:
        if service_days and service_weekday not in service_days:
            continue
        if first_departure <= absolute_minutes <= last_arrival:
            return absolute_minutes
    return None


def get_stop_progress(
    schedule: ScheduleStop,
    index: int,
    total_stops: int,
    route_distance_km: float | None,
) -> float:
    """Resolve a stop's progress fraction (0.0–1.0) along the route.

    Priority order:
    1. ``schedule.route_distance_from_start_km / route_distance_km``.
    2. ``schedule.route_progress`` (stored explicitly).
    3. ``schedule.distance_from_origin_km / route_distance_km``.
    4. Linear interpolation by stop index.
    """
    if schedule.route_distance_from_start_km is not None and route_distance_km:
        return min(
            1.0,
            max(0.0, schedule.route_distance_from_start_km / route_distance_km),
        )
    if schedule.route_progress is not None:
        return float(schedule.route_progress)
    if schedule.distance_from_origin_km is not None and route_distance_km:
        return min(
            1.0,
            max(0.0, float(schedule.distance_from_origin_km) / route_distance_km),
        )
    if total_stops <= 1:
        return 0.0
    return index / (total_stops - 1)
