"""FastAPI dependencies.

Long-lived clients (Redis, the database engine) are created once in the
application lifespan and stored on ``app.state``; dependencies only read them,
so tests can swap any of them without monkeypatching module globals.
"""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.repositories.reference_snapshot import RedisReferenceReader
from app.services.movement_plan import MovementPlanService
from app.services.route import RouteService
from app.services.schedule import ScheduleService
from app.services.station import StationService
from app.services.timetable import TimetableService
from app.services.train import TrainService


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_reader(request: Request) -> RedisReferenceReader:
    reader: RedisReferenceReader = request.app.state.reader
    return reader


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ReaderDep = Annotated[RedisReferenceReader, Depends(get_reader)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_station_service(reader: ReaderDep) -> StationService:
    return StationService(reader)


def get_route_service(reader: ReaderDep) -> RouteService:
    return RouteService(reader)


def get_train_service(reader: ReaderDep) -> TrainService:
    return TrainService(reader)


def get_schedule_service(reader: ReaderDep) -> ScheduleService:
    return ScheduleService(reader)


def get_timetable_service(reader: ReaderDep) -> TimetableService:
    return TimetableService(reader)


def get_movement_plan_service(
    session: SessionDep, settings: SettingsDep
) -> MovementPlanService:
    if not settings.movement_plan_diagnostics_enabled:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="Movement plan diagnostics are disabled"
        )
    return MovementPlanService(session)


StationServiceDep = Annotated[StationService, Depends(get_station_service)]
RouteServiceDep = Annotated[RouteService, Depends(get_route_service)]
TrainServiceDep = Annotated[TrainService, Depends(get_train_service)]
ScheduleServiceDep = Annotated[ScheduleService, Depends(get_schedule_service)]
TimetableServiceDep = Annotated[TimetableService, Depends(get_timetable_service)]
MovementPlanServiceDep = Annotated[
    MovementPlanService, Depends(get_movement_plan_service)
]
