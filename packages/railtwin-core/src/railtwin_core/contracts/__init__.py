"""Wire contracts shared by the simulation, gateway and frontend (via codegen)."""

from railtwin_core.contracts._base import WireModel
from railtwin_core.contracts.geojson import (
    Feature,
    FeatureCollection,
    LineString,
    Point,
)
from railtwin_core.contracts.live_tts import (
    LiveStopUpdate,
    LiveTrainState,
    LiveTtsSnapshot,
)
from railtwin_core.contracts.map import (
    MapSnapshot,
    MapStation,
    NetworkEdgeCollection,
    NetworkEdgeFeature,
    NetworkEdgeProperties,
    TopologyMetadata,
)
from railtwin_core.contracts.realtime import (
    KeepaliveMessage,
    TrajectoryDeltaMessage,
    TrajectorySnapshotMessage,
    TrajectoryStreamMessage,
)
from railtwin_core.contracts.trajectory import (
    ConsistSpec,
    Formation,
    StopSequenceItem,
    StopState,
    TrainRoute,
    Trajectory,
    TrajectoryAnchor,
    TrajectoryFrame,
    TrajectoryMeta,
    TrajectoryStatus,
    Vehicle,
)

__all__ = [
    "ConsistSpec",
    "Feature",
    "FeatureCollection",
    "Formation",
    "KeepaliveMessage",
    "LineString",
    "LiveStopUpdate",
    "LiveTrainState",
    "LiveTtsSnapshot",
    "MapSnapshot",
    "MapStation",
    "NetworkEdgeCollection",
    "NetworkEdgeFeature",
    "NetworkEdgeProperties",
    "Point",
    "StopSequenceItem",
    "StopState",
    "TopologyMetadata",
    "TrainRoute",
    "Trajectory",
    "TrajectoryAnchor",
    "TrajectoryDeltaMessage",
    "TrajectoryFrame",
    "TrajectoryMeta",
    "TrajectorySnapshotMessage",
    "TrajectoryStatus",
    "TrajectoryStreamMessage",
    "Vehicle",
    "WireModel",
]
