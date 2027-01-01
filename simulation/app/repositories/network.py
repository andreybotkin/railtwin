"""Network repository for railway topology graph queries.

Provides PostGIS-backed methods to fetch network nodes, edges, and
the full adjacency list from the topology built by raildbsetup.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from geoalchemy2.functions import ST_AsGeoJSON
from sqlalchemy import select

from railtwin_core.db import NetworkEdge, NetworkLink, NetworkNode, TopologyMetadata

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class NetworkRepository:
    """Railway topology graph built by ``raildbsetup``."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # Edges
    # ------------------------------------------------------------------

    async def get_all_edges(
        self, *, include_synthetic: bool = False
    ) -> list[dict[str, Any]]:
        """Return all edges as GeoJSON Feature dicts (for small networks)."""
        stmt = select(
            NetworkEdge.id,
            NetworkEdge.from_node_id,
            NetworkEdge.to_node_id,
            NetworkEdge.from_station_id,
            NetworkEdge.to_station_id,
            NetworkEdge.length_m,
            NetworkEdge.edge_kind,
            NetworkEdge.component_id,
            NetworkEdge.route_type,
            NetworkEdge.line_name,
            NetworkEdge.max_speed_kmh,
            NetworkEdge.elevation_profile,
            NetworkEdge.speed_limit_zones,
            ST_AsGeoJSON(NetworkEdge.geometry).label("geojson"),
        ).order_by(NetworkEdge.id)
        if not include_synthetic:
            stmt = stmt.where(NetworkEdge.edge_kind == "track")
        rows = (await self._session.execute(stmt)).all()
        features: list[dict[str, Any]] = []
        for row in rows:
            features.append(
                {
                    "type": "Feature",
                    "id": row.id,
                    "geometry": json.loads(row.geojson),
                    "properties": {
                        "from_node_id": row.from_node_id,
                        "to_node_id": row.to_node_id,
                        "from_station_id": row.from_station_id,
                        "to_station_id": row.to_station_id,
                        "length_m": float(row.length_m) if row.length_m else None,
                        "edge_kind": row.edge_kind,
                        "component_id": row.component_id,
                        "route_type": row.route_type,
                        "line_name": row.line_name,
                        "max_speed_kmh": row.max_speed_kmh,
                        "elevation_profile": row.elevation_profile or [],
                        "speed_limit_zones": row.speed_limit_zones or [],
                    },
                }
            )
        if include_synthetic:
            link_rows = (
                await self._session.execute(
                    select(
                        NetworkLink.id,
                        NetworkLink.from_node_id,
                        NetworkLink.to_node_id,
                        NetworkLink.length_m,
                        NetworkLink.link_kind,
                        NetworkLink.from_component_id,
                        NetworkLink.to_component_id,
                        NetworkLink.notes,
                        ST_AsGeoJSON(NetworkLink.geometry).label("geojson"),
                    ).order_by(NetworkLink.id)
                )
            ).all()
            for link_row in link_rows:
                features.append(
                    {
                        "type": "Feature",
                        "id": f"link-{link_row.id}",
                        "geometry": json.loads(link_row.geojson),
                        "properties": {
                            "from_node_id": link_row.from_node_id,
                            "to_node_id": link_row.to_node_id,
                            "length_m": float(link_row.length_m)
                            if link_row.length_m
                            else None,
                            "edge_kind": link_row.link_kind,
                            "component_id": None,
                            "route_type": None,
                            "line_name": link_row.notes,
                            "from_component_id": link_row.from_component_id,
                            "to_component_id": link_row.to_component_id,
                        },
                    }
                )
        return features

    # ------------------------------------------------------------------
    # Nodes
    # ------------------------------------------------------------------

    async def get_all_nodes(self) -> list[dict[str, Any]]:
        """Return all nodes as GeoJSON Feature dicts."""
        stmt = select(
            NetworkNode.id,
            NetworkNode.node_type,
            NetworkNode.station_id,
            NetworkNode.component_id,
            ST_AsGeoJSON(NetworkNode.location).label("geojson"),
        ).order_by(NetworkNode.id)
        rows = (await self._session.execute(stmt)).all()
        features: list[dict[str, Any]] = []
        for row in rows:
            features.append(
                {
                    "type": "Feature",
                    "id": row.id,
                    "geometry": json.loads(row.geojson),
                    "properties": {
                        "node_type": row.node_type,
                        "station_id": row.station_id,
                        "component_id": row.component_id,
                    },
                }
            )
        return features

    # ------------------------------------------------------------------
    # Graph / adjacency
    # ------------------------------------------------------------------

    async def get_adjacency_list(
        self, *, include_synthetic: bool = True
    ) -> dict[int, list[int]]:
        """Return the full directed adjacency list: {node_id: [neighbour_ids]}."""
        stmt = select(NetworkEdge.from_node_id, NetworkEdge.to_node_id)
        rows = (await self._session.execute(stmt)).all()
        adj: dict[int, list[int]] = {}
        for row in rows:
            adj.setdefault(row.from_node_id, []).append(row.to_node_id)
        if include_synthetic:
            link_rows = (
                await self._session.execute(
                    select(NetworkLink.from_node_id, NetworkLink.to_node_id)
                )
            ).all()
            for row in link_rows:
                adj.setdefault(row.from_node_id, []).append(row.to_node_id)
        return adj

    async def get_topology_metadata(self) -> dict[str, Any] | None:
        row = (
            await self._session.execute(
                select(TopologyMetadata)
                .order_by(TopologyMetadata.built_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        return {
            "topology_version": row.topology_version,
            "physical_nodes_count": row.physical_nodes_count,
            "physical_edges_count": row.physical_edges_count,
            "station_nodes_count": row.station_nodes_count,
            "physical_components_count": row.physical_components_count,
            "station_components_count": row.station_components_count,
            "operational_links_count": row.operational_links_count,
            "main_component_station_count": row.main_component_station_count,
            "disconnected_station_count": row.disconnected_station_count,
            "unsnapped_station_count": row.unsnapped_station_count,
            "max_snap_distance_m": (
                float(row.max_snap_distance_m)
                if row.max_snap_distance_m is not None
                else None
            ),
            "built_at": row.built_at.isoformat(),
        }
