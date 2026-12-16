"""Kubernetes-style liveness/readiness endpoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from railtwin_core.observability.logging import get_logger

logger = get_logger(__name__)

ReadinessCheck = Callable[[], Awaitable[None]]
"""Raises any exception when a dependency is not ready."""


class HealthStatus(BaseModel):
    status: Literal["ok", "ready", "not_ready"]
    detail: str | None = None


def health_router(*checks: ReadinessCheck) -> APIRouter:
    """``/health`` is a cheap liveness probe; ``/ready`` runs every check."""
    router = APIRouter(tags=["Health"])

    @router.get("/health", response_model=HealthStatus)
    async def health() -> HealthStatus:
        return HealthStatus(status="ok")

    @router.get(
        "/ready",
        response_model=HealthStatus,
        responses={503: {"model": HealthStatus}},
    )
    async def ready() -> HealthStatus | JSONResponse:
        for check in checks:
            try:
                await check()
            except Exception as exc:
                logger.warning(
                    "readiness_check_failed", check=check.__name__, error=str(exc)
                )
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content=HealthStatus(
                        status="not_ready", detail=check.__name__
                    ).model_dump(),
                )
        return HealthStatus(status="ready")

    return router
