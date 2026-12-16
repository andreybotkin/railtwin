"""Timetable load against a real, migrated and fully loaded PostGIS.

Run after ``python -m app all`` with
``DATABASE_URL=postgresql+asyncpg://... pytest -m integration``. Every test runs
inside an outer transaction that is rolled back, and the use case's own
transaction becomes a savepoint inside it, so nothing persists: it is safe to
point at a development database that already holds data.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.use_cases.init_schedules import InitSchedulesUseCase
from app.infrastructure.database.repositories.schedule import (
    ALIAS_SOURCE,
    JSON_ALIAS_SOURCE,
    SqlScheduleRepository,
)
from app.infrastructure.parsers.raw_schedule_reader import read_all_raw_schedules
from railtwin_core.db import create_engine

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.domain.schedule.entities import TrainData

DATABASE_URL = os.environ.get("DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not set"),
]


@dataclass(frozen=True)
class Counts:
    trains: int
    schedules: int
    routed_trains: int
    unresolved_stops: int
    curated_aliases: int
    learned_aliases: int


async def _counts(session: AsyncSession) -> Counts:
    row = (
        await session.execute(
            text(
                """
                SELECT
                  (SELECT count(*) FROM trains),
                  (SELECT count(*) FROM schedules),
                  (SELECT count(*) FROM trains WHERE current_route_id IS NOT NULL),
                  (SELECT count(*) FROM schedules WHERE station_id IS NULL),
                  (SELECT count(*) FROM station_aliases WHERE source = :curated),
                  (SELECT count(*) FROM station_aliases WHERE source = :learned)
                """
            ),
            {"curated": JSON_ALIAS_SOURCE, "learned": ALIAS_SOURCE},
        )
    ).one()
    return Counts(*row)


@pytest.fixture
async def factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A session factory whose transactions are savepoints of a rolled-back one."""
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        yield async_sessionmaker(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        await transaction.rollback()
    await engine.dispose()


@pytest.fixture
async def loaded(factory: async_sessionmaker[AsyncSession]) -> Counts:
    async with factory() as session:
        counts = await _counts(session)
    if counts.trains == 0:
        pytest.skip("the database holds no timetable; run `python -m app all` first")
    return counts


def _valid_raw_trains() -> list[TrainData]:
    return [train for train in read_all_raw_schedules() if not train.validate()]


async def test_reloading_the_raw_files_is_idempotent_and_complete(
    factory: async_sessionmaker[AsyncSession], loaded: Counts
) -> None:
    result = await InitSchedulesUseCase.run(factory)

    assert result.success, result.error
    assert result.errors == 0, result.failed_trains
    assert result.trains_loaded == len(_valid_raw_trains())
    assert result.unresolved_stations == []
    assert result.routes_assigned == result.trains_loaded
    async with factory() as session:
        assert await _counts(session) == loaded


async def test_a_rejected_load_leaves_the_previous_timetable_in_place(
    factory: async_sessionmaker[AsyncSession], loaded: Counts
) -> None:
    class _FailingEveryOtherTrain(SqlScheduleRepository):
        calls = 0

        async def upsert_train(self, train: TrainData) -> int:
            type(self).calls += 1
            if self.calls % 2:
                raise RuntimeError(f"injected failure for {train.train_number}")
            return await super().upsert_train(train)

    result = await InitSchedulesUseCase.run(
        factory,
        repository_factory=lambda session, issues: _FailingEveryOtherTrain(
            session, issues=issues
        ),
        max_failed_ratio=0.05,
    )

    assert not result.success
    assert result.error is not None and "left unchanged" in result.error
    assert result.trains_loaded == 0
    async with factory() as session:
        assert await _counts(session) == loaded


async def test_every_alias_points_at_an_existing_station(
    factory: async_sessionmaker[AsyncSession], loaded: Counts
) -> None:
    assert loaded.curated_aliases > 0
    async with factory() as session:
        dangling = (
            await session.execute(
                text(
                    """
                    SELECT a.source, a.alias FROM station_aliases a
                    LEFT JOIN stations s ON s.id = a.station_id
                    WHERE s.id IS NULL
                    """
                )
            )
        ).all()
        duplicated = (
            await session.execute(
                text(
                    """
                    SELECT normalized_alias FROM station_aliases
                    GROUP BY normalized_alias
                    HAVING count(DISTINCT station_id) > 1
                    """
                )
            )
        ).all()
    assert dangling == []
    assert duplicated == [], "one spelling must not name two stations"
