"""WebSocket protocol of the live trajectory stream (``/ws/trajectory``).

The full protocol is documented in ``docs/api/asyncapi.yaml``.

Server → client messages on ``/ws/trajectory``:

* :class:`TrajectorySnapshotMessage` — first message and after every viewport
  change: the complete set of trajectories inside the viewport.
* :class:`TrajectoryDeltaMessage` — subsequent ticks: only changed trajectories
  plus the ids that left the viewport or ended service, batched per tick.
* :class:`KeepaliveMessage` — sent when nothing changed for a while.

Client → server text frames: ``BBOX minLon,minLat,maxLon,maxLat``, ``RESET``
(request a fresh snapshot) and ``PING`` (answered with ``pong``).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from railtwin_core.contracts._base import WireModel
from railtwin_core.contracts.trajectory import Trajectory


class TrajectorySnapshotMessage(WireModel):
    source: Literal["snapshot"] = "snapshot"
    content: list[Trajectory]
    timestamp: int


class TrajectoryDeltaMessage(WireModel):
    source: Literal["delta"] = "delta"
    updated: list[Trajectory] = Field(default_factory=list)
    deleted: list[int] = Field(default_factory=list)
    timestamp: int


class KeepaliveMessage(WireModel):
    source: Literal["keepalive"] = "keepalive"
    timestamp: int


TrajectoryStreamMessage = Annotated[
    TrajectorySnapshotMessage | TrajectoryDeltaMessage | KeepaliveMessage,
    Field(discriminator="source"),
]
