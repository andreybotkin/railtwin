"""Planned movement API: every timetabled train, whether or not it runs now."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from app.domain.timetable.clock import BANGKOK
from app.repositories.reference_snapshot import ReferenceDataKeys
from app.services import timetable as timetable_service

NAMESPACE = "test:ref"
KEYS = ReferenceDataKeys(NAMESPACE)
# Thursday 2026-12-17, 15:00 Bangkok: train 7 (08:30–11:00) has arrived.
NOW = datetime(2026, 12, 17, 15, 0, tzinfo=BANGKOK)


def _station(sid: int, name: str, lon: float, lat: float) -> dict[str, Any]:
    return {
        "id": sid,
        "name": name,
        "name_th": f"{name}-th",
        "code": name[:3].upper(),
        "location": json.dumps({"type": "Point", "coordinates": [lon, lat]}),
    }


def _stop(
    seq: int, station: dict[str, Any], arr: str | None, dep: str | None, **extra: Any
) -> dict[str, Any]:
    return {
        "id": 100 + seq,
        "train_id": 7,
        "station_id": station["id"],
        "station_name": station["name"],
        "arrival_time": arr,
        "departure_time": dep,
        "arrival_day_offset": 0,
        "departure_day_offset": 0,
        "day_of_week": None,
        "platform": None,
        "sequence": seq,
        "station": station,
        **extra,
    }


BANGKOK_ST = _station(1, "Bangkok", 100.5, 13.7)
AYUTTHAYA = _station(2, "Ayutthaya", 100.6, 14.4)
LOPBURI = _station(3, "Lopburi", 100.6, 14.8)
TRAIN_7 = {"id": 7, "train_number": "7", "train_type": "rapid", "name": "Rapid 7"}
TRAIN_201 = {"id": 201, "train_number": "201", "train_type": "ordinary"}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    server = fakeredis.FakeServer()
    monkeypatch.setattr(
        main.Redis,
        "from_url",
        lambda *_, **__: fakeredis.FakeAsyncRedis(server=server, decode_responses=True),
    )
    monkeypatch.setattr(timetable_service, "bangkok_now", lambda: NOW)
    seed = fakeredis.FakeRedis(server=server, decode_responses=True)
    seed.set(KEYS.meta, json.dumps({"load_status": "ready"}))
    seed.set(KEYS.train_ids, json.dumps([201, 7]))
    seed.hset(KEYS.trains_by_id, "7", json.dumps(TRAIN_7))
    seed.hset(KEYS.trains_by_id, "201", json.dumps(TRAIN_201))
    seed.set(
        KEYS.schedules_by_train(7),
        json.dumps(
            [
                _stop(3, LOPBURI, "11:00:00", None),
                _stop(1, BANGKOK_ST, None, "08:30:00", day_of_week=[0, 3, 4]),
                _stop(2, AYUTTHAYA, "09:40:00", "09:45:00"),
            ]
        ),
    )
    seed.set(
        KEYS.train_geometry(7),
        json.dumps(
            {
                "valid": True,
                "distance_km": 133.04,
                "coords": [
                    [100.5, 13.7],
                    [100.55, 14.05],
                    [100.6, 14.4],
                    [100.6, 14.8],
                ],
                "stop_positions": [
                    {"sequence": 1, "station_id": 1, "distance_m": 0},
                    {"sequence": 2, "station_id": 2, "distance_m": 71_500},
                    {"sequence": 3, "station_id": 3, "distance_m": 133_040},
                ],
            }
        ),
    )
    app = main.create_app(
        Settings(reference_data_namespace=NAMESPACE, log_format="console")
    )
    with TestClient(app) as test_client:
        yield test_client


def test_catalogue_lists_trains_that_are_not_running(client: TestClient) -> None:
    response = client.get("/api/v1/timetables")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "public, max-age=60"
    items = response.json()["items"]
    assert [item["train_number"] for item in items] == ["7", "201"]
    rapid = items[0]
    assert rapid["origin"]["name"] == "Bangkok"
    assert rapid["destination"]["name_th"] == "Lopburi-th"
    assert (rapid["departure_time"], rapid["arrival_time"]) == ("08:30", "11:00")
    assert rapid["duration_minutes"] == 150
    assert rapid["days_of_week"] == [0, 3, 4]
    assert rapid["stop_count"] == 3
    assert rapid["distance_km"] == 133.0
    assert rapid["running_now"] is False
    # Thursday's run has arrived; Friday (4) is the next service day.
    assert rapid["next_departure"] == "2026-12-18T08:30:00+07:00"


def test_a_train_without_a_timetable_is_still_listed(client: TestClient) -> None:
    items = client.get("/api/v1/timetables").json()["items"]

    empty = items[1]
    assert empty["train_number"] == "201"
    assert empty["stop_count"] == 0
    assert empty["next_departure"] is None


def test_detail_gives_stops_track_and_coming_runs(client: TestClient) -> None:
    detail = client.get("/api/v1/timetables/7").json()

    assert [s["station"]["name"] for s in detail["stops"]] == [
        "Bangkok",
        "Ayutthaya",
        "Lopburi",
    ]
    ayutthaya = detail["stops"][1]
    assert (ayutthaya["arrival_time"], ayutthaya["departure_time"]) == (
        "09:40",
        "09:45",
    )
    assert (ayutthaya["lon"], ayutthaya["lat"]) == (100.6, 14.4)
    assert ayutthaya["distance_km"] == 71.5
    assert detail["route_valid"] is True
    assert detail["route_coords"][0] == [100.5, 13.7]
    assert detail["route_coords"][-1] == [100.6, 14.8]
    assert detail["next_departures"] == [
        "2026-12-18T08:30:00+07:00",
        "2026-12-21T08:30:00+07:00",
        "2026-12-24T08:30:00+07:00",
        "2026-12-25T08:30:00+07:00",
        "2026-12-28T08:30:00+07:00",
    ]


def test_unknown_train_is_404(client: TestClient) -> None:
    assert client.get("/api/v1/timetables/999").status_code == 404
