"""Static map payloads: topology summary, station catalogue and track network."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from railtwin_core.contracts._base import WireModel
from railtwin_core.contracts.geojson import (
    Feature,
    FeatureCollection,
    LineString,
    Point,
)


class TopologyMetadata(WireModel):
    """Summary of the last topology build; ``topology_version`` keys caches."""

    topology_version: str
    physical_nodes_count: int
    physical_edges_count: int
    station_nodes_count: int
    physical_components_count: int
    station_components_count: int
    operational_links_count: int
    main_component_station_count: int
    disconnected_station_count: int
    unsnapped_station_count: int
    max_snap_distance_m: float | None = None
    built_at: datetime


class MapStation(WireModel):
    """A station as rendered on the map."""

    id: int
    name: str
    name_th: str | None = None
    code: str
    city: str | None = None
    province: str | None = None
    facilities: dict[str, Any] | None = None
    location: Point
    has_schedule: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class NetworkEdgeProperties(WireModel):
    from_node_id: int
    to_node_id: int
    from_station_id: int | None = None
    to_station_id: int | None = None
    length_m: float | None = None
    edge_kind: str
    component_id: int | None = None
    route_type: str | None = None
    line_name: str | None = None
    max_speed_kmh: int | None = None
    elevation_profile: list[dict[str, float]] = Field(default_factory=list)
    speed_limit_zones: list[dict[str, float]] = Field(default_factory=list)


NetworkEdgeFeature = Feature[LineString, NetworkEdgeProperties]
NetworkEdgeCollection = FeatureCollection[NetworkEdgeFeature]


class MapSnapshot(WireModel):
    """Everything the map needs on first load; cached by ``topology_version``."""

    topology: TopologyMetadata | None = None
    stations: list[MapStation] = Field(default_factory=list)
    network_edges: NetworkEdgeCollection = Field(default_factory=NetworkEdgeCollection)
