"""Route query service.

Serves routes from the Redis reference-data read model. The data is owned by
the ``raildbsetup`` service; this service never writes to PostgreSQL.
"""

from math import ceil
from typing import TYPE_CHECKING, Any

from app.schemas.route import (
    GeoJSONLineString,
    RouteListResponse,
    RouteResponse,
    RouteStationInfo,
)
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from app.repositories.reference_snapshot import RedisReferenceReader

logger = get_logger(__name__)


class RouteService:
    """Read-only queries over the routes read model stored in Redis."""

    def __init__(self, reader: RedisReferenceReader) -> None:
        self.reader = reader

    def _payload_to_response(self, route: dict[str, Any]) -> RouteResponse:
        line_geometry = route.get("line_geometry")
        return RouteResponse(
            id=route["id"],
            name=route["name"],
            name_th=route.get("name_th"),
            route_type=route["route_type"],
            distance_km=route.get("distance_km"),
            color=route.get("color"),
            line_geometry=(
                GeoJSONLineString.model_validate(line_geometry)
                if line_geometry
                else None
            ),
            stations=[
                RouteStationInfo.model_validate(station)
                for station in route.get("stations", [])
            ],
            created_at=route["created_at"],
        )

    async def get_route(self, route_id: int) -> RouteResponse | None:
        """Get a single route by ID.

        Args:
            route_id: Route ID.

        Returns:
            RouteResponse or None if not found.
        """
        route = await self.reader.get_route(route_id)
        if not route:
            return None
        return self._payload_to_response(route)

    async def list_routes(
        self,
        page: int = 1,
        size: int = 20,
        route_type: str | None = None,
    ) -> RouteListResponse:
        """List routes with pagination.

        Args:
            page: Page number (1-indexed).
            size: Number of items per page.
            route_type: Filter by route type.

        Returns:
            RouteListResponse with paginated results.
        """
        routes, total = await self.reader.list_routes(
            page=page,
            size=size,
            route_type=route_type,
        )

        return RouteListResponse(
            items=[self._payload_to_response(r) for r in routes],
            total=total,
            page=page,
            size=size,
            pages=ceil(total / size) if size > 0 else 0,
        )
