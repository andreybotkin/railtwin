"""Cut a trajectory's route down to the stretch around its train.

A trajectory used to carry its whole route polyline: thousands of points per
train, sent to every browser on every publish, of which the client only ever
uses the few kilometres around the train. :func:`window_trajectory` keeps the
stretch the frames cover, padded by the train's length and a margin, records
where that stretch sits on the full route (``route_window``) and pins every
timetable anchor to a coordinate, so nothing on the client needs the rest of
the line. The whole route is published once per train under its own key.
"""

from __future__ import annotations

from app.domain.geometry.geodesy import Polyline
from railtwin_core.contracts import TrainRoute, Trajectory

#: Extra track kept beyond the frames and the consist, either way: room for
#: the client to keep drawing a train whose next update is late.
ROUTE_MARGIN_M = 1_000.0


def window_trajectory(
    trajectory: Trajectory,
    line: Polyline | None,
    *,
    margin_m: float = ROUTE_MARGIN_M,
) -> Trajectory:
    """Return ``trajectory`` with only the route around its train.

    ``line`` is its route already measured; it is measured here when missing
    or when the trajectory was built on other geometry (stations only).
    """
    if line is None or len(line.coords) != len(trajectory.route_coords):
        line = Polyline(trajectory.route_coords)
    length_m = line.length_km * 1000.0
    anchors = []
    for anchor in trajectory.anchors:
        lon, lat = _rounded(line.point_at(anchor.geom_fraction))
        anchors.append(anchor.model_copy(update={"lon": lon, "lat": lat}))
    if length_m <= 0:
        return trajectory.model_copy(update={"anchors": anchors})

    fractions = [frame.geom_fraction for frame in trajectory.frames]
    # The train's tail trails its head by the consist length, on either side
    # depending on the direction of travel.
    pad = (trajectory.consist.total_length_m + margin_m) / length_m
    start = max(0.0, min(fractions) - pad)
    end = min(1.0, max(fractions) + pad)
    if end <= start:
        return trajectory.model_copy(update={"anchors": anchors})

    return trajectory.model_copy(
        update={
            "route_coords": [_rounded(point) for point in line.slice(start, end)],
            "route_window": (round(start, 9), round(end, 9)),
            "anchors": anchors,
        }
    )


def full_route(trajectory: Trajectory) -> TrainRoute:
    """The whole route of a trajectory that has not been windowed yet."""
    return TrainRoute(
        train_id=trajectory.train_id,
        route_coords=trajectory.route_coords,
        route_length_m=trajectory.route_length_m,
    )


def _rounded(point: tuple[float, float]) -> tuple[float, float]:
    return (round(point[0], 6), round(point[1], 6))
