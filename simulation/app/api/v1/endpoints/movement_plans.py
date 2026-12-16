"""Read-only diagnostics for precomputed movement plans.

Served straight from PostgreSQL (plans are large and rarely read) and switched
off with ``MOVEMENT_PLAN_DIAGNOSTICS_ENABLED=false``. The gateway does not
expose these routes publicly.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.dependencies import MovementPlanServiceDep
from app.schemas.movement_plan import (
    MovementPlanSummary,
    PlannedRunDetail,
    PlannedRunListResponse,
    PlannedRunSummary,
    WarningCodeInfo,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


@router.get(
    "/summary",
    response_model=MovementPlanSummary,
    summary="Aggregate movement plan statistics",
)
async def get_summary(
    service: MovementPlanServiceDep,
) -> MovementPlanSummary:
    """Return aggregate counts, quality statistics, and top warning codes."""
    return await service.get_summary()


# ---------------------------------------------------------------------------
# By train
# ---------------------------------------------------------------------------


@router.get(
    "/trains/{train_id}",
    response_model=list[PlannedRunSummary],
    summary="Planned runs for a specific train",
)
async def get_runs_for_train(
    train_id: int,
    service: MovementPlanServiceDep,
) -> list[PlannedRunSummary]:
    """Return all planned runs for *train_id*, newest first."""
    return await service.get_runs_for_train(train_id)


# ---------------------------------------------------------------------------
# By route
# ---------------------------------------------------------------------------


@router.get(
    "/routes/{route_id}",
    response_model=PlannedRunListResponse,
    summary="Planned runs for a specific route",
)
async def get_runs_for_route(
    route_id: int,
    service: MovementPlanServiceDep,
    status: Annotated[str | None, Query(description="Filter by status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PlannedRunListResponse:
    """Return planned runs for *route_id*, paginated."""
    return await service.get_runs_for_route(
        route_id, status=status, limit=limit, offset=offset
    )


# ---------------------------------------------------------------------------
# Run detail
# ---------------------------------------------------------------------------


@router.get(
    "/runs/{planned_run_id}",
    response_model=PlannedRunDetail,
    summary="Full planned run with ordered segments",
)
async def get_run_detail(
    planned_run_id: int,
    service: MovementPlanServiceDep,
) -> PlannedRunDetail:
    """Return the full planned run including all segments ordered by sequence."""
    detail = await service.get_run_detail(planned_run_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Planned run not found")
    return detail


# ---------------------------------------------------------------------------
# Warning codes
# ---------------------------------------------------------------------------


@router.get(
    "/warnings",
    response_model=list[WarningCodeInfo],
    summary="Warning code frequencies across all runs",
)
async def get_warning_counts(
    service: MovementPlanServiceDep,
) -> list[WarningCodeInfo]:
    """Return warning code counts with severity and description metadata."""
    return await service.get_warning_counts()


# ---------------------------------------------------------------------------
# Problems
# ---------------------------------------------------------------------------


@router.get(
    "/problems",
    response_model=PlannedRunListResponse,
    summary="Degraded and invalid runs",
)
async def get_problems(
    service: MovementPlanServiceDep,
    warning_code: Annotated[
        str | None, Query(description="Filter to runs containing this warning code")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PlannedRunListResponse:
    """Return all degraded or invalid runs, optionally filtered by warning code."""
    return await service.get_problems(
        warning_code=warning_code, limit=limit, offset=offset
    )
