import pytest

from app.config import Settings
from app.tts import parse_delays


def test_parse_keeps_early_trains_and_prefers_departure_lateness() -> None:
    payload = [
        {"train_code": "135", "act_dep_late": -3},
        {"train_code": "136", "act_arr_late": 7},
        {"train_code": "137", "act_dep_late": 0},
        {"train_code": "138", "act_dep_late": 4, "act_arr_late": 9},
    ]
    assert parse_delays(payload) == {"135": -3, "136": 7, "138": 4}


def test_parse_accepts_wrapped_payload_and_skips_garbage() -> None:
    payload = {
        "data": [
            "not-a-dict",
            {"train_code": "  ", "act_dep_late": 5},
            {"train_code": "9", "act_dep_late": "n/a"},
            {"train_code": "10", "act_dep_late": "12"},
        ]
    }
    assert parse_delays(payload) == {"10": 12}


@pytest.mark.parametrize("payload", [None, 42, {"unexpected": []}])
def test_parse_rejects_unknown_shapes(payload: object) -> None:
    assert parse_delays(payload) == {}


def test_tls_is_verified_by_default() -> None:
    assert Settings().tts_verify_tls is True
