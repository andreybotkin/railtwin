"""TrajectoryEngine orchestration: batching, delays and movement-plan routing.

The pure builders are replaced with recorders, so these tests pin down *which*
builder runs for a train and with which inputs, not the geometry they produce.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

import app.services.simulation as engine_module
from app.domain.geometry.train_route import TrainGeometry
from app.domain.movement_plan import PlannedMovementSegment, PlannedTrainRun
from app.services.simulation import EngineOptions, TrajectoryEngine
from tests.factories import make_trajectory

_ROUTE = [[100.5, 13.75], [100.6, 14.35]]


def _train_payload(train_id: int) -> dict[str, Any]:
    return {"id": train_id, "train_number": str(train_id), "train_type": "express"}


def _schedule_payloads(train_id: int) -> list[dict[str, Any]]:
    return [
        {
            "id": 1,
            "train_id": train_id,
            "station_name": "Bangkok",
            "departure_time": "10:00:00",
            "sequence": 1,
        },
        {
            "id": 2,
            "train_id": train_id,
            "station_name": "Ayutthaya",
            "arrival_time": "12:00:00",
            "sequence": 2,
        },
    ]


def _plan(status: str = "ready") -> PlannedTrainRun:
    segment = PlannedMovementSegment(
        id=1,
        planned_run_id=99,
        sequence=1,
        segment_type="move",
        from_station_id=1,
        to_station_id=2,
        from_schedule_id=1,
        to_schedule_id=2,
        start_time_minutes=600.0,
        end_time_minutes=720.0,
        start_day_offset=0,
        end_day_offset=0,
        start_distance_m=0.0,
        end_distance_m=70_000.0,
        start_geom_fraction=0.0,
        end_geom_fraction=1.0,
        start_edge_id=None,
        end_edge_id=None,
        planned_speed_kmh=60.0,
        quality_score=1.0,
    )
    return PlannedTrainRun(
        id=99,
        train_id=1,
        route_id=10,
        service_date=None,
        plan_version="20260101T000000",
        topology_version="topo-1",
        quality_score=1.0,
        status=status,  # type: ignore[arg-type]
        warnings=[],
        segments=[segment],
    )


@dataclass
class FakeReader:
    train_count: int = 1
    plans: dict[int, PlannedTrainRun | None] = field(default_factory=dict)
    geometry_valid: bool = True
    plan_requests: int = 0

    async def get_all_trains_for_simulation(
        self, *, skip: int, limit: int
    ) -> list[dict[str, Any]]:
        ids = range(1, self.train_count + 1)
        return [_train_payload(i) for i in ids][skip : skip + limit]

    async def get_schedules_by_trains(
        self, train_ids: list[int]
    ) -> dict[int, list[dict[str, Any]]]:
        return {i: _schedule_payloads(i) for i in train_ids}

    async def get_train_geometry_bulk(
        self, train_ids: list[int]
    ) -> dict[int, TrainGeometry]:
        return {
            i: TrainGeometry(
                valid=self.geometry_valid,
                coords=_ROUTE if self.geometry_valid else [],
                distance_km=70.0,
                source="route",
            )
            for i in train_ids
        }

    async def get_movement_plans_bulk(
        self, train_ids: list[int]
    ) -> dict[int, PlannedTrainRun | None]:
        self.plan_requests += 1
        return {i: self.plans.get(i) for i in train_ids}


@dataclass
class FakeDelays:
    delays: dict[str, int] = field(default_factory=dict)

    async def read(self) -> dict[str, int]:
        return self.delays


@dataclass
class Builders:
    """Records calls to both trajectory builders."""

    resolver_result: Any = "planned"
    resolver_error: Exception | None = None
    resolved: list[int] = field(default_factory=list)
    built: list[dict[str, Any]] = field(default_factory=list)

    def resolve(self, **kwargs: Any) -> Any:
        self.resolved.append(kwargs["train"].id)
        if self.resolver_error is not None:
            raise self.resolver_error
        return self.resolver_result

    def build(self, train: Any, *args: Any, **kwargs: Any) -> Any:
        self.built.append({"train_id": train.id, **kwargs})
        return "physics"


@pytest.fixture
def builders(monkeypatch: pytest.MonkeyPatch) -> Builders:
    recorder = Builders()
    monkeypatch.setattr(engine_module, "resolve_trajectory", recorder.resolve)
    monkeypatch.setattr(engine_module, "build_trajectory", recorder.build)
    # The recorded "trajectories" are markers, not models: publish them as is.
    monkeypatch.setattr(engine_module, "window_trajectory", lambda t, _line: t)
    monkeypatch.setattr(engine_module, "full_route", lambda t: t)
    return recorder


def _engine(
    reader: FakeReader,
    *,
    delays: dict[str, int] | None = None,
    clock_minutes: float = 11 * 60,
    **options: bool,
) -> TrajectoryEngine:
    return TrajectoryEngine(
        reader,
        FakeDelays(delays or {}),
        EngineOptions(**options),
        clock=lambda: clock_minutes,
    )


async def test_plans_disabled_uses_physics_and_skips_plan_lookup(
    builders: Builders,
) -> None:
    reader = FakeReader(plans={1: _plan()})

    snapshot = await _engine(reader).compute(topology_version="topo-1")

    assert snapshot.trajectories == ["physics"]
    assert builders.resolved == []
    assert reader.plan_requests == 0
    assert builders.built[0]["topology_version"] == "topo-1"


async def test_usable_plan_is_replayed(builders: Builders) -> None:
    reader = FakeReader(plans={1: _plan()})

    snapshot = await _engine(reader, movement_plan_runtime_enabled=True).compute(
        topology_version=None
    )

    assert snapshot.trajectories == ["planned"]
    assert builders.built == []


@pytest.mark.parametrize(
    ("plan", "resolver_result", "resolver_error"),
    [
        pytest.param(None, "planned", None, id="no-plan"),
        pytest.param(_plan(status="invalid"), "planned", None, id="unusable-plan"),
        pytest.param(_plan(), None, None, id="resolver-returns-none"),
        pytest.param(_plan(), None, RuntimeError("boom"), id="resolver-raises"),
    ],
)
async def test_falls_back_to_physics(
    builders: Builders,
    plan: PlannedTrainRun | None,
    resolver_result: Any,
    resolver_error: Exception | None,
) -> None:
    builders.resolver_result = resolver_result
    builders.resolver_error = resolver_error
    reader = FakeReader(plans={1: plan})

    snapshot = await _engine(reader, movement_plan_runtime_enabled=True).compute(
        topology_version=None
    )

    assert snapshot.trajectories == ["physics"]


async def test_strict_mode_skips_trains_without_a_replayable_plan(
    builders: Builders,
) -> None:
    reader = FakeReader(plans={1: None})

    snapshot = await _engine(
        reader,
        movement_plan_runtime_enabled=True,
        movement_plan_fallback_enabled=False,
    ).compute(topology_version=None)

    assert snapshot.trajectories == []
    assert builders.built == []
    assert 1 in snapshot.stop_sequences  # the timetable is still published


async def test_trains_with_invalid_geometry_are_counted_and_skipped(
    builders: Builders,
) -> None:
    snapshot = await _engine(FakeReader(geometry_valid=False)).compute(
        topology_version=None
    )

    assert snapshot.trajectories == []
    assert snapshot.skipped_invalid_geometry == 1


async def test_trains_outside_their_service_window_are_ignored(
    builders: Builders,
) -> None:
    snapshot = await _engine(FakeReader(), clock_minutes=20 * 60).compute(
        topology_version=None
    )

    assert snapshot.trajectories == []
    assert snapshot.stop_sequences == {}


async def test_delay_is_looked_up_by_train_number(builders: Builders) -> None:
    await _engine(FakeReader(), delays={"1": 15}).compute(topology_version=None)

    assert builders.built[0]["delay"] == 15


async def test_large_fleets_are_processed_in_batches_with_cooperative_yields(
    builders: Builders, monkeypatch: pytest.MonkeyPatch
) -> None:
    yields: list[float] = []

    async def fake_sleep(delay: float) -> None:
        yields.append(delay)

    monkeypatch.setattr(engine_module.asyncio, "sleep", fake_sleep)
    reader = FakeReader(train_count=engine_module._TRAIN_BATCH_SIZE + 30)

    snapshot = await _engine(reader).compute(topology_version=None)

    assert len(snapshot.trajectories) == reader.train_count
    assert len(yields) == reader.train_count // engine_module._COOPERATIVE_YIELD_EVERY


async def test_trajectories_carry_a_window_and_the_full_route_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real windowing step, with a long route and measured lines reused."""
    route = [[100.0 + i * 0.01, 13.0] for i in range(101)]
    trajectory = make_trajectory(1).model_copy(
        update={"route_coords": [tuple(p) for p in route], "route_length_m": 108_000}
    )
    monkeypatch.setattr(engine_module, "resolve_trajectory", lambda **_: trajectory)
    measured: list[int] = []

    class CountingPolyline(engine_module.Polyline):  # type: ignore[name-defined, misc]
        def __init__(self, coords: Any) -> None:
            measured.append(len(coords))
            super().__init__(coords)

    monkeypatch.setattr(engine_module, "Polyline", CountingPolyline)
    reader = FakeReader(plans={1: _plan()})
    monkeypatch.setattr(
        reader,
        "get_train_geometry_bulk",
        _async_return(
            {
                1: TrainGeometry(
                    valid=True, coords=route, distance_km=108.0, source="route"
                )
            }
        ),
    )
    engine = _engine(reader, movement_plan_runtime_enabled=True)

    first = await engine.compute(topology_version=None)
    second = await engine.compute(topology_version=None)

    published = first.trajectories[0]
    assert len(published.route_coords) < len(route)
    assert published.route_window != (0.0, 1.0)
    assert len(first.routes[1].route_coords) == len(route)
    assert second.routes[1] == first.routes[1]
    assert measured == [len(route)]  # measured once, reused by the next tick


