"""Route queries, including the track-following route geometry.

A route's authoritative geometry is the chain of network edges recorded in
``route_edges`` (direction ``forward``); the hand-drawn ``routes.line_geometry``
is only a fallback for routes that have not been snapped to the network yet.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, TypedDict

from geoalchemy2.functions import ST_AsGeoJSON
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from railtwin_core.db import NetworkEdge, Route, RouteEdge, RouteStation

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

Coordinates = list[list[float]]


class RouteSegment(TypedDict):
    edge_id: int
    sequence: int
    direction: str
    from_station_id: int | None
    to_station_id: int | None
    length_km: float
    max_speed_kmh: int | None
    elevation_profile: list[dict[str, float]]
    speed_limit_zones: list[dict[str, float]]
    start_km: float
    end_km: float
    coords: Coordinates


class RouteGeometry(TypedDict):
    coords: Coordinates
    distance_km: float | None
    geojson: str | None
    segments: list[RouteSegment]


def merge_edge_coordinates(chains: list[Coordinates]) -> Coordinates:
    """Concatenate consecutive edge polylines, dropping duplicated joints."""
    merged: Coordinates = []
    for coordinates in chains:
        if not coordinates:
            continue
        if merged and merged[-1] == coordinates[0]:
            merged.extend(coordinates[1:])
        else:
            merged.extend(coordinates)
    return merged


class RouteRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_with_stations(self, *, skip: int, limit: int) -> list[Route]:
        """Return a page of routes with their ordered stations loaded."""
        result = await self._session.scalars(
            select(Route)
            .options(
                selectinload(Route.route_stations).selectinload(RouteStation.station)
            )
            .order_by(Route.id)
            .offset(skip)
            .limit(limit)
        )
        return list(result)

    async def geometry_by_route(self, route_ids: list[int]) -> dict[int, RouteGeometry]:
        """Build the edge-following geometry of every route in one round trip."""
        if not route_ids:
            return {}

        edge_rows = await self._session.execute(
            select(
                RouteEdge.route_id,
                RouteEdge.sequence,
                RouteEdge.direction,
                NetworkEdge.id.label("edge_id"),
                NetworkEdge.from_station_id,
                NetworkEdge.to_station_id,
                NetworkEdge.length_m,
                NetworkEdge.max_speed_kmh,
                NetworkEdge.elevation_profile,
                NetworkEdge.speed_limit_zones,
                ST_AsGeoJSON(NetworkEdge.geometry).label("edge_geojson"),
            )
            .join(NetworkEdge, NetworkEdge.id == RouteEdge.edge_id)
            .where(
                RouteEdge.route_id.in_(route_ids),
                RouteEdge.direction == "forward",
            )
            .order_by(RouteEdge.route_id, RouteEdge.sequence)
        )

        chains: dict[int, list[Coordinates]] = {}
        segments: dict[int, list[RouteSegment]] = {}
        cumulative_km: dict[int, float] = {}
        for row in edge_rows:
            route_id = int(row.route_id)
            coords: Coordinates = json.loads(row.edge_geojson).get("coordinates", [])
            chains.setdefault(route_id, []).append(coords)
            start_km = cumulative_km.get(route_id, 0.0)
            length_km = float(row.length_m or 0.0) / 1000.0
            cumulative_km[route_id] = start_km + length_km
            segments.setdefault(route_id, []).append(
                RouteSegment(
                    edge_id=int(row.edge_id),
                    sequence=int(row.sequence),
                    direction=row.direction,
                    from_station_id=row.from_station_id,
                    to_station_id=row.to_station_id,
                    length_km=length_km,
                    max_speed_kmh=row.max_speed_kmh,
                    elevation_profile=row.elevation_profile or [],
                    speed_limit_zones=row.speed_limit_zones or [],
                    start_km=start_km,
                    end_km=start_km + length_km,
                    coords=coords,
                )
            )

        route_rows = await self._session.execute(
            select(
                Route.id,
                Route.distance_km,
                ST_AsGeoJSON(Route.line_geometry).label("fallback_geojson"),
            ).where(Route.id.in_(route_ids))
        )

        geometries: dict[int, RouteGeometry] = {}
        for route_row in route_rows:
            route_id = int(route_row.id)
            coords = merge_edge_coordinates(chains.get(route_id, []))
            if not coords and route_row.fallback_geojson:
                coords = json.loads(route_row.fallback_geojson).get("coordinates", [])
            distance_km = (
                float(route_row.distance_km)
                if route_row.distance_km is not None
                else cumulative_km.get(route_id)
            )
            geometries[route_id] = RouteGeometry(
                coords=coords,
                distance_km=distance_km,
                geojson=(
                    json.dumps({"type": "LineString", "coordinates": coords})
                    if coords
                    else route_row.fallback_geojson
                ),
                segments=segments.get(route_id, []),
            )
        return geometries

    async def edge_sequences(self) -> dict[int, list[dict[str, Any]]]:
        """Return the ordered edge list of every route, keyed by route id."""
        rows = await self._session.execute(
            select(
                RouteEdge.route_id,
                RouteEdge.sequence,
                RouteEdge.edge_id,
                RouteEdge.direction,
            ).order_by(RouteEdge.route_id, RouteEdge.sequence)
        )
        sequences: dict[int, list[dict[str, Any]]] = {}
        for row in rows:
            sequences.setdefault(int(row.route_id), []).append(
                {
                    "sequence": row.sequence,
                    "edge_id": row.edge_id,
                    "direction": row.direction,
                }
            )
        return sequences
