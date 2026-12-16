"""Timetable queries."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import selectinload, undefer

from railtwin_core.db import Schedule, Station

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class ScheduleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_with_relations(self, *, skip: int, limit: int) -> list[Schedule]:
        """Return a page of timetable stops with their train and station loaded."""
        result = await self._session.scalars(
            select(Schedule)
            .options(
                selectinload(Schedule.train),
                selectinload(Schedule.station).options(
                    undefer(Station.location_geojson)
                ),
            )
            .order_by(Schedule.id)
            .offset(skip)
            .limit(limit)
        )
        return list(result)
