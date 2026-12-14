"""PostgreSQL -> Redis reference snapshot against a real, migrated PostGIS.

Run with ``DATABASE_URL=postgresql+asyncpg://... pytest -m integration``. The
test writes inside a transaction that is rolled back, so it is safe to point at
a development database that already holds data.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import time

import pytest
from fakeredis import FakeAsyncRedis
from geoalchemy2 import WKTElement
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.reference_snapshot import (
    RedisReferenceDataLoader,
    RedisReferenceReader,
    schedule_payloads_to_domain,
)
from railtwin_core.db import (
    Route,
    RouteStation,
    Schedule,
    Station,
    Train,
    create_engine,
)

DATABASE_URL = os.environ.get("DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not set"),
]

NAMESPACE = "it:ref"


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        async with AsyncSession(bind=connection, expire_on_commit=False) as session:
            yield session
        await transaction.rollback()
    await engine.dispose()


async def _seed(session: AsyncSession) -> Train:
    bangkok = Station(
        name="IT Bangkok",
        code="ITBKK",
        location=WKTElement("POINT(100.5172 13.7395)", srid=4326),
    )
    ayutthaya = Station(
        name="IT Ayutthaya",
        code="ITAYA",
        location=WKTElement("POINT(100.5675 14.3551)", srid=4326),
    )
    route = Route(
        name="IT Northern",
        route_type="northern",
        distance_km=70,
        line_geometry=WKTElement(
            "LINESTRING(100.5172 13.7395, 100.5675 14.3551)", srid=4326
        ),
    )
    session.add_all([bangkok, ayutthaya, route])
    await session.flush()
    session.add_all(
        [
            RouteStation(
                route_id=route.id,
                station_id=bangkok.id,
                sequence=1,
                distance_from_start=0,
            ),
            RouteStation(
                route_id=route.id,
                station_id=ayutthaya.id,
                sequence=2,
                distance_from_start=70,
            ),
        ]
    )
    train = Train(train_number="IT-7", train_type="rapid", current_route_id=route.id)
    session.add(train)
    await session.flush()
    session.add_all(
        [
            Schedule(
                train_id=train.id,
                station_id=bangkok.id,
                station_name="IT Bangkok",
                departure_time=time(10, 0),
                sequence=1,
            ),
            Schedule(
                train_id=train.id,
                station_id=ayutthaya.id,
                station_name="IT Ayutthaya",
                arrival_time=time(11, 0),
                sequence=2,
            ),
        ]
    )
    await session.flush()
    return train


async def test_loader_builds_a_readable_snapshot(session: AsyncSession) -> None:
    train = await _seed(session)
    redis = FakeAsyncRedis(decode_responses=True)

    metadata = await RedisReferenceDataLoader(
        session, redis, namespace=NAMESPACE
    ).load()

    reader = RedisReferenceReader(redis, namespace=NAMESPACE)
    assert metadata["load_status"] == "ready"
    assert await reader.is_ready()

    stored_train = await reader.get_train(train.id)
    assert stored_train is not None
    assert stored_train["current_route"]["name"] == "IT Northern"

    raw = await reader.get_schedules_by_trains([train.id])
    stops = schedule_payloads_to_domain(raw[train.id])
    assert [stop.station_name for stop in stops] == ["IT Bangkok", "IT Ayutthaya"]
    assert stops[0].station is not None
    assert (stops[0].station.lon, stops[0].station.lat) == pytest.approx(
        (100.5172, 13.7395)
    )
    await redis.aclose()
