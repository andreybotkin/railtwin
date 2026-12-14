"""Train query service.

Serves trains from the Redis reference-data read model. The data is owned by
the ``raildbsetup`` service; this service never writes to PostgreSQL.
"""

from math import ceil
from typing import TYPE_CHECKING, Any

from app.schemas.route import RouteSummary
from app.schemas.train import (
    TrainListResponse,
    TrainResponse,
)
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from app.repositories.reference_snapshot import RedisReferenceReader

logger = get_logger(__name__)


class TrainService:
    """Read-only queries over the trains read model stored in Redis."""

    def __init__(self, reader: RedisReferenceReader) -> None:
        self.reader = reader

    def _payload_to_response(self, train: dict[str, Any]) -> TrainResponse:
        current_route = (
            RouteSummary.model_validate(train["current_route"])
            if train.get("current_route")
            else None
        )
        return TrainResponse(
            id=train["id"],
            train_number=train["train_number"],
            train_type=train["train_type"],
            name=train.get("name"),
            capacity=train.get("capacity"),
            locomotive_mass_t=train.get("locomotive_mass_t"),
            rolling_stock_mass_t=train.get("rolling_stock_mass_t"),
            horsepower=train.get("horsepower"),
            max_tractive_effort_kn=train.get("max_tractive_effort_kn"),
            max_brake_deceleration_mps2=train.get("max_brake_deceleration_mps2"),
            max_speed_kmh=train.get("max_speed_kmh"),
            passenger_load=train.get("passenger_load"),
            passenger_mass_kg=train.get("passenger_mass_kg"),
            operator=train["operator"],
            source=train["source"],
            source_url=train.get("source_url"),
            service_notes=train.get("service_notes"),
            current_route_id=train.get("current_route_id"),
            current_route=current_route,
            created_at=train["created_at"],
        )

    async def get_train(self, train_id: int) -> TrainResponse | None:
        """Get a single train by ID.

        Args:
            train_id: Train ID.

        Returns:
            TrainResponse or None if not found.
        """
        train = await self.reader.get_train(train_id)
        if not train:
            return None
        return self._payload_to_response(train)

    async def get_train_by_number(self, train_number: str) -> TrainResponse | None:
        """Get a single train by train number.

        Args:
            train_number: Train number.

        Returns:
            TrainResponse or None if not found.
        """
        train = await self.reader.get_train_by_number(train_number)
        if not train:
            return None
        return self._payload_to_response(train)

    async def list_trains(
        self,
        page: int = 1,
        size: int = 20,
        train_type: str | None = None,
        route_id: int | None = None,
    ) -> TrainListResponse:
        """List trains with pagination and filtering.

        Args:
            page: Page number (1-indexed).
            size: Number of items per page.
            train_type: Filter by train type.
            route_id: Filter by current route.

        Returns:
            TrainListResponse with paginated results.
        """
        trains, total = await self.reader.list_trains(
            page=page,
            size=size,
            train_type=train_type,
            route_id=route_id,
        )

        return TrainListResponse(
            items=[self._payload_to_response(t) for t in trains],
            total=total,
            page=page,
            size=size,
            pages=ceil(total / size) if size > 0 else 0,
        )
