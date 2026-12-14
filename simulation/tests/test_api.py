"""HTTP wiring of the query API: health, reference reads, error handling."""

from __future__ import annotations

import json
from collections.abc import Iterator

import fakeredis
import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from app.services.reference_data import ReferenceDataKeys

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
