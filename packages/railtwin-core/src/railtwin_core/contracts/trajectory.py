"""Trajectory wire contract.

A :class:`Trajectory` is the authoritative description of "where a train is now
and where it will be over the next few minutes". The simulation worker
publishes one per active train to Redis, the gateway streams them to browsers,
and the frontend interpolates the head position at ``now`` and places every
wagon by walking the polyline backwards in metres.

These models are the single definition shared by every service; the TypeScript
types in ``frontend/src/types/api.generated.ts`` are generated from them.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator

from railtwin_core.contracts._base import WireModel

TrajectoryStatus = Literal["moving", "dwelling", "arrived", "boarding"]


ConsistSource = Literal["estimate", "curated", "plan", "tts"]
ConsistBerthKind = Literal["seat", "sleeper", "mixed"]
ConsistCarRole = Literal[
    "locomotive",
    ConsistBerthKind,
    "passenger",
    "dining",
    "baggage",
    "crew",
    "power",
    "freight",
    "empty",
    "coach",
]


class Vehicle(WireModel):
    kind: ConsistCarRole
    position: int | None = Field(None, ge=1)
    bogey_name: str | None = Field(None, max_length=60)
    seats: int | None = Field(None, ge=0, strict=True)
    number: str | None = Field(None, max_length=20)
    travel_class: str | None = Field(None, max_length=12)
    aircon: bool | None = None
    label_en: str | None = Field(None, max_length=160)
    label_th: str | None = Field(None, max_length=160)
    changed: bool = False


ConsistCar = Vehicle


class FormationSnapshot(WireModel):
    """Provenance of a saved report. The service date may be unknown."""

    collected_at: datetime
    service_date: date | None = None
    catalog: Literal["current", "history", "schedule"]
    route: str | None = None


class Formation(WireModel):
    snapshot: FormationSnapshot | None = None
    runhash: str | None = Field(None, pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    source: ConsistSource = "estimate"
    latest_station: str | None = Field(None, max_length=160)
    vehicles: list[Vehicle] = Field(default_factory=list, max_length=100)
    notice_en: str | None = None
    notice_th: str | None = None

    @model_validator(mode="after")
    def check_source(self) -> Self:
        if bool(self.vehicles) == (self.source == "estimate"):
            raise ValueError("Only estimates may omit the vehicle list")
        return self


class ConsistSpec(WireModel):
    """Vehicle counts exclude locomotives. Lengths are catalogue estimates."""

    model_config = ConfigDict(frozen=True)

    locomotive_length_m: float = Field(..., gt=0)
    car_count: int = Field(..., ge=0)
    car_length_m: float = Field(..., gt=0)
    total_length_m: float = Field(..., ge=0)

    formation: Formation | None = None

    def with_formation(self, formation: Formation) -> Self:
        if not formation.vehicles:
            if self.formation is not None and self.formation.vehicles:
                return self.model_copy(
                    update={
                        "formation": self.formation.model_copy(
                            update={"runhash": formation.runhash}
                        )
                    }
                )
            return self.model_copy(update={"formation": formation})
        engines = sum(v.kind == "locomotive" for v in formation.vehicles)
        count = len(formation.vehicles) - engines
        return self.model_copy(
            update={
                "formation": formation,
                "car_count": count,
                "total_length_m": engines * self.locomotive_length_m
                + count * self.car_length_m,
            }
        )

    @classmethod
    def build(
        cls, *, locomotive_length_m: float, car_count: int, car_length_m: float
    ) -> ConsistSpec:
        """Create a consist and derive ``total_length_m`` server-side."""
        return cls(
            locomotive_length_m=locomotive_length_m,
            car_count=car_count,
            car_length_m=car_length_m,
            total_length_m=locomotive_length_m + car_count * car_length_m,
        )


class TrajectoryFrame(WireModel):
    """One sampled instant of a train's future motion."""

    model_config = ConfigDict(frozen=True)

    t_ms: int = Field(..., description="Unix timestamp in milliseconds (UTC).")
    lon: float = Field(..., ge=-180.0, le=180.0)
    lat: float = Field(..., ge=-90.0, le=90.0)
    geom_fraction: float = Field(
        ..., ge=0.0, le=1.0, description="0..1 fraction along the route polyline."
    )
    head_distance_m: float = Field(
        ..., ge=0.0, description="Distance from the polyline start to the head."
    )
    rotation_deg: float = Field(
        ..., ge=0.0, lt=360.0, description="Compass bearing, clockwise from North."
    )
    speed_kmh: float = Field(..., ge=0.0, le=400.0)
    elevation_m: float = Field(0.0, description="DEM-derived track elevation.")
    grade_permille: float = Field(0.0, description="Signed track grade in ‰.")
    speed_limit_kmh: float = Field(200.0, gt=0.0, le=400.0)
    status: TrajectoryStatus = "moving"


