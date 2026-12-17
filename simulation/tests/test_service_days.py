"""Service days, next departures and running-now of a timetabled run."""

from datetime import datetime

from app.domain.timetable.clock import BANGKOK
from app.domain.timetable.service_days import (
    ServicePattern,
    next_departures,
    running_service_start,
)

# Thursday 2026-12-17, 10:00 Bangkok.
THURSDAY_10 = datetime(2026, 12, 17, 10, 0, tzinfo=BANGKOK)
DAILY_0830 = ServicePattern(8 * 60 + 30, 12 * 60)
# Leaves 22:00, arrives 06:00 the next day.
OVERNIGHT = ServicePattern(22 * 60, 24 * 60 + 6 * 60)


def test_daily_train_departs_tomorrow_once_today_has_gone() -> None:
    (departure,) = next_departures(DAILY_0830, THURSDAY_10)

    assert departure == datetime(2026, 12, 18, 8, 30, tzinfo=BANGKOK)


def test_next_departures_skip_days_without_service() -> None:
    weekends = ServicePattern(8 * 60 + 30, 12 * 60, frozenset({5, 6}))

    departures = next_departures(weekends, THURSDAY_10, count=3)

    assert [d.date().isoformat() for d in departures] == [
        "2026-12-19",
        "2026-12-20",
        "2026-12-26",
    ]


def test_departure_later_today_comes_first() -> None:
    (departure,) = next_departures(OVERNIGHT, THURSDAY_10)

    assert departure == datetime(2026, 12, 17, 22, 0, tzinfo=BANGKOK)


def test_running_now_inside_the_service_window() -> None:
    start = running_service_start(DAILY_0830, THURSDAY_10)

    assert start == datetime(2026, 12, 17, 8, 30, tzinfo=BANGKOK)
    assert running_service_start(DAILY_0830, THURSDAY_10.replace(hour=13)) is None


def test_overnight_run_counts_as_running_after_midnight() -> None:
    friday_2am = datetime(2026, 12, 18, 2, 0, tzinfo=BANGKOK)

    start = running_service_start(OVERNIGHT, friday_2am)

    assert start == datetime(2026, 12, 17, 22, 0, tzinfo=BANGKOK)


def test_overnight_run_respects_the_service_day_it_left_on() -> None:
    # Runs only on Wednesdays: the Thursday-night run does not exist.
    wednesdays = ServicePattern(22 * 60, 30 * 60, frozenset({2}))

    assert (
        running_service_start(wednesdays, datetime(2026, 12, 18, 2, 0, tzinfo=BANGKOK))
        is None
    )
    assert running_service_start(
        wednesdays, datetime(2026, 12, 17, 2, 0, tzinfo=BANGKOK)
    )
