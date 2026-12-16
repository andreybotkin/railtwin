"""SetupRunner sequencing and the CLI exit-code contract."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest

from app import cli
from app.application.runner import SetupReport, SetupRunner


def _runner(**results: dict[str, Any]) -> SetupRunner:
    runner = SetupRunner(AsyncMock(), database_url="postgresql+asyncpg://unused")
    defaults = {"success": True}
    runner.run_migrations = AsyncMock(return_value=results.get("migrations", defaults))  # type: ignore[method-assign]
    runner.run_railroad = AsyncMock(return_value=results.get("railroad", defaults))  # type: ignore[method-assign]
    runner.run_topology = AsyncMock(return_value=results.get("topology", defaults))  # type: ignore[method-assign]
    runner.run_schedules = AsyncMock(return_value=results.get("schedules", defaults))  # type: ignore[method-assign]
    runner.run_movement_plans = AsyncMock(  # type: ignore[method-assign]
        return_value=results.get("movement_plans", defaults)
    )
    return runner


async def test_force_is_propagated_to_every_rebuildable_step() -> None:
    runner = _runner()

    report = await runner.run_all(force=True)

    assert report.succeeded
    runner.run_railroad.assert_awaited_once_with(force=True)  # type: ignore[attr-defined]
    runner.run_topology.assert_awaited_once_with(force=True)  # type: ignore[attr-defined]
    runner.run_movement_plans.assert_awaited_once_with(force=True)  # type: ignore[attr-defined]


async def test_failed_migration_aborts_the_run() -> None:
    runner = _runner(migrations={"success": False, "error": "boom"})

    report = await runner.run_all()

    assert report.failed_step == "migrations"
    runner.run_railroad.assert_not_awaited()  # type: ignore[attr-defined]


async def test_derived_data_failures_do_not_fail_the_run() -> None:
    runner = _runner(
        topology={"error": "no graph"}, movement_plans={"error": "no plans"}
    )

    report = await runner.run_all()

    assert report.succeeded
    assert set(report.steps) == {
        "migrations",
        "railroad",
        "topology",
        "schedules",
        "movement_plans",
    }


def test_single_step_report_treats_skips_as_success() -> None:
    assert SetupReport.single("railroad", {"skipped": True, "error": "x"}).succeeded
    assert not SetupReport.single("railroad", {"error": "x"}).succeeded


@pytest.mark.parametrize("argv", [[], ["unknown"], ["schedules", "--force"]])
def test_cli_rejects_invalid_arguments(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main(argv)
    assert exc_info.value.code == 2
