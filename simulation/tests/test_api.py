"""HTTP wiring of the query API: health, reference reads, error handling."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import fakeredis
import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from app.repositories.reference_snapshot import ReferenceDataKeys

NAMESPACE = "test:ref"
KEYS = ReferenceDataKeys(NAMESPACE)

BANGKOK = {
    "id": 1,
    "name": "Bangkok",
    "name_th": "กรุงเทพ",
    "code": "BKK",
    "city": "Bangkok",
    "province": "Bangkok",
    "facilities": None,
    "location": {"type": "Point", "coordinates": [100.5172, 13.7395]},
    "created_at": "2026-01-01T00:00:00+00:00",
    "updated_at": "2026-01-01T00:00:00+00:00",
}


@pytest.fixture
def server() -> fakeredis.FakeServer:
    return fakeredis.FakeServer()


@pytest.fixture
def seed(server: fakeredis.FakeServer) -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis(server=server, decode_responses=True)


@pytest.fixture
def client(
    server: fakeredis.FakeServer, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setattr(
        main.Redis,
        "from_url",
        lambda *_, **__: fakeredis.FakeAsyncRedis(server=server, decode_responses=True),
    )
    app = main.create_app(
        Settings(reference_data_namespace=NAMESPACE, log_format="console")
    )
    boom = APIRouter()

    @boom.get("/boom")
    async def explode() -> None:
        raise RuntimeError("secret connection string")

    app.include_router(boom)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _load_reference_data(seed: fakeredis.FakeRedis) -> None:
    seed.set(KEYS.meta, json.dumps({"load_status": "ready"}))
    seed.hset(KEYS.stations_by_id, "1", json.dumps(BANGKOK))
    seed.set(KEYS.station_ids, json.dumps([1]))


def test_not_ready_until_reference_data_is_loaded(
    client: TestClient, seed: fakeredis.FakeRedis
) -> None:
    assert client.get("/health").json()["status"] == "ok"
    not_ready = client.get("/ready")
    assert not_ready.status_code == 503
    assert not_ready.json()["detail"] == "reference_data_loaded"

    _load_reference_data(seed)

    assert client.get("/ready").status_code == 200


def test_stations_are_served_from_the_read_model(
    client: TestClient, seed: fakeredis.FakeRedis
) -> None:
    _load_reference_data(seed)

    page = client.get("/api/v1/stations", params={"size": 10}).json()
    nearby = client.get(
        "/api/v1/stations/nearby", params={"longitude": 100.52, "latitude": 13.74}
    ).json()

    assert page["total"] == 1
    assert page["items"][0]["code"] == "BKK"
    assert nearby[0]["station"]["name"] == "Bangkok"
    assert nearby[0]["distance_m"] < 1_000


def test_unknown_station_is_404(client: TestClient, seed: fakeredis.FakeRedis) -> None:
    _load_reference_data(seed)

    assert client.get("/api/v1/stations/999").status_code == 404


def test_unhandled_errors_do_not_leak_details(client: TestClient) -> None:
    response = client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "secret" not in response.text


def test_requests_get_a_request_id_and_metrics_are_exposed(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Request-ID": "abc-123"})

    assert response.headers["X-Request-ID"] == "abc-123"
    assert "http_requests_total" in client.get("/metrics").text


def _stop(train_id: int, sequence: int, station: dict, time: str) -> dict:
    summary = {key: station[key] for key in ("id", "name", "name_th", "code")}
    return {
        "id": train_id * 100 + sequence,
        "train_id": train_id,
        "station_id": station["id"],
        "station_name": station["name"],
        "arrival_time": time,
        "departure_time": time,
        "arrival_day_offset": 0,
        "departure_day_offset": 0,
        "day_of_week": None,
        "platform": None,
        "sequence": sequence,
        "route_station_id": None,
        "distance_from_origin_km": None,
        "route_progress": None,
        "train": {
            "id": train_id,
            "train_number": str(train_id),
            "train_type": "rapid",
            "name": None,
        },
        "station": summary,
    }


def test_station_schedule_tells_each_trains_direction(
    client: TestClient, seed: fakeredis.FakeRedis
) -> None:
    """Every service at a station carries its run's first and last stop."""
    _load_reference_data(seed)
    ayutthaya = {
        **BANGKOK,
        "id": 2,
        "name": "Ayutthaya",
        "name_th": "อยุธยา",
        "code": "AYA",
    }
    chiang_mai = {
        **BANGKOK,
        "id": 3,
        "name": "Chiang Mai",
        "name_th": "เชียงใหม่",
        "code": "CMI",
    }
    northbound = [
        _stop(7, 1, BANGKOK, "08:00:00"),
        _stop(7, 2, ayutthaya, "09:30:00"),
        _stop(7, 3, chiang_mai, "20:00:00"),
    ]
    southbound = [
        _stop(8, 1, chiang_mai, "06:00:00"),
        _stop(8, 2, ayutthaya, "16:30:00"),
        _stop(8, 3, BANGKOK, "18:00:00"),
    ]
    seed.set(KEYS.schedules_by_train(7), json.dumps(northbound))
    seed.set(KEYS.schedules_by_train(8), json.dumps(southbound))
    seed.set(KEYS.schedules_by_station(2), json.dumps([northbound[1], southbound[1]]))

    response = client.get("/api/v1/schedules/station/2")

    assert response.status_code == 200
    by_train = {s["train_id"]: s for s in response.json()["schedules"]}
    assert by_train[7]["origin"]["code"] == "BKK"
    assert by_train[7]["destination"]["name_th"] == "เชียงใหม่"
    assert by_train[8]["destination"]["code"] == "BKK"
    assert by_train[7]["previous_station"]["code"] == "BKK"
    assert by_train[7]["next_station"]["code"] == "CMI"
    assert by_train[8]["next_station"]["code"] == "BKK"


def _edge(edge_id: int, kind: str, coords: list[list[float]]) -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": edge_id,
        "geometry": {"type": "LineString", "coordinates": coords},
        "properties": {"edge_kind": kind},
    }


def test_network_edges_are_filtered_by_bbox_and_kind(
    client: TestClient, seed: fakeredis.FakeRedis
) -> None:
    _load_reference_data(seed)
    seed.set(
        KEYS.network_edges,
        json.dumps(
            [
                _edge(1, "track", [[100.4, 13.6], [100.6, 13.8]]),
                _edge(2, "track", [[98.9, 18.7], [99.0, 18.8]]),
                _edge(3, "operational_link", [[100.5, 13.7], [100.55, 13.75]]),
            ]
        ),
    )
    bbox = {"min_lon": 100.0, "min_lat": 13.0, "max_lon": 101.0, "max_lat": 14.0}

    def ids(**params: Any) -> list[int]:
        body = client.get("/api/v1/network/edges", params=params).json()
        return [feature["id"] for feature in body["features"]]

    assert ids() == [1, 2]
    assert ids(**bbox) == [1]
    assert ids(**bbox, include_synthetic=True) == [1, 3]
    # A partial box is no box.
    assert ids(min_lon=100.0) == [1, 2]
