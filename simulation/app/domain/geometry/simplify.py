"""Polyline simplification for display (Ramer–Douglas–Peucker)."""

from __future__ import annotations

import math

__all__ = ["simplify_lonlat"]

#: About 5 m at Thai latitudes: invisible at any map zoom a route is shown at.
DEFAULT_TOLERANCE_M = 5.0
_METRES_PER_DEGREE = 111_320.0


def _offset_m(
    point: list[float], start: list[float], end: list[float], cos_lat: float
) -> float:
    """Distance in metres from ``point`` to the segment ``start``–``end``."""
    px, py = point[0] * cos_lat, point[1]
    ax, ay = start[0] * cos_lat, start[1]
    bx, by = end[0] * cos_lat, end[1]
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - ax, py - ay) * _METRES_PER_DEGREE
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy)) * _METRES_PER_DEGREE


def simplify_lonlat(
    coords: list[list[float]],
    tolerance_m: float = DEFAULT_TOLERANCE_M,
    *,
    precision: int = 5,
) -> list[list[float]]:
    """Drop points closer than ``tolerance_m`` to the simplified line.

    Keeps the first and last point, and rounds to ``precision`` decimals
    (1e-5 degrees is about a metre).
    """
    if len(coords) <= 2:
        return [[round(c[0], precision), round(c[1], precision)] for c in coords]
    mean_lat = sum(c[1] for c in coords) / len(coords)
    cos_lat = math.cos(math.radians(mean_lat))
    keep = [False] * len(coords)
    keep[0] = keep[-1] = True
    stack = [(0, len(coords) - 1)]
    while stack:
        first, last = stack.pop()
        worst, worst_index = 0.0, -1
        for index in range(first + 1, last):
            offset = _offset_m(coords[index], coords[first], coords[last], cos_lat)
            if offset > worst:
                worst, worst_index = offset, index
        if worst_index >= 0 and worst > tolerance_m:
            keep[worst_index] = True
            stack.append((first, worst_index))
            stack.append((worst_index, last))
    return [
        [round(c[0], precision), round(c[1], precision)]
        for c, kept in zip(coords, keep, strict=True)
        if kept
    ]
