"""Real-time delays shift both the active window and the stop states."""

from __future__ import annotations

from datetime import time

from app.domain.reference import ScheduleStop, StationRef
from app.domain.timetable.clock import candidate_current_minutes
from app.domain.trajectory.schedule_builder import build_stop_sequence
from railtwin_core.contracts import LiveStopUpdate, LiveTrainState, StopState


def _stop(
    sequence: int,
    name: str,
    *,
    arrival: time | None = None,
    departure: time | None = None,
    code: str | None = None,
) -> ScheduleStop:
    station = (
        StationRef(id=sequence + 1, name=name, lon=100.5, lat=13.8, code=code)
        if code
        else None
    )
    return ScheduleStop(
        train_id=1,
        station_name=name,
        sequence=sequence,
        arrival_time=arrival,
        departure_time=departure,
        station=station,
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


def test_stop_sequence_applies_live_platforms_gates_and_stop_delays() -> None:
    schedules = [
        _stop(0, "Krung Thep Aphiwat", departure=time(20, 5), code="1000"),
        _stop(1, "Ayutthaya", arrival=time(21, 7), departure=time(21, 9), code="1031"),
    ]
    live = LiveTrainState(
        train_number="9",
        delay_minutes=4,
        stops=[
            LiveStopUpdate(
                station_code="1000",
                platform="2",
                gate="B",
                delay_minutes=0,
                departed=True,
            ),
            LiveStopUpdate(
                station_code="1031",
                platform="1",
                delay_minutes=17,
                at_station=True,
            ),
        ],
    )
    sequence = build_stop_sequence(
        schedules, delay=4, current_minutes=21 * 60 + 8, live_state=live
    )
    assert sequence[0].platform == "2"
    assert sequence[0].gate == "B"
    assert sequence[0].delay_minutes == 0
    assert sequence[0].state == StopState.PASSED
    assert sequence[1].platform == "1"
    assert sequence[1].delay_minutes == 17
    assert sequence[1].state == StopState.BOARDING
