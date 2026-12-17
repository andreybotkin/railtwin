import json
from pathlib import Path

from app.domain.schedule.entities import ScheduleStopData, TrainData
from app.infrastructure.parsers.raw_schedule_reader import (
    _infer_day_offsets,
    _parse_raw_file,
)


def test_halts_keep_published_point_times(tmp_path: Path) -> None:
    # A halt published with arrival == departure must not be widened into a dwell.
    source = tmp_path / "northeastern_train430.json"
    source.write_text(
        json.dumps(
            {
                "name": "Local No. 430",
                "timetable": [
                    {"station": station, "arrival": arr, "departure": dep}
                    for station, arr, dep in [
                        ("Ban Kradon", "-", "07:00"),
                        ("Nong Khai Nam", "07:05", "07:05"),
                        ("Ban Ko", "07:09", "07:09"),
                        ("Nakhon Ratchasima", "07:20", "-"),
                    ]
                ],
            }
        ),
        encoding="utf-8",
    )

    parsed = _parse_raw_file(source)
    assert parsed is not None
    by_station = {stop.station_name: stop for stop in parsed.stops}

    assert by_station["Nong Khai Nam"].arrival_time == "07:05"
    assert by_station["Nong Khai Nam"].departure_time == "07:05"
    assert by_station["Ban Ko"].arrival_time == "07:09"
    assert by_station["Ban Ko"].departure_time == "07:09"


def test_infer_day_offsets_for_overnight_service() -> None:
    timetable = [
        {"station": "Origin", "arrival": "-", "departure": "23:40"},
        {"station": "Middle", "arrival": "00:20", "departure": "00:25"},
        {"station": "Terminal", "arrival": "02:15", "departure": "-"},
    ]

    assert _infer_day_offsets(timetable) == [
        (0, 0),
        (1, 1),
        (1, 1),
    ]


def test_infer_day_offsets_prefers_explicit_date_offsets() -> None:
    timetable = [
        {"station": "Origin", "arrival": "-", "departure": "19:35"},
        {"station": "Den Chai", "arrival": "23:55", "departure": "23:56"},
        {
            "station": "Sila At",
            "arrival": "00:48",
            "departure": "00:49",
            "arrival_date_offset": 1,
        },
        {"station": "Terminal", "arrival": "02:21", "departure": "-"},
    ]

    assert _infer_day_offsets(timetable) == [
        (0, 0),
        (0, 0),
        (1, 1),
        (1, 1),
    ]


def test_train_validation_rejects_backwards_interstation_time() -> None:
    train = TrainData(
        train_number="416",
        train_type="local",
        route_type="northeastern",
        stops=[
            ScheduleStopData("Sala Din", 1, departure_time="09:17"),
            ScheduleStopData("Nong Bua Lai", 2, arrival_time="09:11"),
        ],
    )
    assert any("non-positive travel time" in issue for issue in train.validate())


def test_train_validation_accepts_explicit_overnight_offset() -> None:
    train = TrainData(
        train_number="1",
        train_type="express",
        route_type="northern",
        stops=[
            ScheduleStopData("Origin", 1, departure_time="23:50"),
            ScheduleStopData("Terminal", 2, arrival_time="00:20", arrival_day_offset=1),
        ],
    )
    assert train.validate() == []


def test_parse_raw_file_preserves_rolling_stock_metadata(tmp_path: Path) -> None:
    source = tmp_path / "northern_train9.json"
    source.write_text(
        json.dumps(
            {
                "name": "Special Express No. 9",
                "type": "Locomotive",
                "badge": "sleeper",
                "photoalbum": "https://www.thaitrainguide.com/trains/cnr-sleeper",
                "facilities": {
                    "classes": ["1st", "2nd"],
                    "climate": "ac",
                    "seating": ["sleeper-beds"],
                    "dining": True,
                },
                "notes": ["Overnight CNR sleeper."],
                "timetable": [
                    {"station": "Bangkok", "arrival": "-", "departure": "18:40"},
                    {"station": "Chiang Mai", "arrival": "07:15", "departure": "-"},
                ],
            }
        ),
        encoding="utf-8",
    )

    parsed = _parse_raw_file(source)
    assert parsed is not None
    assert parsed.service_notes is not None
    assert parsed.service_notes["route_type"] == "northern"
    assert parsed.service_notes["rolling_stock_type"] == "Locomotive"
    assert parsed.service_notes["badge"] == "sleeper"
    assert parsed.service_notes["photoalbum"].endswith("/cnr-sleeper")
    assert parsed.service_notes["facilities"]["dining"] is True
