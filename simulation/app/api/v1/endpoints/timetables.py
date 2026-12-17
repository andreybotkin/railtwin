"""Planned movement of every timetabled train, live or not.

``/trains/trajectories`` (gateway) covers trains under way; these endpoints
cover the whole timetable, so search can find a train before it departs.
"""

from fastapi import APIRouter, HTTPException, Response, status

from app.api.dependencies import TimetableServiceDep
from app.schemas.timetable import TimetableCatalogResponse, TimetableDetailResponse

router = APIRouter()

#: ``running_now`` and ``next_departure`` move with the clock; a minute of
#: staleness is fine for search, and the catalogue is the same for everyone.
_CACHE_CONTROL = "public, max-age=60"


@router.get(
    "",
    response_model=TimetableCatalogResponse,
    summary="Every timetabled train",
    description=(
        "All trains in the timetable with origin, destination, times, service "
        "days and the next departure, whether or not they run right now."
    ),
)
async def list_timetables(
    service: TimetableServiceDep, response: Response
) -> TimetableCatalogResponse:
    response.headers["Cache-Control"] = _CACHE_CONTROL
    return await service.catalog()


@router.get(
    "/{train_id}",
    response_model=TimetableDetailResponse,
    summary="Planned movement of one train",
    description=(
        "Stops with times and positions, the track the train follows, and its "
        "coming departures."
    ),
)
async def get_timetable(
    service: TimetableServiceDep, train_id: int, response: Response
) -> TimetableDetailResponse:
    detail = await service.detail(train_id)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Train {train_id} not found",
        )
    response.headers["Cache-Control"] = _CACHE_CONTROL
    return detail
