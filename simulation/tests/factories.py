"""Builders for wire-contract objects used across tests."""

from __future__ import annotations

from railtwin_core.contracts import (
    ConsistSpec,
    Trajectory,
    TrajectoryFrame,
    TrajectoryMeta,
)

NOW_MS = 1_700_000_000_000


def make_trajectory(
    train_id: int, *, lon: float = 100.5, lat: float = 13.75
) -> Trajectory:
    return Trajectory(
        train_id=train_id,
        generated_at_ms=NOW_MS,
        valid_until_ms=NOW_MS + 600_000,
        route_coords=[(lon, lat), (lon + 0.1, lat + 0.1)],
        route_length_m=15_000.0,
        frames=[
            TrajectoryFrame(
                t_ms=NOW_MS,
                lon=lon,
                lat=lat,
                geom_fraction=0.0,
                head_distance_m=0.0,
                rotation_deg=45.0,
                speed_kmh=60.0,
            )
        ],
        consist=ConsistSpec.build(
            locomotive_length_m=20.0, car_count=8, car_length_m=20.0
        ),
        meta=TrajectoryMeta(
            train_id=train_id,
            train_number=str(train_id),
            train_type="express",
            color="#EF6C00",
            route_progress_pct=0.0,
            segment_progress_pct=0.0,
        ),
        bounds=(lon, lat, lon + 0.1, lat + 0.1),
    )
