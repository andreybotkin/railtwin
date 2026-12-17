"""Tests for the curated station alias file parser."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from app.infrastructure.parsers.json_station_parser import parse_stations_json

if TYPE_CHECKING:
    from pathlib import Path


def test_aliases_to_stations_missing_from_the_file_are_kept(tmp_path: Path) -> None:
    # The station KML is the source of truth; the caller filters targets
    # against it. "Khok Kathiam" was added to the KML, not to this file.
    path = tmp_path / "stations.json"
    path.write_text(
        json.dumps(
            {
                "stations": [
                    {
                        "name_en": "Lopburi",
                        "schedule_name": "Lop Buri",
                        "lat": 14.79,
                        "lon": 100.61,
                    }
                ],
                "schedule_aliases": {
                    "Khok Kathiam Junction": "Khok Kathiam",
                    "": "Nowhere",
                    "Blank": "",
                },
            }
        ),
        encoding="utf-8",
    )

    parsed = parse_stations_json(path)

    assert parsed.aliases["Khok Kathiam Junction"] == "Khok Kathiam"
    assert parsed.aliases["Lop Buri"] == "Lopburi"
    assert "" not in parsed.aliases
    assert "Blank" not in parsed.aliases
