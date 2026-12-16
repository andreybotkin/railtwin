"""Build a train-specific track polyline from the station graph.

A timetable is not necessarily contained by one canonical KML LineString: many
services enter or leave a branch.  This module resolves every consecutive stop
pair through the directed physical graph and concatenates the resulting edges.

The result is a :class:`TrainGeometry`. Its ``to_payload``/``from_payload``
pair is the JSON shape stored in the Redis read model; everything inside the
domain works with the typed objects.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from app.domain.timetable.clock import MINUTES_PER_DAY

if TYPE_CHECKING:
    from collections.abc import Mapping


def _optional_int(value: Any) -> int | None:
    return int(value) if value is not None else None


@dataclass(frozen=True, slots=True)
class ElevationSample:
    """Track elevation ``offset_m`` metres into a route segment."""

    offset_m: float
    elevation_m: float


@dataclass(frozen=True, slots=True)
class LocalSpeedZone:
    """A speed restriction within one segment, in metres from its start.

    ``end_m`` of ``None`` runs to the end of the segment.
    """

    start_m: float
    end_m: float | None
    max_speed_kmh: float


@dataclass(frozen=True, slots=True)
class RouteSegment:
    """One graph edge of a train's route, positioned along the route."""

    edge_id: int | None
    from_station_id: int | None
    to_station_id: int | None
    start_km: float
    end_km: float
    max_speed_kmh: float | None = None
    elevation_profile: tuple[ElevationSample, ...] = ()
    speed_limit_zones: tuple[LocalSpeedZone, ...] = ()

    def contains_km(self, km: float, *, tolerance: float = 1e-6) -> bool:
        return self.start_km - tolerance <= km <= self.end_km + tolerance

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> RouteSegment:
        start_km = float(payload.get("start_km") or 0.0)
        samples: list[ElevationSample] = []
        for point in payload.get("elevation_profile") or []:
            if isinstance(point, dict):
                offset, elevation = (
                    point.get("distance_m") or 0.0,
                    point.get("elevation_m"),
                )
            else:
                offset, elevation = point[0], point[1]
            if elevation is not None:
                samples.append(ElevationSample(float(offset), float(elevation)))
        zones = tuple(
            LocalSpeedZone(
                start_m=float(zone.get("start_m") or 0.0),
                end_m=float(zone["end_m"]) if zone.get("end_m") else None,
                max_speed_kmh=float(zone.get("max_speed_kmh") or 0.0),
            )
            for zone in payload.get("speed_limit_zones") or []
        )
        limit = payload.get("max_speed_kmh")
        return cls(
            edge_id=int(payload.get("edge_id") or 0) or None,
            from_station_id=_optional_int(payload.get("from_station_id")),
            to_station_id=_optional_int(payload.get("to_station_id")),
            start_km=start_km,
            end_km=float(payload.get("end_km") or start_km),
            max_speed_kmh=float(limit) if limit is not None else None,
            elevation_profile=tuple(samples),
            speed_limit_zones=zones,
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "edge_id": self.edge_id,
            "from_station_id": self.from_station_id,
            "to_station_id": self.to_station_id,
            "start_km": self.start_km,
            "end_km": self.end_km,
            "length_km": self.end_km - self.start_km,
            "max_speed_kmh": self.max_speed_kmh,
            "elevation_profile": [
                {"distance_m": s.offset_m, "elevation_m": s.elevation_m}
                for s in self.elevation_profile
            ],
            "speed_limit_zones": [
                {
                    "start_m": z.start_m,
                    "end_m": z.end_m,
                    "max_speed_kmh": z.max_speed_kmh,
                }
                for z in self.speed_limit_zones
            ],
        }


def find_segment(segments: tuple[RouteSegment, ...], km: float) -> RouteSegment | None:
    """The first segment containing the route position ``km``."""
    return next((segment for segment in segments if segment.contains_km(km)), None)


