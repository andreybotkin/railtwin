"""Real-time delays shift both the active window and the stop states."""

from __future__ import annotations

from datetime import time

from app.domain.reference import ScheduleStop
from app.domain.timetable.clock import candidate_current_minutes
from app.domain.trajectory.schedule_builder import build_stop_sequence
from railtwin_core.contracts import StopState


def _stop(
    sequence: int,
    name: str,
    *,
    arrival: time | None = None,
    departure: time | None = None,
) -> ScheduleStop:
    return ScheduleStop(
        train_id=1,
        station_name=name,
        sequence=sequence,
        arrival_time=arrival,
        departure_time=departure,
    )


def test_train_running_early_is_active_before_its_scheduled_start() -> None:
    schedules = [
        _stop(0, "Bangkok", departure=time(10, 0)),
        _stop(1, "Ayutthaya", arrival=time(12, 0)),
    ]

    current = candidate_current_minutes(schedules, 9 * 60 + 55, delay=-10)

    assert current == 9 * 60 + 55


def test_station_is_boarding_during_a_delayed_dwell() -> None:
    schedules = [
        _stop(0, "Bangkok", departure=time(10, 0)),
        _stop(1, "Ayutthaya", arrival=time(11, 0), departure=time(11, 5)),
    ]

    sequence = build_stop_sequence(schedules, delay=2, current_minutes=11 * 60 + 4)

    states = {item.station_name: item.state for item in sequence}
    assert states == {"Bangkok": StopState.PASSED, "Ayutthaya": StopState.BOARDING}
    assert all(item.delay_minutes == 2 for item in sequence)
