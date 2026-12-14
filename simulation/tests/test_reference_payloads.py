"""Redis payload <-> domain conversions of the reference read model."""

from __future__ import annotations

from app.repositories.reference_snapshot import (
    schedule_payloads_to_domain,
    train_payload_to_domain,
)
from app.repositories.reference_snapshot.payloads import movement_plan_to_domain


def test_movement_plan_payload_round_trips_with_a_timestamp_version() -> None:
    # Regression: plan_version is a build timestamp; parsing it as an int made
    # every plan unreadable and silently disabled the movement-plan fast path.
    payload = {
        "id": 5,
        "train_id": 2,
        "route_id": 3,
        "plan_version": "20261206T073627",
        "topology_version": "topo-1",
        "quality_score": 0.9,
        "status": "ready",
        "segments": [
            {
                "id": 1,
                "sequence": 1,
                "segment_type": "move",
                "start_time_minutes": 600,
                "end_time_minutes": 660,
                "start_day_offset": 0,
                "end_day_offset": 0,
                "start_geom_fraction": 0.0,
                "end_geom_fraction": 0.5,
            }
        ],
    }

    plan = movement_plan_to_domain(payload)

    assert plan.plan_version == "20261206T073627"
    assert plan.is_usable()
    assert plan.segments[0].end_geom_fraction == 0.5


def test_schedule_payloads_are_sorted_and_carry_station_coordinates() -> None:
    payloads = [
        {
            "id": 2,
            "train_id": 1,
            "station_name": "Ayutthaya",
            "arrival_time": "11:00:00",
            "sequence": 2,
            "route_station_distance_from_start": 70.0,
        },
        {
            "id": 1,
            "train_id": 1,
            "station_name": "Bangkok",
            "departure_time": "10:00:00",
            "sequence": 1,
            "station": {
                "id": 9,
                "name": "Bangkok",
                "code": "BKK",
                "location": '{"type":"Point","coordinates":[100.51,13.73]}',
            },
        },
    ]

    stops = schedule_payloads_to_domain(payloads)

    assert [stop.station_name for stop in stops] == ["Bangkok", "Ayutthaya"]
    assert stops[0].station is not None
    assert (stops[0].station.lon, stops[0].station.lat) == (100.51, 13.73)
    assert stops[1].station is None
    assert stops[1].route_distance_from_start_km == 70.0


def test_train_payload_defaults_the_operator() -> None:
    train = train_payload_to_domain(
        {"id": 1, "train_number": "7", "train_type": "rapid", "operator": None}
    )

    assert train.operator == "State Railway of Thailand"
