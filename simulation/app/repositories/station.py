"""Station queries."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import undefer

from railtwin_core.db import Station

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class StationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_with_location(self, *, skip: int, limit: int) -> list[Station]:
        """Return a page of stations with ``location_geojson`` loaded."""
        result = await self._session.scalars(
            select(Station)
            .options(undefer(Station.location_geojson))
            .order_by(Station.id)
            .offset(skip)
            .limit(limit)
        )
        return list(result)
