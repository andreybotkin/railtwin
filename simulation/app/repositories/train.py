"""Train queries."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from railtwin_core.contracts import ConsistSpec
from railtwin_core.db import Train
from railtwin_core.db.models import TrainFormation

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class TrainRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def saved_consists(self) -> dict[str, ConsistSpec]:
        rows = await self._session.execute(
            select(TrainFormation.train_number, TrainFormation.consist)
        )
        return {number: ConsistSpec.model_validate(data) for number, data in rows}

    async def list_with_route(self, *, skip: int, limit: int) -> list[Train]:
        """Return a page of trains with ``current_route`` loaded."""
        result = await self._session.scalars(
            select(Train)
            .options(selectinload(Train.current_route))
            .order_by(Train.id)
            .offset(skip)
            .limit(limit)
        )
        return list(result)