def _async_return(value: Any) -> Any:
    async def call(*_: Any, **__: Any) -> Any:
        return value

    return call


async def test_overnight_formation_matches_departure_date(redis, monkeypatch):
    from datetime import datetime

    from railtwin_core.contracts.trajectory import Formation, Vehicle
    from railtwin_core.formations import FormationStore

    monkeypatch.setattr(
        engine_module.clock,
        "bangkok_now",
        lambda: datetime(2026, 12, 18, 1, tzinfo=engine_module.clock.BANGKOK),
    )
    monkeypatch.setattr(
        engine_module.clock, "candidate_current_minutes", lambda *a, **kw: 1500
    )
    monkeypatch.setattr(
        engine_module, "build_trajectory", lambda *a, **kw: make_trajectory(1)
    )
    store = FormationStore(redis)
    engine = TrajectoryEngine(FakeReader(), FakeDelays(), formations=store)
    run = Formation(runhash="abc", source="tts", vehicles=[Vehicle(kind="seat")])
    await store.replace({"1:2026-12-18": run})
    assert (await engine.compute(topology_version=None)).trajectories[
        0
    ].consist.formation is None
    await store.replace({"1:2026-12-17": run})
    result = (await engine.compute(topology_version=None)).trajectories[0].consist
    assert result.formation == run and result.car_count == 1


