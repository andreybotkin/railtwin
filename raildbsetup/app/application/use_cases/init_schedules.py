"""Use case: initialize train schedules from the canonical raw timetable files.

Strategy:
    1. Read every raw JSON file from schedule/raw/.
    2. Validate all trains before writing to the database.
    3. In ONE transaction: replace source-managed train/schedule records from
       those files (each train in its own savepoint, so one bad train is
       skipped without losing the rest) and assign routes and route_stations.
    4. Commit only if the load is sound: route assignment succeeded and at
       most ``schedule_max_failed_ratio`` of the trains failed. Otherwise roll
       everything back, so the database keeps the previous timetable intact
       and the reference-data generation is not bumped.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.config import get_settings
from app.domain.schedule.service import ScheduleDomainService
from app.infrastructure.database.repositories.schedule import SqlScheduleRepository
from app.infrastructure.parsers.raw_schedule_reader import read_all_raw_schedules
from railtwin_core.observability.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    from app.domain.schedule.entities import TrainData
    from app.domain.schedule.repository import ScheduleRepository

logger = get_logger(__name__)


@dataclass
class ScheduleInitResult:
    skipped: bool = False
    success: bool = False
    trains_loaded: int = 0
    errors: int = 0
    routes_assigned: int = 0
    route_stations_bound: int = 0
    validation_errors: list[str] = field(default_factory=list)
    unresolved_stations: list[dict[str, str | None]] = field(default_factory=list)
    failed_trains: list[dict[str, str]] = field(default_factory=list)
    error: str | None = None


RepositoryFactory = Callable[
    ["AsyncSession", list[dict[str, str | None]]], "ScheduleRepository"
]


class InitSchedulesUseCase:
    """Initialization use case for train schedules.

    Use the class-method ``run`` entry point.
    """

    def __init__(self, repository: ScheduleRepository) -> None:
        self._svc = ScheduleDomainService(repository)

    @classmethod
    async def run(
        cls,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        repository_factory: RepositoryFactory | None = None,
        max_failed_ratio: float | None = None,
    ) -> ScheduleInitResult:
        """Load all raw files into the database, replacing source-managed timetables."""
        trains = read_all_raw_schedules()
        if not trains:
            source = get_settings().schedule_source_dir
            return ScheduleInitResult(error=f"No raw schedule data found in {source}")

        all_validation_errors: list[str] = []
        valid_trains: list[TrainData] = []
        for train in trains:
            errs = train.validate()
            if errs:
                all_validation_errors.extend(errs)
                logger.warning(
                    "Train failed validation, skipping",
                    train_number=train.train_number,
                    errors=errs,
                )
            else:
                valid_trains.append(train)

        if not valid_trains:
            return ScheduleInitResult(
                validation_errors=all_validation_errors,
                error="All trains failed validation; nothing to load",
            )

        if all_validation_errors:
            logger.warning(
                "Some trains had validation errors and were skipped",
                skipped=len(trains) - len(valid_trains),
                valid=len(valid_trains),
            )

        logger.info(
            "Replacing schedules from canonical raw files",
            trains_to_load=len(valid_trains),
        )
        result = ScheduleInitResult(validation_errors=all_validation_errors)
        max_failed_ratio = (
            get_settings().schedule_max_failed_ratio
            if max_failed_ratio is None
            else max_failed_ratio
        )
        try:
            async with session_factory() as session, session.begin():
                make_repo = repository_factory or _sql_repository
                repo = make_repo(session, result.unresolved_stations)
                await cls._replace(session, repo, valid_trains, result)
                failed_ratio = result.errors / len(valid_trains)
                if result.trains_loaded == 0 or failed_ratio > max_failed_ratio:
                    raise _LoadRejectedError(
                        f"{result.errors} of {len(valid_trains)} trains failed to "
                        f"save (limit {max_failed_ratio:.0%}); timetable left unchanged"
                    )
                svc = ScheduleDomainService(repo)
                try:
                    result.routes_assigned = await svc.assign_routes()
                    result.route_stations_bound = await svc.bind_route_stations()
                except Exception as exc:
                    raise _LoadRejectedError(
                        f"Route assignment failed: {exc}; timetable left unchanged"
                    ) from exc
        except _LoadRejectedError as exc:
            logger.error("Schedule load rolled back", reason=str(exc))
            result.error = str(exc)
            result.trains_loaded = 0
            result.routes_assigned = 0
            result.route_stations_bound = 0
            return result

        logger.info(
            "Schedule replacement committed",
            trains_loaded=result.trains_loaded,
            errors=result.errors,
            total=len(valid_trains),
            trains_updated=result.routes_assigned,
        )
        result.success = True
        return result

    @staticmethod
    async def _replace(
        session: AsyncSession,
        repo: ScheduleRepository,
        trains: list[TrainData],
        result: ScheduleInitResult,
    ) -> None:
        """Replace the source timetable; record per-train failures in ``result``."""
        await repo.reset_source_timetable()
        svc = ScheduleDomainService(repo)
        for train in trains:
            repo.set_current_train(train.train_number)
            try:
                async with session.begin_nested():
                    await svc.upsert_single_train(train)
            except Exception as exc:
                result.errors += 1
                result.failed_trains.append(
                    {"train_number": train.train_number, "error": str(exc)}
                )
                logger.error(
                    "Failed to save train schedule",
                    train_number=train.train_number,
                    error=str(exc),
                )
                continue
            result.trains_loaded += 1
            logger.debug(
                "Train schedule saved",
                train_number=train.train_number,
                stops=len(train.stops),
            )
        repo.set_current_train(None)


class _LoadRejectedError(Exception):
    """Raised inside the load transaction to roll it back."""


def _sql_repository(
    session: AsyncSession, issues: list[dict[str, str | None]]
) -> ScheduleRepository:
    return SqlScheduleRepository(session, issues=issues)
