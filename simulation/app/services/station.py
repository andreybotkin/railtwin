"""Station query service.

Serves stations from the Redis reference-data read model. The data is owned by
the ``raildbsetup`` service; this service never writes to PostgreSQL.
"""

from math import ceil
from typing import TYPE_CHECKING, Any

from app.domain.geometry.geodesy import haversine_km
from app.schemas.station import (
    GeoJSONPoint,
    NearbyStation,
    StationFacilities,
    StationListResponse,
    StationResponse,
)
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from app.repositories.reference_snapshot import RedisReferenceReader

logger = get_logger(__name__)


class StationService:
    """Read-only queries over the stations read model stored in Redis."""

    def __init__(self, reader: RedisReferenceReader) -> None:
        self.reader = reader

    def _payload_to_response(self, station: dict[str, Any]) -> StationResponse:
        facilities = station.get("facilities")
        return StationResponse(
            id=station["id"],
            name=station["name"],
            name_th=station.get("name_th"),
            code=station["code"],
            city=station.get("city"),
            province=station.get("province"),
            facilities=(
                StationFacilities.model_validate(facilities) if facilities else None
            ),
            location=GeoJSONPoint.model_validate(station["location"]),
            created_at=station["created_at"],
            updated_at=station["updated_at"],
        )

    async def get_station(self, station_id: int) -> StationResponse | None:
        """Get a single station by ID.

        Args:
            station_id: Station ID.

        Returns:
            StationResponse or None if not found.
        """
        station = await self.reader.get_station(station_id)
        if not station:
            return None
        return self._payload_to_response(station)

    async def get_station_by_code(self, code: str) -> StationResponse | None:
        """Get a single station by code.

        Args:
            code: Station code.

        Returns:
            StationResponse or None if not found.
        """
        station = await self.reader.get_station_by_code(code)
        if not station:
            return None
        return self._payload_to_response(station)

    async def list_stations(
        self,
        page: int = 1,
        size: int = 20,
    ) -> StationListResponse:
        """List stations with pagination.

        Args:
            page: Page number (1-indexed).
            size: Number of items per page.

        Returns:
            StationListResponse with paginated results.
        """
        stations, total = await self.reader.list_stations(page=page, size=size)

        return StationListResponse(
            items=[self._payload_to_response(s) for s in stations],
            total=total,
            page=page,
            size=size,
            pages=ceil(total / size) if size > 0 else 0,
        )

    async def search_stations(
        self,
        query: str,
        limit: int = 10,
    ) -> list[StationResponse]:
        """Search stations by name or code.

        Args:
            query: Search query string.
            limit: Maximum results.

        Returns:
            List of matching stations.
        """
        stations = await self.reader.search_stations(query, limit)
        return [self._payload_to_response(station) for station in stations]

    async def find_nearby_stations(
        self,
        longitude: float,
        latitude: float,
        radius_km: float = 10.0,
        limit: int = 10,
    ) -> list[NearbyStation]:
        """Find stations near a location, nearest first.

        Args:
            longitude: Center longitude.
            latitude: Center latitude.
            radius_km: Search radius in km.
            limit: Maximum results.

        Returns:
            List of stations with distance.
        """
        _, total = await self.reader.list_stations(page=1, size=1)
        stations, _ = await self.reader.list_stations(page=1, size=max(total, 1))
        matches: list[NearbyStation] = []
        for station in stations:
            station_lon, station_lat = station["location"]["coordinates"]
            distance_km = haversine_km(
                longitude,
                latitude,
                float(station_lon),
                float(station_lat),
            )
            if distance_km <= radius_km:
                matches.append(
                    NearbyStation(
                        station=self._payload_to_response(station),
                        distance_m=round(distance_km * 1000, 2),
                    )
                )
        matches.sort(key=lambda item: item.distance_m)
        return matches[:limit]
