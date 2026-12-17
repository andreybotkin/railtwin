"""The Redis reference snapshot of the full network, read back method by method.

Needs a database loaded by ``python -m app all`` in raildbsetup (CI's
integration job does that first). The snapshot is built once into an
in-memory Redis; the database is only read.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import time

import pytest
import pytest_asyncio
from fakeredis import FakeAsyncRedis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.reference_snapshot import (
    RedisReferenceDataLoader,
    RedisReferenceReader,
)
from railtwin_core.db import PlannedTrainRun, Schedule, Station, Train, create_engine

DATABASE_URL = os.environ.get("DATABASE_URL")
NAMESPACE = "it:full"
#: Fewer trains than this: the database holds test data, not the network.
MIN_TRAINS = 50

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not set"),
    pytest.mark.asyncio(loop_scope="module"),
]


@dataclass(frozen=True)
class Snapshot:
    reader: RedisReferenceReader
    stations: int
    trains: int
    schedules: int
    #: Trains with a ready or degraded plan in PostgreSQL. A plan is invalid
    #: when the source timetable is (upstream train 401 runs 4.7 km in a
    #: minute); raildbsetup reports those, the snapshot only skips them.
    planned_trains: int


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def snapshot() -> AsyncIterator[Snapshot]:
    assert DATABASE_URL is not None
    engine = create_engine(DATABASE_URL)
    redis = FakeAsyncRedis(decode_responses=True)
    async with AsyncSession(engine) as session:
        counts = [
            (await session.execute(select(func.count()).select_from(t))).scalar_one()
            for t in (Station, Train, Schedule)
        ]
        if counts[1] < MIN_TRAINS:
            pytest.skip("load the full reference data first (raildbsetup all)")
        planned = (
            await session.execute(
                select(func.count(func.distinct(PlannedTrainRun.train_id))).where(
                    PlannedTrainRun.status.in_(["ready", "degraded"])
                )
            )
        ).scalar_one()
        await RedisReferenceDataLoader(session, redis, namespace=NAMESPACE).load()
    yield Snapshot(RedisReferenceReader(redis, namespace=NAMESPACE), *counts, planned)
    await redis.aclose()
    await engine.dispose()


async def test_snapshot_holds_every_row(snapshot: Snapshot) -> None:
    reader = snapshot.reader
    meta = await reader.get_meta()
    assert meta["load_status"] == "ready"
    assert await reader.is_ready()

    _, stations = await reader.list_stations(1, 1)
    _, trains = await reader.list_trains(1, 1)
    _, schedules = await reader.list_schedules(1, 1)
    assert (stations, trains, schedules) == (
        snapshot.stations,
        snapshot.trains,
        snapshot.schedules,
    )


async def test_stations_resolve_by_id_code_and_name(snapshot: Snapshot) -> None:
    reader = snapshot.reader
    page, total = await reader.list_stations(1, snapshot.stations)
    assert len(page) == total
    codes = Counter(s["code"] for s in page if s.get("code"))
    for station in page:
        assert await reader.get_station(station["id"]) == station
        code = station.get("code")
        if code and codes[code] == 1:
            found = await reader.get_station_by_code(code)
            assert found is not None
            assert found["id"] == station["id"]

    hits = await reader.search_stations("ayutthaya", 10)
    assert hits
    assert all("ayutthaya" in s["name"].lower() for s in hits[:1])


async def test_train_timetables_are_ordered_and_consistent(
    snapshot: Snapshot,
) -> None:
    reader = snapshot.reader
    trains, _ = await reader.list_trains(1, snapshot.trains)
    by_train = await reader.get_schedules_by_trains([t["id"] for t in trains])
    stops_seen = 0
    for train in trains:
        assert (await reader.get_train_by_number(train["train_number"]))["id"] == train[
            "id"
        ]
        stops = await reader.get_train_schedule(train["id"])
        sequences = [s["sequence"] for s in stops]
        assert sequences == sorted(sequences), train["train_number"]
        assert [s["id"] for s in stops] == [s["id"] for s in by_train[train["id"]]]
        stops_seen += len(stops)
    assert stops_seen == snapshot.schedules

    express = [t for t in trains if t["train_type"] == trains[0]["train_type"]]
    filtered, total = await reader.list_trains(
        1, snapshot.trains, train_type=trains[0]["train_type"]
    )
    assert total == len(express)
    assert {t["id"] for t in filtered} == {t["id"] for t in express}


async def test_station_boards_list_the_trains_that_call(snapshot: Snapshot) -> None:
    reader = snapshot.reader
    served = await reader.get_station_ids_with_schedules()
    assert served
    calls: Counter[int] = Counter()
    trains, _ = await reader.list_trains(1, snapshot.trains)
    by_train = await reader.get_schedules_by_trains([t["id"] for t in trains])
    for stops in by_train.values():
        calls.update(s["station_id"] for s in stops if s.get("station_id"))
    busiest = calls.most_common(1)[0][0]
    assert busiest in served

    board = await reader.get_station_schedule(busiest)
    assert len(board) == calls[busiest]
    assert {s["station_id"] for s in board} == {busiest}

    departures = await reader.get_upcoming_departures(busiest, time(6, 0), 0, 5)
    assert 0 < len(departures) <= 5
    times = [s["departure_time"] for s in departures]
    assert times == sorted(times)
    assert all(t >= "06:00" for t in times)


async def test_every_train_has_geometry_and_a_movement_plan(
    snapshot: Snapshot,
) -> None:
    reader = snapshot.reader
    trains, _ = await reader.list_trains(1, snapshot.trains)
    ids = [t["id"] for t in trains]

    geometry = await reader.get_train_geometry_bulk(ids)
    valid = [g for g in geometry.values() if g.valid]
    assert len(valid) == len(ids)
    for g in valid:
        assert len(g.coords) >= 2
        distances = [p.distance_m for p in g.stop_positions]
        assert distances == sorted(distances)

    plans = await reader.get_movement_plans_bulk(ids)
    assert sum(plan is not None for plan in plans.values()) == snapshot.planned_trains
    # Almost every timetable must yield a usable plan.
    assert snapshot.planned_trains >= 0.98 * len(ids)


async def test_network_is_connected_to_itself(snapshot: Snapshot) -> None:
    reader = snapshot.reader
    edges = await reader.get_network_edges()
    nodes = await reader.get_network_nodes()
    assert edges
    assert nodes
    node_ids = {n["id"] for n in nodes}
    for edge in edges:
        ends = edge["properties"]
        assert ends["from_node_id"] in node_ids, edge["id"]
        assert ends["to_node_id"] in node_ids, edge["id"]
    adjacency = await reader.get_adjacency()
    assert {int(k) for k in adjacency} <= node_ids
    assert (await reader.get_topology()) != {}


async def test_simulation_pages_cover_every_train_once(snapshot: Snapshot) -> None:
    reader = snapshot.reader
    seen: list[int] = []
    skip = 0
    while page := await reader.get_all_trains_for_simulation(skip=skip, limit=25):
        seen.extend(t["id"] for t in page)
        skip += 25
    assert len(seen) == snapshot.trains
    assert len(set(seen)) == len(seen)
