"""Simulation configuration (environment variables, case-insensitive).

The same settings serve both processes built from this package:

* ``app.main``   — the read-only query API (``uvicorn app.main:app``);
* ``app.worker`` — the trajectory publisher (``python -m app.worker``).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, PostgresDsn

from railtwin_core.settings import CorsSettingsMixin, ServiceSettings


class Settings(ServiceSettings, CorsSettingsMixin):
    service_name: str = "simulation"
    app_version: str = "2.0.0"

    database_url: PostgresDsn = PostgresDsn(
        "postgresql+asyncpg://postgres:postgres@localhost:5432/railway_db"
    )
    db_pool_size: int = Field(5, ge=1)
    db_max_overflow: int = Field(5, ge=0)

    # Reference-data read model (PostgreSQL -> Redis snapshot).
    reference_data_namespace: str = "sim:ref:v1"
    reference_data_batch_size: int = Field(500, ge=1)

    # Worker: how often every active trajectory is recomputed and published.
    # The frontend interpolates between frames, so 10-20 s is plenty.
    publish_interval_seconds: float = Field(20.0, ge=5)
    trajectory_lookahead_seconds: int = Field(600, ge=60)
    trajectory_step_seconds: int = Field(10, ge=1)

    # Worker: only one replica publishes at a time (Redis lease).
    leader_lock_ttl_seconds: float = Field(30.0, ge=5)
    worker_http_port: int = Field(9100, ge=1, le=65535)

    # Movement plans: read-only diagnostics endpoints in the API, and the
    # precomputed-plan fast path in the worker (with optional physics fallback).
    movement_plan_diagnostics_enabled: bool = True
    movement_plan_runtime_enabled: bool = False
    movement_plan_fallback_enabled: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
