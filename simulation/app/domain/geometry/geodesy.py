"""Pure geometry utilities for train position simulation.

No database or domain-model dependencies: everything here depends only on
the standard library. Callers that sample one polyline many times should wrap
it in :class:`Polyline` once and pass that instead of the raw coordinates.

All polyline arithmetic uses :func:`haversine_km` for segment lengths so that
"fraction along the route" consistently means "fraction of the geodesic
distance from start to end" — this is the contract the trajectory builder
relies on when it converts ``geom_fraction`` into ``head_distance_m``.
"""

import math
from bisect import bisect_left, bisect_right
from collections.abc import Sequence

EARTH_RADIUS_KM = 6371.0

Coordinates = Sequence[Sequence[float]]

__all__ = [
    "Polyline",
    "cumulative_haversine_km",
    "great_circle_bearing",
    "haversine_km",
    "interpolate_position",
    "normalize_bearing",
    "project_onto_polyline",
    "segment_distance_km",
]


def normalize_bearing(bearing: float, precision: int = 2) -> float:
    """Round a compass bearing while preserving the half-open ``[0, 360)`` range.

    Applying modulo before rounding is insufficient: values such as
    ``359.999`` round to ``360.0`` and violate the trajectory schema.
    """
    normalized = round(bearing % 360.0, precision) % 360.0
    return 0.0 if normalized == 0.0 else normalized


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Distance between two WGS84 points using the Haversine formula.

    Args:
        lon1, lat1: First point coordinates (degrees).
        lon2, lat2: Second point coordinates (degrees).

    Returns:
        Distance in kilometres.
    """
    lat1_r = math.radians(lat1)
    lat2_r = math.radians(lat2)
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2) ** 2
    )
    return EARTH_RADIUS_KM * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def cumulative_haversine_km(coords: Coordinates) -> list[float]:
    """Return running Haversine distance along a polyline in km.

    The output has the same length as ``coords``; ``[0]`` is always ``0.0``
    and ``[-1]`` is the total route length.
    """
    if not coords:
        return []
    running = 0.0
    cum = [0.0]
    for i in range(len(coords) - 1):
        running += haversine_km(
            coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1]
        )
        cum.append(running)
    return cum


class Polyline:
    """A polyline with its cumulative geodesic lengths computed once.

    Trajectory building samples the same route dozens of times per train;
    precomputing the running distance turns every lookup from O(n) haversine
    evaluations into an O(log n) bisection.
    """

    __slots__ = ("coords", "cumulative_km", "lon_scale")

    def __init__(self, coords: Coordinates) -> None:
        self.coords = coords
        self.cumulative_km = cumulative_haversine_km(coords)
        # Longitude scale of a local equirectangular plane at the mean
        # latitude; used by :func:`project_onto_polyline`.
        mean_lat = sum(c[1] for c in coords) / len(coords) if coords else 0.0
        self.lon_scale = math.cos(math.radians(mean_lat))

    @property
    def length_km(self) -> float:
        return self.cumulative_km[-1] if self.cumulative_km else 0.0

    def point_at(self, fraction: float) -> tuple[float, float]:
        """Point at ``fraction`` (0..1) of the geodesic length from the start."""
        coords = self.coords
        if not coords:
            return (0.0, 0.0)
        if len(coords) == 1 or fraction <= 0 or self.length_km <= 0:
            return (coords[0][0], coords[0][1])
        if fraction >= 1:
            return (coords[-1][0], coords[-1][1])
        target = fraction * self.length_km
        index = max(1, bisect_left(self.cumulative_km, target))
        start_km = self.cumulative_km[index - 1]
        segment_km = self.cumulative_km[index] - start_km
        t = (target - start_km) / segment_km if segment_km > 0 else 0.0
        (lon_a, lat_a), (lon_b, lat_b) = coords[index - 1][:2], coords[index][:2]
        return (lon_a + t * (lon_b - lon_a), lat_a + t * (lat_b - lat_a))

    def slice(self, start: float, end: float) -> list[tuple[float, float]]:
        """The line between two fractions of its length, ``start < end``.

        Cut points are interpolated exactly as :meth:`point_at` places them,
        so a fraction measured on the slice maps linearly back to the line.
        """
        first = self.point_at(start)
        last = self.point_at(end)
        if self.length_km <= 0:
            return [first, last]
        lo = bisect_right(self.cumulative_km, start * self.length_km)
        hi = bisect_left(self.cumulative_km, end * self.length_km)
        inner = [(c[0], c[1]) for c in self.coords[lo:hi]]
        return [first, *inner, last]


def _as_polyline(coords: Coordinates | Polyline) -> Polyline:
    return coords if isinstance(coords, Polyline) else Polyline(coords)


def interpolate_position(
    coords: Coordinates | Polyline,
    progress: float,
) -> tuple[float, float]:
    """Interpolate position along a polyline at a given progress fraction.

    Segment lengths are measured with Haversine so that a given ``progress``
    lines up with :func:`segment_distance_km` / :func:`cumulative_haversine_km`
    — i.e. if ``progress = d / total_km``, the result is the point that sits
    exactly ``d`` kilometres from the polyline start along the geodesic.

    Args:
        coords: ``[lon, lat]`` pairs or a precomputed :class:`Polyline`.
        progress: Progress fraction along the line (0.0 = start, 1.0 = end).

    Returns:
        ``(longitude, latitude)`` tuple.
    """
    return _as_polyline(coords).point_at(progress)


def great_circle_bearing(
    from_coord: tuple[float, float],
    to_coord: tuple[float, float],
) -> float:
    """Calculate Great Circle bearing between two WGS84 points.

    Returns degrees 0–360 (0 = North, clockwise).

    Args:
        from_coord: Starting coordinate ``(lon, lat)``.
        to_coord: Ending coordinate ``(lon, lat)``.

    Returns:
        Bearing in degrees (0–360).
    """
    lon1, lat1 = from_coord
    lon2, lat2 = to_coord
    if lon1 == lon2 and lat1 == lat2:
        return 0.0
    lat1_r = math.radians(lat1)
    lat2_r = math.radians(lat2)
    dlon_r = math.radians(lon2 - lon1)
    y = math.sin(dlon_r) * math.cos(lat2_r)
    x = math.cos(lat1_r) * math.sin(lat2_r) - math.sin(lat1_r) * math.cos(
        lat2_r
    ) * math.cos(dlon_r)
    bearing = math.degrees(math.atan2(y, x))
    return (bearing + 360) % 360


def segment_distance_km(
    coords: Coordinates | Polyline,
    start_progress: float,
    end_progress: float,
) -> float:
    """Distance along a route between two progress fractions.

    Uses :func:`haversine_km` for accuracy.

    Args:
        coords: ``[lon, lat]`` pairs or a precomputed :class:`Polyline`.
        start_progress: Starting progress fraction (0.0–1.0).
        end_progress: Ending progress fraction (0.0–1.0).

    Returns:
        Distance in kilometres.
    """
    return abs(end_progress - start_progress) * _as_polyline(coords).length_km


def project_onto_polyline(
    polyline: Coordinates | Polyline,
    point_lon: float,
    point_lat: float,
) -> tuple[float, float]:
    """Project a lon/lat point onto the closest position on a polyline.

    The projection is done per-segment in local tangent-plane coordinates
    (scaled equirectangular), which is accurate over the scales of a single
    polyline segment (sub-kilometre to tens of km) and far cheaper than a full
    spherical projection. Cumulative **distance from start** is then measured
    with Haversine so it matches :func:`cumulative_haversine_km` exactly.

    Args:
        polyline: ``[lon, lat]`` pairs or a precomputed :class:`Polyline`.
        point_lon: Longitude of the point to project.
        point_lat: Latitude of the point to project.

    Returns:
        ``(distance_from_start_km, fraction_along_polyline)``. ``fraction`` is
        clamped to ``[0, 1]``. When the polyline is degenerate, ``(0.0, 0.0)``
        is returned.
    """
    line = _as_polyline(polyline)
    coords = line.coords
    if len(coords) < 2:
        return (0.0, 0.0)

    # Scale longitude by cos(latitude) so lon/lat deltas become comparable in a
    # flat tangent plane. Using the polyline's mean latitude keeps the
    # scaling stable for segments that all sit in the same region.
    lon_scale = line.lon_scale

    best_dist_sq = math.inf
    best_segment_idx = 0
    best_t = 0.0
    px = point_lon * lon_scale
    py = point_lat

    for i in range(len(coords) - 1):
        ax = coords[i][0] * lon_scale
        ay = coords[i][1]
        bx = coords[i + 1][0] * lon_scale
        by = coords[i + 1][1]
        dx = bx - ax
        dy = by - ay
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq <= 0:
            t = 0.0
        else:
            t = ((px - ax) * dx + (py - ay) * dy) / seg_len_sq
            t = max(0.0, min(1.0, t))
        proj_x = ax + t * dx
        proj_y = ay + t * dy
        dist_sq = (proj_x - px) ** 2 + (proj_y - py) ** 2
        if dist_sq < best_dist_sq:
            best_dist_sq = dist_sq
            best_segment_idx = i
            best_t = t

    cum = line.cumulative_km
    total_km = line.length_km
    if total_km <= 0:
        return (0.0, 0.0)

    # Haversine distance for the partial segment we projected onto.
    a_lon, a_lat = coords[best_segment_idx]
    b_lon, b_lat = coords[best_segment_idx + 1]
    partial_lon = a_lon + best_t * (b_lon - a_lon)
    partial_lat = a_lat + best_t * (b_lat - a_lat)
    partial_km = haversine_km(a_lon, a_lat, partial_lon, partial_lat)

    dist_from_start = cum[best_segment_idx] + partial_km
    fraction = max(0.0, min(1.0, dist_from_start / total_km))
    return (dist_from_start, fraction)
