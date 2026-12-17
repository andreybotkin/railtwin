"""JSON payloads of the snapshot: built from ORM rows, read back as domain objects.

The loader turns PostgreSQL rows into these payloads; the reader hands them
to API services as dictionaries and to the simulation core as the typed
objects of :mod:`app.domain` (``*_to_domain``).
"""

from __future__ import annotations

import json
import re
from datetime import time
from typing import TYPE_CHECKING, Any, cast

from app.domain.movement_plan import PlannedMovementSegment, PlannedTrainRun
from app.domain.reference import DEFAULT_OPERATOR, ScheduleStop, StationRef, TrainRef

if TYPE_CHECKING:
    from railtwin_core import db
    from railtwin_core.db import Route, Schedule, Station, Train

TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), default=str)


def json_loads[T](value: str | bytes | None, default: T) -> T:
    """Decode a JSON payload; the caller states the expected shape via ``default``."""
    if not value:
        return default
    return cast("T", json.loads(value))


def to_float(value: Any) -> float | None:
    if value is None:
        return None
    return float(value)


def time_to_str(value: time | None) -> str | None:
    return value.isoformat() if value is not None else None


def time_from_str(value: str | None) -> time | None:
    return time.fromisoformat(value) if value else None


def normalise_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(TOKEN_RE.findall(value.lower()))


def station_search_tokens(payload: dict[str, Any]) -> set[str]:
    tokens: set[str] = set()
    for field in ("name", "name_th", "code", "city", "province"):
        tokens.update(TOKEN_RE.findall(str(payload.get(field, "")).lower()))
    return {token for token in tokens if token}


def as_text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


def serialize_movement_plan(run: db.PlannedTrainRun) -> dict[str, Any]:
    """Serialise a :class:`PlannedTrainRun` ORM instance for Redis storage."""
    segments = []
    for seg in sorted(
        run.segments or [],
        key=lambda s: s.sequence,
    ):
        segments.append(
            {
                "id": int(seg.id),
                "sequence": int(seg.sequence),
                "segment_type": seg.segment_type,
                "from_station_id": (
                    int(seg.from_station_id)
                    if seg.from_station_id is not None
                    else None
                ),
                "to_station_id": (
                    int(seg.to_station_id) if seg.to_station_id is not None else None
                ),
                "from_schedule_id": (
                    int(seg.from_schedule_id)
                    if seg.from_schedule_id is not None
                    else None
                ),
                "to_schedule_id": (
                    int(seg.to_schedule_id) if seg.to_schedule_id is not None else None
                ),
                "start_time_minutes": int(seg.start_time_minutes),
                "end_time_minutes": int(seg.end_time_minutes),
                "start_day_offset": int(seg.start_day_offset),
                "end_day_offset": int(seg.end_day_offset),
                "absolute_start_minutes": int(seg.absolute_start_minutes),
                "absolute_end_minutes": int(seg.absolute_end_minutes),
                "start_distance_m": (
                    float(seg.start_distance_m)
                    if seg.start_distance_m is not None
                    else None
                ),
                "end_distance_m": (
                    float(seg.end_distance_m)
                    if seg.end_distance_m is not None
                    else None
                ),
                "start_geom_fraction": (
                    float(seg.start_geom_fraction)
                    if seg.start_geom_fraction is not None
                    else None
                ),
                "end_geom_fraction": (
                    float(seg.end_geom_fraction)
                    if seg.end_geom_fraction is not None
                    else None
                ),
                "start_edge_id": (
                    int(seg.start_edge_id) if seg.start_edge_id is not None else None
                ),
                "end_edge_id": (
                    int(seg.end_edge_id) if seg.end_edge_id is not None else None
                ),
                "planned_speed_kmh": (
                    float(seg.planned_speed_kmh)
                    if seg.planned_speed_kmh is not None
                    else None
                ),
                "quality_score": (
                    float(seg.quality_score) if seg.quality_score is not None else None
                ),
                "warnings": seg.warnings or [],
            }
        )
    return {
        "id": int(run.id),
        "train_id": int(run.train_id),
        "route_id": int(run.route_id),
        "service_date": str(run.service_date) if run.service_date else None,
        "service_pattern": run.service_pattern,
        "plan_version": run.plan_version,
        "topology_version": run.topology_version,
        "quality_score": (
            float(run.quality_score) if run.quality_score is not None else None
        ),
        "status": run.status,
        "warnings": run.warnings or [],
        "segments": segments,
    }


