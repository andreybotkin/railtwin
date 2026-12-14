"""Orchestrates the database setup steps.

``run_all`` is the job's default: migrate the schema, import the railroad
network, build the topology graph, load timetables and precompute movement
plans. Every step is idempotent, so the job can be re-run after a failure or a
data update; ``force`` replaces source data even when it is already loaded
(needed when a new image ships corrected KML/JSON while PostgreSQL keeps its
volume).

Failure policy: migrations and the railroad import are prerequisites and abort
the run; topology and movement plans are derived data whose failure degrades
the simulation but does not block the timetable import.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from alembic import command
from alembic.config import Config

from app.application.use_cases.build_movement_plans import BuildMovementPlansUseCase
from app.application.use_cases.build_network_topology import (
    BuildNetworkTopologyUseCase,
)
from app.application.use_cases.init_railroad import InitRailroadUseCase
from app.application.use_cases.init_schedules import InitSchedulesUseCase
from app.config import PROJECT_ROOT
from app.infrastructure.database.repositories.movement_plan import (
    SqlMovementPlanRepository,
)
from app.infrastructure.database.repositories.network import SqlNetworkRepository
from app.infrastructure.database.repositories.railroad import SqlRailroadRepository
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

logger = get_logger(__name__)

StepResult = dict[str, Any]


def alembic_config(database_url: str) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", database_url)
    config.attributes["configure_logger"] = False
    return config


def _as_dict(result: object) -> StepResult:
    """Serialise a use-case result dataclass without empty fields."""
    return {
        key: value
        for key, value in asdict(result).items()  # type: ignore[call-overload]
        if value is not None
    }


@dataclass
class SetupReport:
    steps: dict[str, StepResult] = field(default_factory=dict)
    failed_step: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.failed_step is None

    @classmethod
    def single(cls, step: str, result: StepResult) -> SetupReport:
        """Report of a one-step command; a skipped step is not a failure."""
        failed = bool(result.get("error")) and not result.get("skipped")
        return cls(steps={step: result}, failed_step=step if failed else None)


class SetupRunner:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        database_url: str,
    ) -> None:
        self._session_factory = session_factory
        self._database_url = database_url

    async def run_all(self, *, force: bool = False) -> SetupReport:
        report = SetupReport()

        report.steps["migrations"] = await self.run_migrations()
        if not report.steps["migrations"]["success"]:
            report.failed_step = "migrations"
            return report

        railroad = await self.run_railroad(force=force)
        report.steps["railroad"] = railroad
        if railroad.get("error") and not railroad.get("skipped"):
            report.failed_step = "railroad"
            return report

        report.steps["topology"] = await self.run_topology(force=force)
        report.steps["schedules"] = await self.run_schedules()
        report.steps["movement_plans"] = await self.run_movement_plans(force=force)
        if report.steps["schedules"].get("error"):
            report.failed_step = "schedules"
        for step in ("topology", "movement_plans"):
            if report.steps[step].get("error"):
                logger.warning("derived_data_step_failed", step=step)
        return report

    async def run_migrations(self) -> StepResult:
        """``alembic upgrade head`` (in a thread: Alembic's env runs its own loop)."""
        try:
            await asyncio.to_thread(
                command.upgrade, alembic_config(self._database_url), "head"
            )
        except Exception as exc:
            logger.exception("migrations_failed")
            return {"success": False, "error": str(exc)}
        logger.info("migrations_applied")
        return {"success": True}

    async def run_railroad(self, *, force: bool = False) -> StepResult:
        return await self._guarded(
            "railroad",
            lambda session: InitRailroadUseCase(SqlRailroadRepository(session)).execute(
                force=force
            ),
        )

    async def run_topology(self, *, force: bool = False) -> StepResult:
        return await self._guarded(
            "topology",
            lambda session: BuildNetworkTopologyUseCase(
                SqlNetworkRepository(session)
            ).execute(force=force),
        )

    async def run_movement_plans(self, *, force: bool = False) -> StepResult:
        return await self._guarded(
            "movement_plans",
            lambda session: BuildMovementPlansUseCase(
                SqlMovementPlanRepository(session)
            ).execute(force=force),
        )

    async def run_schedules(self) -> StepResult:
        try:
            result = await InitSchedulesUseCase.run(self._session_factory)
        except Exception as exc:
            logger.exception("step_failed", step="schedules")
            return {"success": False, "error": str(exc)}
        return _as_dict(result)

    async def _guarded(self, step: str, use_case: Any) -> StepResult:
        """Run one use case in its own transaction; report errors as data."""
        try:
            async with self._session_factory() as session, session.begin():
                result = await use_case(session)
        except Exception as exc:
            logger.exception("step_failed", step=step)
            return {"success": False, "error": str(exc)}
        return _as_dict(result)
