"""Display simplification of route polylines."""

from app.domain.geometry.simplify import simplify_lonlat


def test_collinear_points_collapse_to_the_endpoints() -> None:
    line = [[100.0 + i * 0.001, 14.0] for i in range(100)]

    assert simplify_lonlat(line) == [[100.0, 14.0], [100.099, 14.0]]


def test_a_real_bend_is_kept() -> None:
    bend = [[100.0, 14.0], [100.01, 14.0], [100.01, 14.01]]

    assert simplify_lonlat(bend) == bend


def test_short_lines_are_only_rounded() -> None:
    assert simplify_lonlat([[100.1234567, 14.7654321]]) == [[100.12346, 14.76543]]
