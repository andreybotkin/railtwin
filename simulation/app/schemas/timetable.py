"""Planned movement of timetabled trains, whether or not they run right now.

The live map only knows trains under way; these schemas describe every train
in the timetable: when it runs, where it stops and the track it follows.
Times are Bangkok wall-clock ``HH:MM`` with a day offset from the service day.
"""

from datetime import datetime

from pydantic import Field

from railtwin_core.contracts import WireModel


class TimetableStation(WireModel):
    """A station as the timetable names it, with the resolved station if any."""

    station_id: int | None = None
    name: str
    name_th: str | None = None
    code: str | None = None


class TimetableSummary(WireModel):
    """One train in the catalogue: enough to find it and see when it runs."""

    train_id: int
    train_number: str
    train_type: str
    name: str | None = None
    origin: TimetableStation | None = None
    destination: TimetableStation | None = None
    departure_time: str | None = Field(
        None, description="Departure from the first stop, HH:MM Bangkok time"
    )
    arrival_time: str | None = Field(
        None, description="Arrival at the last stop, HH:MM Bangkok time"
    )
    arrival_day_offset: int = Field(
        0, ge=0, description="Days after the departure day the train arrives"
    )
    duration_minutes: int | None = Field(None, ge=0)
    days_of_week: list[int] | None = Field(
        None, description="Service weekdays, 0=Monday; null means daily"
    )
    stop_count: int = Field(0, ge=0)
    distance_km: float | None = Field(None, ge=0)
    running_now: bool = Field(
        False, description="A run of this train is under way by the timetable"
    )
    next_departure: datetime | None = Field(
        None, description="Next departure from the first stop (Bangkok time)"
    )


class TimetableCatalogResponse(WireModel):
    """Every timetabled train, ordered by train number."""

    generated_at: datetime
    items: list[TimetableSummary]


class TimetableStop(WireModel):
    """One stop of the planned run."""

    sequence: int
    station: TimetableStation
    lon: float | None = None
    lat: float | None = None
    arrival_time: str | None = None
    departure_time: str | None = None
    arrival_day_offset: int = Field(0, ge=0)
    departure_day_offset: int = Field(0, ge=0)
    distance_km: float | None = Field(
        None, ge=0, description="Distance along the route from the first stop"
    )
    platform: str | None = None


class TimetableDetailResponse(TimetableSummary):
    """The planned movement of one train: stops, track and coming runs."""

    stops: list[TimetableStop]
    route_coords: list[list[float]] = Field(
        default_factory=list,
        description="[lon, lat] polyline of the track; empty when unresolved",
    )
    route_valid: bool = Field(
        False, description="The track was resolved through the rail network"
    )
    next_departures: list[datetime] = Field(
        default_factory=list, description="The coming departures, soonest first"
    )
    source_url: str | None = None
