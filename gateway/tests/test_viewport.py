import json

import pytest

from app.broadcaster import Generation
from app.viewport import BBox, ViewportFilter

from .conftest import make_trajectory


def test_parse_normalises_corner_order() -> None:
    assert BBox.parse("101,14,100,13") == BBox(100, 13, 101, 14)


def test_parse_clamps_wrapped_world_coordinates() -> None:
    assert BBox.parse("-200,-95,200,95") == BBox(-180, -90, 180, 90)


@pytest.mark.parametrize("raw", ["", "1,2,3", "a,b,c,d", "nan,1,2,3", "1,2,3,4,5"])
def test_parse_rejects_malformed_input(raw: str) -> None:
    assert BBox.parse(raw) is None


def test_filter_selects_heads_inside_the_padded_viewport() -> None:
    heads = Generation.from_payload(
        1,
        [
            make_trajectory(1, 100.50, 13.50),
            make_trajectory(2, 100.99, 13.50),  # inside the 10 % padding
            make_trajectory(3, 105.00, 18.00),
        ],
    ).heads
    viewport = ViewportFilter(buffer_ratio=0.1, min_buffer_degrees=0.0)

    assert viewport.select(heads, BBox(100, 13, 100.9, 14)) == {1, 2}
    assert viewport.select(heads, None) == {1, 2, 3}


def test_generation_serialises_each_trajectory_once_in_id_order() -> None:
    generation = Generation.from_payload(
        1, [make_trajectory(2, 100.6, 13.6), make_trajectory(1, 100.5, 13.5)]
    )

    assert json.loads(generation.all_json) == [
        make_trajectory(1, 100.5, 13.5),
        make_trajectory(2, 100.6, 13.6),
    ]
    assert generation.array({1, 2}) is generation.all_json
    assert json.loads(generation.array({2})) == [make_trajectory(2, 100.6, 13.6)]
    assert generation.array(set()) == "[]"
    assert Generation(number=0).array(set()) == "[]"