@dataclass(frozen=True, slots=True)
class StopPosition:
    """Where a timetable stop lies along the train's route."""

    schedule_id: int | None
    sequence: int | None
    station_id: int | None
    distance_m: float

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> StopPosition:
        return cls(
            schedule_id=_optional_int(payload.get("schedule_id")),
            sequence=_optional_int(payload.get("sequence")),
            station_id=_optional_int(payload.get("station_id")),
            distance_m=float(payload.get("distance_m") or 0.0),
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "schedule_id": self.schedule_id,
            "sequence": self.sequence,
            "station_id": self.station_id,
            "distance_m": self.distance_m,
        }


@dataclass(frozen=True, slots=True)
class TrainGeometry:
    """The track a train follows for its whole timetable.

    An invalid geometry carries no coordinates, so the simulation can never
    fall back to an unrelated whole-line route; ``issues`` says why.
    """

    valid: bool
    coords: list[list[float]] = field(default_factory=list)
    distance_km: float | None = None
    segments: tuple[RouteSegment, ...] = ()
    stop_positions: tuple[StopPosition, ...] = ()
    issues: tuple[dict[str, Any], ...] = ()
    source: str = "station_graph"

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> TrainGeometry:
        if not payload:
            return cls(valid=False, issues=({"code": "missing_geometry"},))
        distance = payload.get("distance_km")
        return cls(
            valid=bool(payload.get("valid")),
            coords=list(payload.get("coords") or []),
            distance_km=float(distance) if distance is not None else None,
            segments=tuple(
                RouteSegment.from_payload(item)
                for item in payload.get("segments") or []
            ),
            stop_positions=tuple(
                StopPosition.from_payload(item)
                for item in payload.get("stop_positions") or []
            ),
            issues=tuple(payload.get("issues") or ()),
            source=str(payload.get("source") or "station_graph"),
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "coords": self.coords,
            "distance_km": self.distance_km,
            "segments": [segment.to_payload() for segment in self.segments],
            "stop_positions": [
                position.to_payload() for position in self.stop_positions
            ],
            "issues": list(self.issues),
            "source": self.source,
        }


@dataclass(frozen=True)
class _Arc:
    to_station_id: int
    length_m: float
    feature: dict[str, Any]


def _merge_coords(target: list[list[float]], source: list[list[float]]) -> None:
    if not source:
        return
    cleaned = [[float(value) for value in point[:3]] for point in source]
    if not target:
        target.extend(cleaned)
    elif target[-1][:2] == cleaned[0][:2]:
        target.extend(cleaned[1:])
    else:
        target.extend(cleaned)


def _graph(
    network_edges: list[dict[str, Any]],
) -> dict[int, list[_Arc]]:
    result: dict[int, list[_Arc]] = {}
    for feature in network_edges:
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        from_id = props.get("from_station_id")
        to_id = props.get("to_station_id")
        coords = geometry.get("coordinates")
        if from_id is None or to_id is None or not coords:
            continue
        length_m = float(props.get("length_m") or 0.0)
        if length_m <= 0:
            continue
        result.setdefault(int(from_id), []).append(_Arc(int(to_id), length_m, feature))
    return result


def _shortest_path(
    graph: dict[int, list[_Arc]],
    start: int,
    end: int,
) -> list[_Arc] | None:
    if start == end:
        return []
    queue: list[tuple[float, int]] = [(0.0, start)]
    distances = {start: 0.0}
    previous: dict[int, tuple[int, _Arc]] = {}
    while queue:
        distance, station_id = heapq.heappop(queue)
        if distance != distances.get(station_id):
            continue
        if station_id == end:
            break
        for arc in graph.get(station_id, []):
            candidate = distance + arc.length_m
            if candidate < distances.get(arc.to_station_id, float("inf")):
                distances[arc.to_station_id] = candidate
                previous[arc.to_station_id] = (station_id, arc)
                heapq.heappush(queue, (candidate, arc.to_station_id))
    if end not in previous:
        return None
    path: list[_Arc] = []
    cursor = end
    while cursor != start:
        parent, arc = previous[cursor]
        path.append(arc)
        cursor = parent
    path.reverse()
    return path


