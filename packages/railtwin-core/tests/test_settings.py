import pytest

from railtwin_core.settings import CorsSettingsMixin, parse_list


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", []),
        (
            "https://a.example, https://b.example",
            ["https://a.example", "https://b.example"],
        ),
        ('["https://a.example", " "]', ["https://a.example"]),
        (["x"], ["x"]),
    ],
)
def test_parse_list_accepts_csv_and_json(raw: object, expected: list[str]) -> None:
    assert parse_list(raw) == expected


def test_cors_origins_are_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "https://rthfi.com,https://www.rthfi.com")
    assert CorsSettingsMixin().cors_origins == [
        "https://rthfi.com",
        "https://www.rthfi.com",
    ]
