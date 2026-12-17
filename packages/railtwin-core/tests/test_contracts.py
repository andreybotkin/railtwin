import pytest
from pydantic import TypeAdapter, ValidationError

from railtwin_core.contracts import (
    ConsistSpec,
    Formation,
    MapSnapshot,
    Trajectory,
    TrajectoryStreamMessage,
    Vehicle,
)


def _trajectory(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "train_id": 7,
        "generated_at_ms": 1_000,
        "valid_until_ms": 2_000,
        "route_coords": [(100.0, 13.0), (100.1, 13.1)],
        "route_length_m": 15_000.0,
        "frames": [
            {
                "t_ms": 1_000,
                "lon": 100.0,
                "lat": 13.0,
                "geom_fraction": 0.0,
                "head_distance_m": 0.0,
                "rotation_deg": 45.0,
                "speed_kmh": 60.0,
            }
        ],
        "consist": ConsistSpec.build(
            locomotive_length_m=20, car_count=2, car_length_m=24
        ).model_dump(),
        "meta": {
            "train_id": 7,
            "train_number": "7",
            "train_type": "express",
            "color": "#ff0000",
            "route_progress_pct": 0,
            "segment_progress_pct": 0,
        },
        "bounds": (100.0, 13.0, 100.1, 13.1),
    }
    payload.update(overrides)
    return payload


def test_consist_total_length_is_derived() -> None:
    consist = ConsistSpec.build(locomotive_length_m=20, car_count=3, car_length_m=24)
    assert consist.total_length_m == 92


def test_curated_formation_keeps_vehicles_when_attaching_estimate_runhash() -> None:
    curated = Formation(
        source="curated",
        vehicles=[
            Vehicle(kind="locomotive"),
            Vehicle(kind="sleeper", travel_class="1"),
        ],
    )
    spec = ConsistSpec.build(
        locomotive_length_m=20, car_count=1, car_length_m=24
    ).with_formation(curated)

    with_runhash = spec.with_formation(Formation(runhash="Fp4gDCAShx9W9D0S"))
    assert with_runhash.formation is not None
    assert with_runhash.formation.source == "curated"
    assert with_runhash.formation.runhash == "Fp4gDCAShx9W9D0S"
    assert len(with_runhash.formation.vehicles) == 2

    live = Formation(
        runhash="Fp4gDCAShx9W9D0S",
        source="tts",
        vehicles=[Vehicle(kind="seat", number="1", travel_class="3", aircon=False)],
    )
    overridden = with_runhash.with_formation(live)
    assert overridden.formation == live
    assert overridden.car_count == 1
    assert overridden.total_length_m == 24


def test_trajectory_round_trips_through_json() -> None:
    trajectory = Trajectory.model_validate(_trajectory())
    assert Trajectory.model_validate_json(trajectory.model_dump_json()) == trajectory


def test_trajectory_rejects_inverted_validity_window() -> None:
    with pytest.raises(ValidationError, match="valid_until_ms"):
        Trajectory.model_validate(_trajectory(valid_until_ms=10))


def test_route_defaults_to_the_whole_route_and_rejects_bad_windows() -> None:
    assert Trajectory.model_validate(_trajectory()).route_window == (0.0, 1.0)
    window = Trajectory.model_validate(_trajectory(route_window=(0.2, 0.3)))
    assert window.route_window == (0.2, 0.3)
    for bad in [(0.3, 0.2), (-0.1, 0.5), (0.5, 1.5), (0.4, 0.4)]:
        with pytest.raises(ValidationError, match="route_window"):
            Trajectory.model_validate(_trajectory(route_window=bad))


def test_stream_messages_are_discriminated_by_source() -> None:
    adapter: TypeAdapter[object] = TypeAdapter(TrajectoryStreamMessage)
    delta = adapter.validate_python(
        {"source": "delta", "updated": [], "deleted": [3], "timestamp": 1}
    )
    assert type(delta).__name__ == "TrajectoryDeltaMessage"
    with pytest.raises(ValidationError):
        adapter.validate_python({"source": "unknown", "timestamp": 1})


def test_empty_map_snapshot_is_a_valid_feature_collection() -> None:
    snapshot = MapSnapshot()
    assert snapshot.model_dump()["network_edges"] == {
        "type": "FeatureCollection",
        "features": [],
    }