def build_train_route_geometry(
    schedules: list[dict[str, Any]],
    network_edges: list[dict[str, Any]],
) -> TrainGeometry:
    """Return the validated route geometry of one ordered timetable.

    Invalid payloads deliberately contain no coordinates, preventing the
    simulation from silently falling back to an unrelated whole-line route.
    """

    ordered = sorted(schedules, key=lambda item: int(item.get("sequence") or 0))
    issues: list[dict[str, Any]] = []
    if len(ordered) < 2:
        return TrainGeometry(valid=False, issues=({"code": "insufficient_stops"},))
    graph = _graph(network_edges)
    coords: list[list[float]] = []
    segments: list[RouteSegment] = []
    stop_positions: list[StopPosition] = [_stop_position(ordered[0], 0.0)]
    cumulative_m = 0.0
    path_cache: dict[tuple[int, int], list[_Arc] | None] = {}

    def _event_minutes(item: dict[str, Any], *, departure: bool) -> int | None:
        primary = "departure_time" if departure else "arrival_time"
        fallback = "arrival_time" if departure else "departure_time"
        key = primary if item.get(primary) else fallback
        value = item.get(key)
        if not value:
            return None
        parts = str(value).split(":")
        offset_key = (
            "departure_day_offset" if key == "departure_time" else "arrival_day_offset"
        )
        return (
            int(parts[0]) * 60
            + int(parts[1])
            + int(item.get(offset_key) or 0) * MINUTES_PER_DAY
        )

    for left, right in pairwise(ordered):
        departure = _event_minutes(left, departure=True)
        arrival = _event_minutes(right, departure=False)
        if departure is not None and arrival is not None and arrival <= departure:
            issues.append(
                {
                    "code": "non_positive_travel_time",
                    "from": left.get("station_name"),
                    "to": right.get("station_name"),
                    "duration_minutes": arrival - departure,
                }
            )
            continue
        from_id = left.get("station_id")
        to_id = right.get("station_id")
        if from_id is None or to_id is None:
            issues.append(
                {
                    "code": "unresolved_station",
                    "from": left.get("station_name"),
                    "to": right.get("station_name"),
                }
            )
            continue
        from_id, to_id = int(from_id), int(to_id)
        if from_id == to_id:
            if left.get("station_name") != right.get("station_name"):
                issues.append(
                    {
                        "code": "distinct_stops_share_station",
                        "from": left.get("station_name"),
                        "to": right.get("station_name"),
                    }
                )
            stop_positions.append(_stop_position(right, cumulative_m))
            continue
        key = (from_id, to_id)
        if key not in path_cache:
            path_cache[key] = _shortest_path(graph, from_id, to_id)
        path = path_cache[key]
        if path is None:
            issues.append(
                {
                    "code": "disconnected_stops",
                    "from_station_id": from_id,
                    "to_station_id": to_id,
                    "from": left.get("station_name"),
                    "to": right.get("station_name"),
                }
            )
            continue
        for arc in path:
            feature = arc.feature
            props = feature.get("properties") or {}
            edge_coords = (feature.get("geometry") or {}).get("coordinates") or []
            _merge_coords(coords, edge_coords)
            start_m = cumulative_m
            cumulative_m += arc.length_m
            segments.append(
                RouteSegment.from_payload(
                    {
                        "edge_id": feature.get("id"),
                        "from_station_id": props.get("from_station_id"),
                        "to_station_id": props.get("to_station_id"),
                        "start_km": start_m / 1000.0,
                        "end_km": cumulative_m / 1000.0,
                        "max_speed_kmh": props.get("max_speed_kmh"),
                        "elevation_profile": props.get("elevation_profile"),
                        "speed_limit_zones": props.get("speed_limit_zones"),
                    }
                )
            )
        stop_positions.append(_stop_position(right, cumulative_m))

    if issues or len(coords) < 2 or cumulative_m <= 0:
        return TrainGeometry(valid=False, issues=tuple(issues))
    return TrainGeometry(
        valid=True,
        coords=coords,
        distance_km=cumulative_m / 1000.0,
        segments=tuple(segments),
        stop_positions=tuple(stop_positions),
    )


def _stop_position(schedule: dict[str, Any], distance_m: float) -> StopPosition:
    return StopPosition(
        schedule_id=_optional_int(schedule.get("id")),
        sequence=_optional_int(schedule.get("sequence")),
        station_id=_optional_int(schedule.get("station_id")),
        distance_m=distance_m,
    )
