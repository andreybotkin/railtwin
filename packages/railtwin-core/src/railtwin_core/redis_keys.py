"""Redis key-space contract shared by every service.

Redis is the hand-off point between the write side (``simulation`` worker and
``raildatacollector``) and the read side (``simulation`` API and ``gateway``).
Every key, TTL and pub/sub channel lives here so producers and consumers can
never disagree on a name.

Key-space layout::

    train:trajectories:latest      JSON list[Trajectory]   all active trains
    train:trajectory:{train_id}    JSON Trajectory         one active train
    train:stopsequence:{train_id}  JSON list[StopSequenceItem]
    train:route:{train_id}         JSON TrainRoute: the whole route polyline
    map:stations:all               JSON list[MapStation]
    map:network_edges:all          JSON NetworkEdgeCollection
    system:topology:metadata       JSON TopologyMetadata
    tts:train_delays               JSON {train_number: delay_minutes}
    system:reference-data:generation  str: bumped by raildbsetup after a load
    sim:ref:v1:active, :data:{slot}:*  reference-data read model (simulation-owned)

Channels::

    railtwin:trajectories:updated  payload: generation timestamp (ms)
"""

from __future__ import annotations

from typing import Final

# --- Live trajectories (written by simulation worker, read by gateway) ------
TRAJECTORIES_LATEST: Final = "train:trajectories:latest"
TRAJECTORY_PREFIX: Final = "train:trajectory:"
STOP_SEQUENCE_PREFIX: Final = "train:stopsequence:"
TRAIN_ROUTE_PREFIX: Final = "train:route:"
TRAJECTORIES_UPDATED_CHANNEL: Final = "railtwin:trajectories:updated"

# --- Static map payloads (written by simulation worker, read by gateway) ----
MAP_STATIONS: Final = "map:stations:all"
MAP_NETWORK_EDGES: Final = "map:network_edges:all"
TOPOLOGY_METADATA: Final = "system:topology:metadata"

# --- Real-time delays (written by raildatacollector, read by simulation) ----
LIVE_TTS_SNAPSHOT: Final = "tts:live_snapshot:v1"
LIVE_TTS_SNAPSHOT_TTL_SECONDS: Final = 900
FORMATION_CATALOG: Final = "train:formation_catalog:v1"
TRAIN_FORMATIONS: Final = "tts:formations:v1"
TRAIN_FORMATIONS_TTL_SECONDS: Final = 900
TRAIN_DELAYS: Final = "tts:train_delays"
TRAIN_DELAYS_TTL_SECONDS: Final = 2 * 60 * 60

# --- Reference data (raildbsetup -> simulation worker) ------------------------
# raildbsetup bumps the generation after it changes PostgreSQL; the worker
# rebuilds its Redis snapshot when the generation it loaded differs.
REFERENCE_DATA_GENERATION: Final = "system:reference-data:generation"

# --- Coordination ------------------------------------------------------------
REFERENCE_DATA_REBUILD_LOCK: Final = "system:locks:reference-data-rebuild"
SIMULATION_WORKER_LEADER_LOCK: Final = "system:locks:simulation-worker-leader"


def trajectory_key(train_id: int) -> str:
    return f"{TRAJECTORY_PREFIX}{train_id}"


def stop_sequence_key(train_id: int) -> str:
    return f"{STOP_SEQUENCE_PREFIX}{train_id}"


def train_route_key(train_id: int) -> str:
    return f"{TRAIN_ROUTE_PREFIX}{train_id}"
