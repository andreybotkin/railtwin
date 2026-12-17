"""Tests for curated SRT train formations and consist resolution."""

from __future__ import annotations

from app.domain.consist import resolve_consist
from railtwin_core.contracts import LiveTrainState


def test_catalogue_fallback_without_metadata_omits_formation() -> None:
    rapid = resolve_consist("rapid")
    assert rapid.formation is None
    assert rapid.car_count == 10
    assert resolve_consist("unknown_type") == resolve_consist("ordinary")


def test_cnr_sleeper_formation_from_album_and_live_subtype() -> None:
    spec = resolve_consist(
        "special_express",
        train_number="9",
        service_notes={
            "rolling_stock_type": "Locomotive",
            "photoalbum": "https://www.thaitrainguide.com/trains/cnr-sleeper",
        },
        live_state=LiveTrainState(
            train_number="9",
            runhash="lyMHo7e9OZlgDc7G",
            subtype_en="Uttrawithi",
            train_sub_type_id=10,
        ),
    )
    assert spec.formation is not None
    assert spec.formation.source == "curated"
    assert spec.formation.runhash == "lyMHo7e9OZlgDc7G"
    kinds = [v.kind for v in spec.formation.vehicles]
    assert kinds[0] == "locomotive"
    assert "power" in kinds
    assert "dining" in kinds
    assert spec.car_count == 13


def test_daewoo_dmu_has_no_locomotive() -> None:
    spec = resolve_consist(
        "special_express",
        train_number="39",
        service_notes={"rolling_stock_type": "Daewoo DMU"},
    )
    assert spec.formation is not None
    assert all(v.kind == "seat" for v in spec.formation.vehicles)
    assert spec.car_count == 4
    assert spec.total_length_m == 4 * 24.0


def test_mixed_daytime_dmu_71_has_two_fan_3rd_and_one_ac_2nd() -> None:
    spec = resolve_consist(
        "express",
        train_number="71",
        service_notes={"rolling_stock_type": "DMU Railcar"},
    )
    assert spec.formation is not None
    vehicles = spec.formation.vehicles
    assert len(vehicles) == 3
    assert [(v.travel_class, v.aircon) for v in vehicles] == [
        ("3", False),
        ("3", False),
        ("2", True),
    ]
    assert spec.car_count == 3


def test_facilities_driven_and_border_shuttle_consists() -> None:
    shuttle = resolve_consist(
        "ordinary", train_number="947", service_notes={"route_type": "southern"}
    )
    assert shuttle.formation is not None
    assert [v.kind for v in shuttle.formation.vehicles] == ["locomotive"] + ["seat"] * 4

    custom = resolve_consist(
        "express",
        train_number="999",
        service_notes={
            "facilities": {
                "classes": ["1st", "2nd", "3rd"],
                "climate": "mixed",
                "seating": ["seats", "sleeper-beds"],
                "dining": True,
            }
        },
    )
    assert custom.formation is not None
    kinds = [v.kind for v in custom.formation.vehicles]
    assert "baggage" in kinds
    assert "sleeper" in kinds
    assert "dining" in kinds
    assert "seat" in kinds
