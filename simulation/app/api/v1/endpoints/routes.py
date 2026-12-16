"""Route API endpoints.

This module provides RESTful API endpoints for managing railway routes.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.dependencies import RouteServiceDep
from app.schemas.route import (
    RouteListResponse,
    RouteResponse,
)

router = APIRouter()


@router.get(
    "",
    response_model=RouteListResponse,
    summary="List all routes",
    description="Get a paginated list of all railway routes.",
)
async def list_routes(
    service: RouteServiceDep,
    page: Annotated[int, Query(ge=1, description="Page number")] = 1,
    size: Annotated[int, Query(ge=1, le=100, description="Items per page")] = 20,
    route_type: Annotated[str | None, Query(description="Filter by route type")] = None,
) -> RouteListResponse:
    """List all routes with pagination and optional filtering.

    Args:
        service: Route service dependency.
        page: Page number (1-indexed).
        size: Number of items per page.
        route_type: Filter by route type (northern, northeastern, etc.).

    Returns:
        RouteListResponse with paginated routes.
    """
    return await service.list_routes(page=page, size=size, route_type=route_type)


@router.get(
    "/{route_id}",
    response_model=RouteResponse,
    summary="Get route details",
    description="Get detailed information about a specific route including geometry.",
)
async def get_route(
    service: RouteServiceDep,
    route_id: int,
) -> RouteResponse:
    """Get a single route by ID with full geometry.

    Args:
        service: Route service dependency.
        route_id: Route ID.

    Returns:
        RouteResponse with route details and geometry.

    Raises:
        HTTPException: If route not found.
    """
    route = await service.get_route(route_id)
    if not route:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Route with id {route_id} not found",
        )
    return route