def movement_plan_to_domain(payload: dict[str, Any]) -> PlannedTrainRun:
    """Reconstruct a :class:`PlannedTrainRun` domain object from a Redis payload."""
    segments = []
    for seg in payload.get("segments", []):
        segments.append(
            PlannedMovementSegment(
                id=seg.get("id"),
                planned_run_id=payload["id"],
                sequence=int(seg["sequence"]),
                segment_type=seg["segment_type"],
                from_station_id=seg.get("from_station_id"),
                to_station_id=seg.get("to_station_id"),
                from_schedule_id=seg.get("from_schedule_id"),
                to_schedule_id=seg.get("to_schedule_id"),
                start_time_minutes=float(seg["start_time_minutes"]),
                end_time_minutes=float(seg["end_time_minutes"]),
                start_day_offset=int(seg["start_day_offset"]),
                end_day_offset=int(seg["end_day_offset"]),
                start_distance_m=seg.get("start_distance_m"),
                end_distance_m=seg.get("end_distance_m"),
                start_geom_fraction=seg.get("start_geom_fraction"),
                end_geom_fraction=seg.get("end_geom_fraction"),
                start_edge_id=seg.get("start_edge_id"),
                end_edge_id=seg.get("end_edge_id"),
                planned_speed_kmh=seg.get("planned_speed_kmh"),
                quality_score=seg.get("quality_score"),
                warnings=seg.get("warnings") or [],
            )
        )
    return PlannedTrainRun(
        id=payload.get("id"),
        train_id=int(payload["train_id"]),
        route_id=int(payload["route_id"]),
        service_date=payload.get("service_date"),
        plan_version=str(payload.get("plan_version") or ""),
        topology_version=payload.get("topology_version") or "",
        quality_score=payload.get("quality_score"),
        status=payload.get("status", "invalid"),
        warnings=payload.get("warnings") or [],
        segments=segments,
    )


def serialize_station(station: Station) -> dict[str, Any]:
    geojson: dict[str, Any] = json_loads(station.location_geojson, {})
    return {
        "id": int(station.id),
        "name": station.name,
        "name_th": station.name_th,
        "code": station.code,
        "city": station.city,
        "province": station.province,
        "facilities": station.facilities,
        "location": {
            "type": "Point",
            "coordinates": geojson.get("coordinates", [0, 0]),
        },
        "created_at": station.created_at.isoformat(),
        "updated_at": station.updated_at.isoformat(),
    }


def serialize_route(route: Route, geojson: str | None) -> dict[str, Any]:
    line_geometry = json_loads(geojson, None)
    stations = []
    for route_station in sorted(
        route.route_stations or [], key=lambda item: item.sequence
    ):
        station = route_station.station
        stations.append(
            {
                "id": int(station.id),
                "name": station.name,
                "code": station.code,
                "sequence": int(route_station.sequence),
                "distance_from_start": to_float(route_station.distance_from_start),
                "route_station_id": int(route_station.id),
            }
        )
    return {
        "id": int(route.id),
        "name": route.name,
        "name_th": route.name_th,
        "route_type": route.route_type,
        "distance_km": to_float(route.distance_km),
        "color": route.color,
        "line_geometry": line_geometry,
        "stations": stations,
        "created_at": route.created_at.isoformat(),
    }


def serialize_train(train: Train) -> dict[str, Any]:
    current_route = None
    if train.current_route is not None:
        current_route = {
            "id": int(train.current_route.id),
            "name": train.current_route.name,
            "route_type": train.current_route.route_type,
            "color": train.current_route.color,
        }
    return {
        "id": int(train.id),
        "train_number": train.train_number,
        "train_type": train.train_type,
        "name": train.name,
        "capacity": train.capacity,
        "locomotive_mass_t": to_float(train.locomotive_mass_t),
        "rolling_stock_mass_t": to_float(train.rolling_stock_mass_t),
        "horsepower": to_float(train.horsepower),
        "max_tractive_effort_kn": to_float(train.max_tractive_effort_kn),
        "max_brake_deceleration_mps2": to_float(train.max_brake_deceleration_mps2),
        "max_speed_kmh": to_float(train.max_speed_kmh),
        "passenger_load": train.passenger_load,
        "passenger_mass_kg": to_float(train.passenger_mass_kg),
        "operator": train.operator,
        "source": train.source,
        "source_url": train.source_url,
        "service_notes": train.service_notes,
        "current_route_id": train.current_route_id,
        "current_route": current_route,
        "created_at": train.created_at.isoformat(),
    }


