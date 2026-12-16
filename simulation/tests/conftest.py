"""Shared fixtures: an in-memory Redis and builders for domain objects."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import time

import pytest
from fakeredis import FakeAsyncRedis

from app.domain.reference import ScheduleStop, StationRef, TrainRef


@pytest.fixture
async def redis() -> AsyncIterator[FakeAsyncRedis]:
    client = FakeAsyncRedis(decode_responses=True)
    yield client
    await client.aclose()


def make_train(train_id: int = 1, *, train_type: str = "express") -> TrainRef:
    return TrainRef(
        id=train_id, train_number=str(100 + train_id), train_type=train_type
    )


def make_stop(
    sequence: int,
    *,
    lon: float,
    lat: float,
    arrival: time | None = None,
    departure: time | None = None,
    train_id: int = 1,
    station_id: int | None = None,
) -> ScheduleStop:
    station_id = station_id if station_id is not None else sequence
    name = f"Station {station_id}"
    return ScheduleStop(
        id=sequence,
        train_id=train_id,
        station_id=station_id,
        station_name=name,
        sequence=sequence,
        arrival_time=arrival,
        departure_time=departure,
        station=StationRef(id=station_id, name=name, lon=lon, lat=lat),
    )
