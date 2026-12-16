"""SQLAlchemy Core ``Table`` handles for query builders that prefer Core.

These are the very same ``Table`` objects the ORM classes are mapped to, so the
Core and ORM views of the schema can never disagree.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from railtwin_core.db import models

if TYPE_CHECKING:
    from sqlalchemy import Table


def _table(model: type[models.Base]) -> Table:
    return cast("Table", model.__table__)


t_stations = _table(models.Station)
t_station_aliases = _table(models.StationAlias)
t_routes = _table(models.Route)
t_route_stations = _table(models.RouteStation)
t_trains = _table(models.Train)
t_schedules = _table(models.Schedule)
t_network_nodes = _table(models.NetworkNode)
t_network_edges = _table(models.NetworkEdge)
t_network_links = _table(models.NetworkLink)
t_route_edges = _table(models.RouteEdge)
t_topology_metadata = _table(models.TopologyMetadata)
t_planned_train_runs = _table(models.PlannedTrainRun)
t_planned_movement_segments = _table(models.PlannedMovementSegment)

metadata = models.Base.metadata