def serialize_schedule(
    schedule: Schedule,
    *,
    route_station_distances: dict[int, float | None],
) -> dict[str, Any]:
    train_summary = None
    if schedule.train is not None:
        train_summary = {
            "id": int(schedule.train.id),
            "train_number": schedule.train.train_number,
            "train_type": schedule.train.train_type,
            "name": schedule.train.name,
        }
    station_summary = None
    if schedule.station is not None:
        station_summary = {
            "id": int(schedule.station.id),
            "name": schedule.station.name,
            "name_th": schedule.station.name_th,
            "code": schedule.station.code,
            "location": schedule.station.location_geojson,
        }
    route_station_distance = None
    if schedule.route_station_id is not None:
        route_station_distance = route_station_distances.get(
            int(schedule.route_station_id)
        )
    return {
        "id": int(schedule.id),
        "train_id": int(schedule.train_id),
        "station_id": (
            int(schedule.station_id) if schedule.station_id is not None else None
        ),
        "station_name": schedule.station_name,
        "arrival_time": time_to_str(schedule.arrival_time),
        "departure_time": time_to_str(schedule.departure_time),
        "arrival_day_offset": int(schedule.arrival_day_offset),
        "departure_day_offset": int(schedule.departure_day_offset),
        "day_of_week": schedule.day_of_week,
        "platform": schedule.platform,
        "sequence": int(schedule.sequence),
        "route_station_id": (
            int(schedule.route_station_id)
            if schedule.route_station_id is not None
            else None
        ),
        "route_station_distance_from_start": route_station_distance,
        "distance_from_origin_km": to_float(schedule.distance_from_origin_km),
        "route_progress": to_float(schedule.route_progress),
        "train": train_summary,
        "station": station_summary,
    }


def schedule_sort_key(payload: dict[str, Any]) -> tuple[int, int, int]:
    departure = time_from_str(payload.get("departure_time"))
    arrival = time_from_str(payload.get("arrival_time"))
    preferred = departure or arrival or time(0, 0)
    offset = (
        int(payload.get("departure_day_offset") or 0)
        if departure is not None
        else int(payload.get("arrival_day_offset") or 0)
    )
    return (
        offset,
        preferred.hour * 60 + preferred.minute,
        int(payload.get("sequence") or 0),
    )


def train_payload_to_domain(payload: dict[str, Any]) -> TrainRef:
    """Hydrate a Redis train payload into a typed :class:`TrainRef`."""
    return TrainRef(
        id=int(payload["id"]),
        train_number=str(payload["train_number"]),
        train_type=str(payload["train_type"]),
        name=payload.get("name"),
        operator=payload.get("operator") or DEFAULT_OPERATOR,
        current_route_id=payload.get("current_route_id"),
        capacity=payload.get("capacity"),
        locomotive_mass_t=to_float(payload.get("locomotive_mass_t")),
        rolling_stock_mass_t=to_float(payload.get("rolling_stock_mass_t")),
        horsepower=to_float(payload.get("horsepower")),
        max_tractive_effort_kn=to_float(payload.get("max_tractive_effort_kn")),
        max_brake_deceleration_mps2=to_float(
            payload.get("max_brake_deceleration_mps2")
        ),
        max_speed_kmh=to_float(payload.get("max_speed_kmh")),
        passenger_load=payload.get("passenger_load"),
        passenger_mass_kg=to_float(payload.get("passenger_mass_kg")),
        service_notes=(
            notes if isinstance((notes := payload.get("service_notes")), dict) else None
        ),
    )


def station_payload_to_domain(payload: dict[str, Any]) -> StationRef | None:
    location: dict[str, Any] = json_loads(payload.get("location"), {})
    coordinates = location.get("coordinates") if isinstance(location, dict) else None
    if not coordinates or len(coordinates) < 2:
        return None
    return StationRef(
        id=int(payload["id"]),
        name=str(payload["name"]),
        lon=float(coordinates[0]),
        lat=float(coordinates[1]),
        name_th=payload.get("name_th"),
        code=payload.get("code"),
    )


def schedule_payloads_to_domain(payloads: list[dict[str, Any]]) -> list[ScheduleStop]:
    """Hydrate Redis schedule payloads into sequence-ordered :class:`ScheduleStop`."""
    schedules: list[ScheduleStop] = []
    for payload in payloads:
        station_payload = payload.get("station")
        schedules.append(
            ScheduleStop(
                id=int(payload["id"]),
                train_id=int(payload["train_id"]),
                station_id=payload.get("station_id"),
                station_name=str(payload["station_name"]),
                arrival_time=time_from_str(payload.get("arrival_time")),
                departure_time=time_from_str(payload.get("departure_time")),
                arrival_day_offset=int(payload.get("arrival_day_offset") or 0),
                departure_day_offset=int(payload.get("departure_day_offset") or 0),
                day_of_week=payload.get("day_of_week"),
                platform=payload.get("platform"),
                sequence=int(payload.get("sequence") or 0),
                route_station_id=payload.get("route_station_id"),
                distance_from_origin_km=to_float(
                    payload.get("distance_from_origin_km")
                ),
                route_progress=to_float(payload.get("route_progress")),
                route_distance_from_start_km=to_float(
                    payload.get("route_station_distance_from_start")
                ),
                station=(
                    station_payload_to_domain(station_payload)
                    if station_payload is not None
                    else None
                ),
            )
        )
    schedules.sort(key=lambda item: item.sequence)
    return schedules
