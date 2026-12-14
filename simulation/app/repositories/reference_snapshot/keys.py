"""Redis key layout of the reference-data snapshot (see :class:`ReferenceDataKeys`)."""

from __future__ import annotations

DEFAULT_NAMESPACE = "sim:ref:v1"
SCHEMA_VERSION = 2
#: How long a replaced snapshot stays readable for requests already using it.
RETIRED_SLOT_TTL_SECONDS = 120
#: How long a load may run before its unfinished slot counts as abandoned.
LOADING_SLOT_TTL_SECONDS = 1_800


class ReferenceDataKeys:
    """Key builder for Redis reference-data namespace.

    A load writes a complete snapshot into its own *slot*
    (``{namespace}:data:{slot}:…``) and then switches the ``{namespace}:active``
    pointer to it, so readers never see a half-written or empty snapshot.
    ``ReferenceDataKeys(namespace)`` without a slot is the flat pre-slot
    layout, still read while no pointer exists.
    """

    def __init__(
        self, namespace: str = DEFAULT_NAMESPACE, slot: str | None = None
    ) -> None:
        self.namespace = namespace
        self.slot = slot
        self.ns = f"{namespace}:data:{slot}" if slot else namespace

    @staticmethod
    def active_pointer(namespace: str) -> str:
        """The key naming the slot readers use."""
        return f"{namespace}:active"

    @property
    def meta(self) -> str:
        return f"{self.ns}:meta"

    @property
    def stations_by_id(self) -> str:
        return f"{self.ns}:stations:by_id"

    @property
    def stations_by_code(self) -> str:
        return f"{self.ns}:stations:by_code"

    @property
    def station_ids(self) -> str:
        return f"{self.ns}:stations:ids"

    def station_search(self, token: str) -> str:
        return f"{self.ns}:stations:search:{token}"

    @property
    def routes_by_id(self) -> str:
        return f"{self.ns}:routes:by_id"

    @property
    def route_ids(self) -> str:
        return f"{self.ns}:routes:ids"

    def routes_by_type(self, route_type: str) -> str:
        return f"{self.ns}:routes:by_type:{route_type}"

    def route_geometry(self, route_id: int) -> str:
        return f"{self.ns}:route_geometry:by_route:{route_id}"

    def train_geometry(self, train_id: int) -> str:
        return f"{self.ns}:train_geometry:by_train:{train_id}"

    def route_edges(self, route_id: int) -> str:
        return f"{self.ns}:route_edges:by_route:{route_id}"

    @property
    def trains_by_id(self) -> str:
        return f"{self.ns}:trains:by_id"

    @property
    def train_ids(self) -> str:
        return f"{self.ns}:trains:ids"

    @property
    def trains_by_number(self) -> str:
        return f"{self.ns}:trains:by_number"

    def trains_by_type(self, train_type: str) -> str:
        return f"{self.ns}:trains:by_type:{train_type}"

    def trains_by_route(self, route_id: int) -> str:
        return f"{self.ns}:trains:by_route:{route_id}"

    @property
    def schedules_by_id(self) -> str:
        return f"{self.ns}:schedules:by_id"

    @property
    def schedule_ids(self) -> str:
        return f"{self.ns}:schedules:ids"

    def schedules_by_train(self, train_id: int) -> str:
        return f"{self.ns}:schedules:by_train:{train_id}"

    def schedules_by_station(self, station_id: int) -> str:
        return f"{self.ns}:schedules:by_station:{station_id}"

    @property
    def network_edges(self) -> str:
        return f"{self.ns}:network:edges"

    @property
    def network_nodes(self) -> str:
        return f"{self.ns}:network:nodes"

    @property
    def topology(self) -> str:
        return f"{self.ns}:network:topology"

    @property
    def adjacency(self) -> str:
        return f"{self.ns}:network:adjacency"

    @property
    def physical_adjacency(self) -> str:
        return f"{self.ns}:network:physical_adjacency"

    def movement_plan_by_train(self, train_id: int) -> str:
        return f"{self.ns}:movement_plans:by_train:{train_id}"

    @property
    def movement_plan_ids(self) -> str:
        return f"{self.ns}:movement_plans:ids"
