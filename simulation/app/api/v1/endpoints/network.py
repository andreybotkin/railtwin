"""Network topology API endpoints.

Returns railway graph data (nodes, edges) as GeoJSON FeatureCollections.
Node and edge listings accept an optional bounding box (``min_lon``,
``min_lat``, ``max_lon``, ``max_lat``); without it the full dataset is returned.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.api.dependencies import ReaderDep

router = APIRouter()

type Bounds = tuple[float, float, float, float]

# Geometry bounds per feature list, reused while the reader hands out the same
# (slot-cached) list object; holding the list keeps its id from being reused.
_bounds_cache: dict[str, tuple[list[dict[str, Any]], list[Bounds | None]]] = {}


def _bounds_of(kind: str, features: list[dict[str, Any]]) -> list[Bounds | None]:
    cached = _bounds_cache.get(kind)
    if cached is not None and cached[0] is features:
        return cached[1]
    bounds = [_geometry_bounds(feature.get("geometry", {})) for feature in features]
    _bounds_cache[kind] = (features, bounds)
    return bounds


def _within(
    kind: str,
    features: list[dict[str, Any]],
    box: tuple[float | None, float | None, float | None, float | None],
) -> list[dict[str, Any]]:
    """``features`` intersecting ``box``; all of them unless every side is given."""
    min_lon, min_lat, max_lon, max_lat = box
    if min_lon is None or min_lat is None or max_lon is None or max_lat is None:
        return features
    return [
        feature
        for feature, bounds in zip(features, _bounds_of(kind, features), strict=True)
        if bounds is not None
        and not (
            bounds[2] < min_lon
            or bounds[0] > max_lon
            or bounds[3] < min_lat
            or bounds[1] > max_lat
        )
    ]


def _feature_collection(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": features}


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------


@router.get(
    "/nodes",
    summary="Get network nodes",
    description=(
        "Returns railway graph nodes (station vertices) as a GeoJSON "
        "FeatureCollection.  Supply a bounding-box to limit results."
    ),
)
async def get_nodes(
    reader: ReaderDep,
    min_lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
    min_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    max_lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
    max_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
) -> dict[str, Any]:
    features = await reader.get_network_nodes()
    return _feature_collection(
        _within("nodes", features, (min_lon, min_lat, max_lon, max_lat))
    )


# ---------------------------------------------------------------------------
# Edges
# ---------------------------------------------------------------------------


@router.get(
    "/edges",
    summary="Get network edges",
    description=(
        "Returns directed station-to-station railway edges as a GeoJSON "
        "FeatureCollection. Each feature includes both node IDs and station IDs, "
        "while the geometry stores the detailed track segment between them."
    ),
)
async def get_edges(
    reader: ReaderDep,
    min_lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
    min_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    max_lon: Annotated[float | None, Query(ge=-180, le=180)] = None,
    max_lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    include_synthetic: bool = False,
) -> dict[str, Any]:
    features = _within(
        "edges",
        await reader.get_network_edges(),
        (min_lon, min_lat, max_lon, max_lat),
    )
    if not include_synthetic:
        features = [
            feature
            for feature in features
            if feature.get("properties", {}).get("edge_kind") == "track"
        ]
    return _feature_collection(features)


# ---------------------------------------------------------------------------
# Full graph (adjacency + stats)
# ---------------------------------------------------------------------------


@router.get(
    "/graph",
    summary="Get network graph summary",
    description=(
        "Returns the full directed adjacency list together with node/edge counts. "
        "Use this to build client-side graph structures for pathfinding."
    ),
)
async def get_graph(reader: ReaderDep) -> dict[str, Any]:
    adjacency = await reader.get_adjacency()
    physical_adjacency = await reader.get_adjacency(include_synthetic=False)
    nodes = await reader.get_network_nodes()
    edges = await reader.get_network_edges()
    return {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "physical_edge_count": sum(len(v) for v in physical_adjacency.values()),
        "adjacency": {str(k): v for k, v in adjacency.items()},
        "physical_adjacency": {str(k): v for k, v in physical_adjacency.items()},
    }


@router.get(
    "/metadata",
    summary="Get topology metadata",
    description=(
        "Returns the latest topology build metadata, including graph version, "
        "component counts and station snapping diagnostics."
    ),
)
async def get_topology_metadata(reader: ReaderDep) -> dict[str, Any]:
    metadata = await reader.get_topology()
    if not metadata:
        return {"status": "missing"}
    return metadata


# ---------------------------------------------------------------------------
# Route edge sequence
# ---------------------------------------------------------------------------


@router.get(
    "/routes/{route_id}/edges",
    summary="Get edge sequence for a route",
    description=(
        "Returns the ordered list of network edge IDs that make up the given "
        "route, together with their direction (forward/reverse)."
    ),
)
async def get_route_edges(route_id: int, reader: ReaderDep) -> dict[str, Any]:
    sequence = await reader.get_route_edges(route_id)
    return {"route_id": route_id, "edges": sequence}


def _geometry_bounds(
    geometry: dict[str, Any],
) -> tuple[float, float, float, float] | None:
    coordinates = geometry.get("coordinates")
    geometry_type = geometry.get("type")
    if (
        geometry_type == "Point"
        and isinstance(coordinates, list)
        and len(coordinates) >= 2
    ):
        lon = float(coordinates[0])
        lat = float(coordinates[1])
        return lon, lat, lon, lat
    if (
        geometry_type != "LineString"
        or not isinstance(coordinates, list)
        or not coordinates
    ):
        return None
    lons = [
        float(coord[0])
        for coord in coordinates
        if isinstance(coord, list) and len(coord) >= 2
    ]
    lats = [
        float(coord[1])
        for coord in coordinates
        if isinstance(coord, list) and len(coord) >= 2
    ]
    if not lons or not lats:
        return None
    return min(lons), min(lats), max(lons), max(lats)
