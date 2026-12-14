"""Pydantic schemas for Schedule models.

This module defines request and response schemas for schedule-related
API endpoints with proper validation and serialization.
"""

from __future__ import annotations

from datetime import time

from pydantic import ConfigDict, Field, field_validator, model_validator

from app.schemas.station import StationSummary
from app.schemas.train import TrainSummary
from railtwin_core.contracts import WireModel


class ScheduleBase(WireModel):
    """Base schema for Schedule.

    Attributes:
        arrival_time: Scheduled arrival time (HH:MM:SS format).
        departure_time: Scheduled departure time (HH:MM:SS format).
        day_of_week: Days when schedule is active (0=Monday, 6=Sunday).
        platform: Platform number/name.
        sequence: Order of stop in train's schedule.
    """

    station_name: str | None = Field(None, max_length=255)
    arrival_time: time | None = None
    departure_time: time | None = None
    arrival_day_offset: int = Field(default=0, ge=0)
    departure_day_offset: int = Field(default=0, ge=0)
    day_of_week: list[int] | None = Field(
        default=[0, 1, 2, 3, 4, 5, 6],
        description="Days when active: 0=Monday, 6=Sunday",
    )
    platform: str | None = Field(None, max_length=10)
    sequence: int = Field(default=0, ge=0)
    route_station_id: int | None = Field(None, ge=1)
    distance_from_origin_km: float | None = Field(None, ge=0)
    route_progress: float | None = Field(None, ge=0, le=1)

    @field_validator("day_of_week", mode="before")
    @classmethod
    def validate_day_of_week(cls, v: list[int] | None) -> list[int] | None:
        """Validate day_of_week values are in range 0-6."""
        if v is None:
            return v
        for day in v:
            if not 0 <= day <= 6:
                raise ValueError("day_of_week values must be between 0 and 6")
        return v

    @model_validator(mode="after")
    def validate_day_offsets(self) -> ScheduleBase:
        """Ensure departure offset cannot precede arrival offset."""
        if self.departure_day_offset < self.arrival_day_offset:
            msg = "departure_day_offset must not precede arrival_day_offset"
            raise ValueError(msg)
        return self


class ScheduleResponse(ScheduleBase):
    """Schema for schedule response.

    Includes all schedule fields plus related data.

    Attributes:
        id: Schedule ID.
        train_id: Train ID.
        station_id: Station ID.
        train: Train information.
        station: Station information.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    train_id: int
    station_id: int | None
    train: TrainSummary | None = None
    station: StationSummary | None = None
    origin: StationSummary | None = Field(
        None,
        description=(
            "First stop of the train's run; set on station schedules, where it "
            "tells the direction of each service."
        ),
    )
    destination: StationSummary | None = Field(
        None,
        description="Last stop of the train's run; set on station schedules.",
    )
    previous_station: StationSummary | None = Field(
        None,
        description=(
            "The stop the train comes from; set on station schedules, None at "
            "its origin."
        ),
    )
    next_station: StationSummary | None = Field(
        None,
        description=(
            "The stop the train goes on to; set on station schedules, None at "
            "its destination. Its side of the line is the service's direction."
        ),
    )


class ScheduleListResponse(WireModel):
    """Schema for paginated schedule list response.

    Attributes:
        items: List of schedules.
        total: Total number of schedules.
        page: Current page number.
        size: Page size.
        pages: Total number of pages.
    """

    items: list[ScheduleResponse]
    total: int
    page: int
    size: int
    pages: int


class TrainScheduleResponse(WireModel):
    """Schema for a train's complete schedule.

    Attributes:
        train: Train information.
        stops: List of scheduled stops in order.
    """

    train: TrainSummary
    stops: list[ScheduleResponse]


class StationScheduleResponse(WireModel):
    """Schema for a station's departures/arrivals.

    Attributes:
        station: Station information.
        schedules: List of schedules at this station.
    """

    station: StationSummary
    schedules: list[ScheduleResponse]