async def test_engine_skips_cancelled_trains_and_uses_live_tts_snapshot(
    redis, monkeypatch
):
    from railtwin_core.contracts import LiveTrainState, LiveTtsSnapshot
    from railtwin_core.delays import LiveTtsStore

    monkeypatch.setattr(
        engine_module.clock, "candidate_current_minutes", lambda *a, **kw: 610
    )
    recorded_delays: list[int] = []

    def fake_build(*args: Any, **kwargs: Any) -> Any:
        recorded_delays.append(kwargs["delay"])
        return make_trajectory(args[0].id)

    monkeypatch.setattr(engine_module, "build_trajectory", fake_build)
    live_store = LiveTtsStore(redis)
    await live_store.replace(
        LiveTtsSnapshot(
            collected_at_ms=1_700_000_000_000,
            trains={
                "1": LiveTrainState(
                    train_number="1",
                    runhash="run1",
                    delay_minutes=14,
                    delay_cause_en="Track maintenance",
                ),
                "2": LiveTrainState(
                    train_number="2",
                    runhash="run2",
                    cancelled=True,
                ),
            },
            cancelled_trains=["2"],
        )
    )
    engine = TrajectoryEngine(
        FakeReader(train_count=2), FakeDelays(), live_tts=live_store
    )
    snapshot = await engine.compute(topology_version=None)
    assert len(snapshot.trajectories) == 1
    assert snapshot.trajectories[0].train_id == 1
    assert snapshot.skipped_cancelled == 1
    assert recorded_delays == [14]


async def test_saved_consist_survives_empty_live_run(redis, monkeypatch):
    from app.domain.timetable import clock
    from railtwin_core.contracts.trajectory import Formation, Vehicle
    from railtwin_core.formations import FormationStore

    saved = make_trajectory(1).consist.with_formation(
        Formation(
            runhash="old",
            source="tts",
            vehicles=[Vehicle(kind="crew"), Vehicle(kind="seat")],
        )
    )
    reader = FakeReader()

    async def trains(**kwargs):
        return [{**_train_payload(1), "saved_consist": saved.model_dump(mode="json")}]

    monkeypatch.setattr(reader, "get_all_trains_for_simulation", trains)
    monkeypatch.setattr(
        engine_module, "build_trajectory", lambda *a, **kw: make_trajectory(1)
    )
    store = FormationStore(redis)
    key = f"1:{clock.bangkok_now().date()}"
    engine = TrajectoryEngine(reader, FakeDelays(), clock=lambda: 660, formations=store)
    await store.replace({key: Formation(runhash="new")})
    snapshot = await engine.compute(topology_version=None)
    assert snapshot.trajectories[0].consist == saved
    live = Formation(runhash="new", source="tts", vehicles=[Vehicle(kind="seat")])
    await store.replace({key: live})
    snapshot = await engine.compute(topology_version=None)
    assert snapshot.trajectories[0].consist.formation == live
