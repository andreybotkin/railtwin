"""Viewport (bounding box) parsing and trajectory filtering."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from collections.abc import Mapping

type Trajectory = dict[str, Any]


def _clamp(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))


@dataclass(frozen=True, slots=True)
class BBox:
    min_lon: float
    min_lat: float
    max_lon: float
    max_lat: float

    @classmethod
    def parse(cls, raw: str | None) -> Self | None:
        """Parse ``minLon,minLat,maxLon,maxLat``.

        Corners may come in any order. Out-of-range values (map libraries
        report longitudes beyond ±180 when the world wraps) are clamped.
        """
        if raw is None:
            return None
        try:
            lon_a, lat_a, lon_b, lat_b = (float(part) for part in raw.split(","))
        except ValueError:
            return None
        if any(math.isnan(value) for value in (lon_a, lat_a, lon_b, lat_b)):
            return None
        return cls(
            _clamp(min(lon_a, lon_b), 180),
            _clamp(min(lat_a, lat_b), 90),
            _clamp(max(lon_a, lon_b), 180),
            _clamp(max(lat_a, lat_b), 90),
        )

    def expanded(self, *, ratio: float, min_degrees: float) -> BBox:
        lon_pad = max((self.max_lon - self.min_lon) * ratio, min_degrees)
        lat_pad = max((self.max_lat - self.min_lat) * ratio, min_degrees)
        return BBox(
            self.min_lon - lon_pad,
            self.min_lat - lat_pad,
            self.max_lon + lon_pad,
            self.max_lat + lat_pad,
        )

    def contains(self, lon: float, lat: float) -> bool:
        return (
            self.min_lon <= lon <= self.max_lon and self.min_lat <= lat <= self.max_lat
        )


def head_position(trajectory: Trajectory) -> tuple[float, float] | None:
    """Return the (lon, lat) of the first frame, falling back to the route start."""
    frames = trajectory.get("frames") or []
    if frames:
        head = frames[0]
        return float(head["lon"]), float(head["lat"])
    route = trajectory.get("route_coords") or []
    if route:
        return float(route[0][0]), float(route[0][1])
    return None


@dataclass(frozen=True, slots=True)
class ViewportFilter:
    """Selects trajectories whose head is inside a (padded) viewport."""

    buffer_ratio: float
    min_buffer_degrees: float

    def select(
        self, heads: Mapping[int, tuple[float, float] | None], bbox: BBox | None
    ) -> set[int]:
        """Ids whose head position (see :func:`head_position`) is in view."""
        if bbox is None:
            return set(heads)
        area = bbox.expanded(
            ratio=self.buffer_ratio, min_degrees=self.min_buffer_degrees
        )
        return {
            train_id
            for train_id, head in heads.items()
            if head is not None and area.contains(*head)
        }
