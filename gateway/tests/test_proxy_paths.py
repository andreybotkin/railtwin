"""The reference-data proxy forwards only allowlisted read-only resources."""

import pytest
from fastapi import HTTPException

from app.proxy import validate_public_path


@pytest.mark.parametrize(
    "path",
    ["timetables", "timetables/42", "schedules/train/7", "stations/nearby"],
)
def test_allowlisted_paths_pass(path: str) -> None:
    validate_public_path(path)


@pytest.mark.parametrize(
    "path",
    ["movement-plans/summary", "timetables/../movement-plans", "admin", "//x"],
)
def test_other_paths_are_not_found(path: str) -> None:
    with pytest.raises(HTTPException) as caught:
        validate_public_path(path)
    assert caught.value.status_code == 404
