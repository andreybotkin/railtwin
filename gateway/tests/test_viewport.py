import pytest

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
    trajectories = {
        1: make_trajectory(1, 100.50, 13.50),
        2: make_trajectory(2, 100.99, 13.50),  # inside the 10 % padding
        3: make_trajectory(3, 105.00, 18.00),
    }
    viewport = ViewportFilter(buffer_ratio=0.1, min_buffer_degrees=0.0)

    assert viewport.select(trajectories, BBox(100, 13, 100.9, 14)) == {1, 2}
    assert viewport.select(trajectories, None) == {1, 2, 3}
