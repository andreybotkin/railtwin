"""The schedule load commits as a whole or not at all."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import pytest

from app.application.runner import SetupReport, _as_dict
from app.application.use_cases import init_schedules
from app.application.use_cases.init_schedules import InitSchedulesUseCase
from app.domain.schedule.entities import ScheduleStopData, TrainData
from app.domain.schedule.repository import ScheduleRepository

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


class _FakeSession:
    """Records how the outer transaction and the savepoints ended."""

    def __init__(self) -> None:
        self.outcome: str | None = None
        self.savepoints: list[str] = []

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[None]:
        try:
            yield
        except BaseException:
            self.outcome = "rollback"
            raise
        self.outcome = "commit"

    @asynccontextmanager
    async def begin_nested(self) -> AsyncIterator[None]:
        try:
            yield
        except BaseException:
            self.savepoints.append("rollback")
            raise
        self.savepoints.append("release")


class _FakeRepo(ScheduleRepository):
    def __init__(
        self, failing: set[str] | None = None, *, routes_fail: bool = False
    ) -> None:
        self.failing = failing or set()
        self.routes_fail = routes_fail
        self.saved: list[str] = []
        self.reset = False

    async def reset_source_timetable(self) -> None:
        self.reset = True

    async def upsert_train(self, train: TrainData) -> int:
        if train.train_number in self.failing:
            raise ValueError(f"cannot save {train.train_number}")
        self.saved.append(train.train_number)
        return len(self.saved)

    async def replace_schedules(self, train_id: int, train: TrainData) -> int:
        return len(train.stops)

    async def count_trains(self) -> int:
        return len(self.saved)

    async def assign_routes_by_station_match(self, min_matches: int = 2) -> int:
        if self.routes_fail:
            raise RuntimeError("no routes")
        return len(self.saved)

    async def bind_route_stations_for_assigned_trains(self) -> int:
        return len(self.saved)


def _train(number: str) -> TrainData:
    return TrainData(
        train_number=number,
        train_type="local",
        route_type="northern",
        stops=[
            ScheduleStopData("Origin", 1, departure_time="08:00"),
            ScheduleStopData("Terminal", 2, arrival_time="09:00"),
        ],
    )


@pytest.fixture
def trains(monkeypatch: pytest.MonkeyPatch) -> list[TrainData]:
    loaded = [_train(str(number)) for number in range(1, 21)]
    monkeypatch.setattr(init_schedules, "read_all_raw_schedules", lambda: loaded)
    return loaded


async def _run(
    repo: _FakeRepo, session: _FakeSession, *, max_failed_ratio: float = 0.05
) -> init_schedules.ScheduleInitResult:
    @asynccontextmanager
    async def session_factory() -> AsyncIterator[_FakeSession]:
        yield session

    return await InitSchedulesUseCase.run(
        session_factory,  # type: ignore[arg-type]
        repository_factory=lambda _session, _issues: repo,
        max_failed_ratio=max_failed_ratio,
    )


@pytest.mark.usefixtures("trains")
async def test_a_sound_load_commits_once_with_routes_assigned() -> None:
    repo, session = _FakeRepo(failing={"7"}), _FakeSession()

    result = await _run(repo, session)

    assert result.success and result.error is None
    assert session.outcome == "commit"
    assert repo.reset
    assert result.trains_loaded == 19
    assert result.errors == 1
    assert result.failed_trains[0]["train_number"] == "7"
    assert session.savepoints.count("rollback") == 1
    assert result.routes_assigned == 19


@pytest.mark.usefixtures("trains")
async def test_too_many_failed_trains_roll_the_whole_load_back() -> None:
    repo, session = _FakeRepo(failing={"1", "2"}), _FakeSession()

    result = await _run(repo, session)

    assert not result.success
    assert session.outcome == "rollback"
    assert result.error is not None and "2 of 20" in result.error
    assert result.trains_loaded == 0
    assert result.errors == 2


@pytest.mark.usefixtures("trains")
async def test_failed_route_assignment_rolls_the_whole_load_back() -> None:
    repo, session = _FakeRepo(routes_fail=True), _FakeSession()

    result = await _run(repo, session)

    assert not result.success
    assert session.outcome == "rollback"
    assert result.error is not None and "Route assignment failed" in result.error


@pytest.mark.usefixtures("trains")
async def test_unexpected_errors_roll_back_and_propagate() -> None:
    class _Broken(_FakeRepo):
        async def reset_source_timetable(self) -> None:
            raise ConnectionError("database went away")

    session = _FakeSession()
    with pytest.raises(ConnectionError):
        await _run(_Broken(), session)
    assert session.outcome == "rollback"


@pytest.mark.usefixtures("trains")
async def test_a_rolled_back_load_fails_the_setup_step() -> None:
    result = await _run(_FakeRepo(routes_fail=True), _FakeSession())

    assert not SetupReport.single("schedules", _as_dict(result)).succeeded
