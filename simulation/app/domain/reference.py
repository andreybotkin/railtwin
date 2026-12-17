"""Typed, persistence-free reference objects consumed by the simulation core.

The pure computation modules (trajectory building, movement-plan resolution,
physics) operate on these dataclasses only. They are hydrated from the Redis
read model by :mod:`app.repositories.reference_snapshot`, so the domain never sees ORM
instances, PostGIS geometries or loosely typed dictionaries.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from datetime import time

DEFAULT_OPERATOR = "State Railway of Thailand"


@dataclass(frozen=True, slots=True)
class StationRef:
    """A station position in WGS84 (longitude, latitude)."""

    id: int
    name: str
    lon: float
    lat: float
    name_th: str | None = None
    code: str | None = None


@dataclass(frozen=True, slots=True)
class TrainRef:
    """A train service and its (optional) physical parameters."""

    id: int
    train_number: str
    train_type: str
    name: str | None = None
    operator: str = DEFAULT_OPERATOR
    current_route_id: int | None = None
    capacity: int | None = None
    locomotive_mass_t: float | None = None
    rolling_stock_mass_t: float | None = None
    horsepower: float | None = None
    max_tractive_effort_kn: float | None = None
    max_brake_deceleration_mps2: float | None = None
    max_speed_kmh: float | None = None
    passenger_load: int | None = None
    passenger_mass_kg: float | None = None
    service_notes: dict[str, Any] | None = None


@dataclass(slots=True)
class ScheduleStop:
    """One timetable stop of a train.

    ``*_day_offset`` counts midnight crossings since the origin departure, so
    ``minutes + offset * 1440`` is monotonic along an overnight service.
    """

    train_id: int
    station_name: str
    sequence: int
    arrival_time: time | None = None
    departure_time: time | None = None
    arrival_day_offset: int = 0
    departure_day_offset: int = 0
    id: int | None = None
    station_id: int | None = None
    route_station_id: int | None = None
    day_of_week: list[int] | None = None
    platform: str | None = None
    distance_from_origin_km: float | None = None
    route_progress: float | None = None
    # Distance of the stop from the start of its route (from ``route_stations``).
    route_distance_from_start_km: float | None = None
    station: StationRef | None = None
