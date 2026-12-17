"""When a timetabled train runs: service days, next departures, running now.

A train's service day is the Bangkok calendar day its first stop departs.
``day_of_week`` on the first stop lists the service weekdays (Monday is 0);
an empty or missing list means every day. Times are absolute minutes from
midnight of the service day (see :mod:`app.domain.timetable.clock`), so an
overnight run ends after ``MINUTES_PER_DAY``. Pure: the caller passes "now".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.timetable.clock import BANGKOK, MINUTES_PER_DAY

__all__ = ["ServicePattern", "next_departures", "running_service_start"]

#: How far ahead ``next_departures`` looks. A train that runs at all runs at
#: least once a week, so two weeks always finds one.
LOOKAHEAD_DAYS = 14


@dataclass(frozen=True, slots=True)
class ServicePattern:
    """The timing of one timetabled run, independent of its date."""

    first_departure_minutes: int
    last_arrival_minutes: int
    service_days: frozenset[int] = frozenset()

    def runs_on(self, weekday: int) -> bool:
        return not self.service_days or weekday in self.service_days

    def start_on(self, day: datetime) -> datetime:
        """Departure of the run whose service day is ``day``'s date."""
        midnight = day.astimezone(BANGKOK).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return midnight + timedelta(minutes=self.first_departure_minutes)


def next_departures(
    pattern: ServicePattern, now: datetime, count: int = 1
) -> list[datetime]:
    """The next ``count`` departures from the first stop at or after ``now``."""
    now = now.astimezone(BANGKOK)
    found: list[datetime] = []
    for offset in range(LOOKAHEAD_DAYS + 1):
        day = now + timedelta(days=offset)
        if not pattern.runs_on(day.weekday()):
            continue
        start = pattern.start_on(day)
        if start >= now:
            found.append(start)
            if len(found) == count:
                break
    return found


def running_service_start(pattern: ServicePattern, now: datetime) -> datetime | None:
    """Departure of the run under way at ``now``, if one is.

    Looks back as many service days as the run spans, so an overnight train
    that left yesterday evening still counts as running after midnight.
    """
    now = now.astimezone(BANGKOK)
    span_days = max(0, pattern.last_arrival_minutes) // MINUTES_PER_DAY
    for back in range(span_days, -1, -1):
        day = now - timedelta(days=back)
        if not pattern.runs_on(day.weekday()):
            continue
        start = pattern.start_on(day)
        end = start + timedelta(
            minutes=pattern.last_arrival_minutes - pattern.first_departure_minutes
        )
        if start <= now <= end:
            return start
    return None