class TrajectoryAnchor(WireModel):
    """A timetable event (arrival or departure) on the frame timeline."""

    model_config = ConfigDict(frozen=True)

    t_ms: int
    station_id: int | None = None
    station_name: str
    event: Literal["arrival", "departure"]
    geom_fraction: float = Field(..., ge=0.0, le=1.0)
    lon: float | None = Field(
        None,
        ge=-180.0,
        le=180.0,
        description="Where the stop lies on the full route (route_coords is a window).",
    )
    lat: float | None = Field(None, ge=-90.0, le=90.0)
    scheduled_minutes: int
    adjusted_minutes: int
    delay_minutes: int


class TrajectoryMeta(WireModel):
    """Train-level metadata shipped alongside the frames."""

    model_config = ConfigDict(frozen=True)

    train_id: int
    train_number: str
    train_type: str
    train_name: str | None = None
    color: str = Field(..., description="Hex colour of the train type.")
    operator: str = "State Railway of Thailand"
    origin_station: str | None = None
    destination_station: str | None = None
    origin_station_th: str | None = None
    destination_station_th: str | None = None
    prev_station: str | None = None
    next_station: str | None = None
    next_station_th: str | None = None
    eta_next_ms: int | None = None
    delay_minutes: int = 0
    route_id: int | None = None
    route_progress_pct: float = Field(..., ge=0.0, le=100.0)
    segment_progress_pct: float = Field(..., ge=0.0, le=100.0)
    current_edge_id: int | None = None
    graph_from_station_id: int | None = None
    graph_to_station_id: int | None = None
    topology_version: str | None = None
    subtype_en: str | None = None
    subtype_th: str | None = None
    delay_cause_en: str | None = None
    delay_cause_th: str | None = None
    is_diverted: bool = False
    effective_origin_en: str | None = None
    effective_origin_th: str | None = None
    effective_destination_en: str | None = None
    effective_destination_th: str | None = None


class Trajectory(WireModel):
    """Full trajectory of one active train within its validity window."""

    train_id: int
    generated_at_ms: int
    valid_until_ms: int
    route_coords: list[tuple[float, float]] = Field(
        ...,
        min_length=2,
        description=(
            "The stretch of the route around the train: its frames plus its "
            "length and a margin. The whole route is served apart, per train."
        ),
    )
    route_window: tuple[float, float] = Field(
        (0.0, 1.0),
        description=(
            "geom_fraction of the full route at the first and the last point of "
            "route_coords; (0, 1) when route_coords is the whole route."
        ),
    )
    route_length_m: float = Field(..., ge=0.0, description="Length of the full route.")
    frames: list[TrajectoryFrame] = Field(..., min_length=1)
    anchors: list[TrajectoryAnchor] = Field(default_factory=list)
    consist: ConsistSpec
    meta: TrajectoryMeta
    bounds: tuple[float, float, float, float] = Field(
        ..., description="min_lon, min_lat, max_lon, max_lat (viewport filtering)."
    )

    @model_validator(mode="after")
    def _validity_window_is_ordered(self) -> Self:
        if self.valid_until_ms < self.generated_at_ms:
            raise ValueError("valid_until_ms must not precede generated_at_ms")
        start, end = self.route_window
        if not 0.0 <= start < end <= 1.0:
            raise ValueError("route_window must satisfy 0 <= start < end <= 1")
        return self


class TrainRoute(WireModel):
    """The whole route polyline of one active train.

    Trajectories carry only the stretch around the train; a client that
    highlights a selected train's route fetches this once.
    """

    train_id: int
    route_coords: list[tuple[float, float]] = Field(..., min_length=2)
    route_length_m: float = Field(..., ge=0.0)


class StopState(StrEnum):
    PASSED = "PASSED"
    BOARDING = "BOARDING"
    PENDING = "PENDING"


class StopSequenceItem(WireModel):
    """A timetable stop annotated with its live state."""

    station_name: str
    station_name_th: str | None = None
    sequence: int
    aimed_arrival_minutes: int | None = None
    aimed_departure_minutes: int | None = None
    arrival_day_offset: int = 0
    departure_day_offset: int = 0
    delay_minutes: int = 0
    platform: str | None = None
    gate: str | None = None
    state: StopState
