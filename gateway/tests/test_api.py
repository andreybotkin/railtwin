import json

import pytest
from fastapi.testclient import TestClient

from railtwin_core import redis_keys

from .conftest import Harness, make_trajectory


def test_map_snapshot_supports_conditional_requests(
    client: TestClient, harness: Harness
) -> None:
    harness.publish_map()

    first = client.get("/api/v1/map/topology")
    assert first.status_code == 200
    assert first.json()["topology"]["topology_version"] == "v1"
    assert first.headers["cache-control"].startswith("public")

    cached = client.get(
        "/api/v1/map/topology", headers={"If-None-Match": first.headers["etag"]}
    )
    assert cached.status_code == 304


def test_readiness_waits_for_topology(client: TestClient, harness: Harness) -> None:
    assert client.get("/ready").status_code == 503
    harness.publish_map()
    assert client.get("/ready").status_code == 200


def test_trajectories_are_filtered_by_viewport(
    client: TestClient, harness: Harness
) -> None:
    harness.publish_trajectories(
        [make_trajectory(1, 100.5, 13.5), make_trajectory(2, 99.0, 18.8)]
    )
    client.app.state.gateway.broadcaster  # noqa: B018 - lifespan is running
    _wait_for_generation(client)

    everything = client.get("/api/v1/trains/trajectories")
    bangkok = client.get(
        "/api/v1/trains/trajectories", params={"bbox": "100,13,101,14"}
    )

    assert {t["train_id"] for t in everything.json()} == {1, 2}
    assert [t["train_id"] for t in bangkok.json()] == [1]
    assert bangkok.headers["x-trajectory-count"] == "1"
    assert (
        client.get("/api/v1/trains/trajectories", params={"bbox": "x"}).status_code
        == 400
    )


def test_single_trajectory_and_missing_train(
    client: TestClient, harness: Harness
) -> None:
    harness.publish_trajectories([make_trajectory(7, 100.5, 13.5)])

    assert client.get("/api/v1/trains/7/trajectory").json()["train_id"] == 7
    assert client.get("/api/v1/trains/8/trajectory").status_code == 404
    assert client.get("/api/v1/trains/8/stopsequence").status_code == 404


def test_train_route_is_served_from_its_own_key(
    client: TestClient, harness: Harness
) -> None:
    route = {
        "train_id": 7,
        "route_coords": [[100.5, 13.5], [100.6, 13.6]],
        "route_length_m": 15000.0,
    }
    harness.redis.set(redis_keys.train_route_key(7), json.dumps(route))

    served = client.get("/api/v1/trains/7/route")

    assert served.status_code == 200
    assert served.json() == route
    assert served.headers["cache-control"].startswith("public")
    assert client.get("/api/v1/trains/8/route").status_code == 404


@pytest.mark.parametrize(
    "path",
    ["stations", "stations/12", "schedules/station/3/upcoming", "network/edges"],
)
def test_public_reference_data_is_proxied(client: TestClient, path: str) -> None:
    response = client.get(f"/api/v1/{path}", params={"page": 2})
    assert response.status_code == 200
    assert response.json() == {"path": f"/api/v1/{path}", "query": "page=2"}


@pytest.mark.parametrize(
    "path",
    [
        "movement-plans/summary",
        "stations/../movement-plans",
        "http:%2F%2Fevil",
        "admin",
    ],
)
def test_internal_or_malformed_paths_are_not_proxied(
    client: TestClient, path: str
) -> None:
    assert client.get(f"/api/v1/{path}").status_code == 404


def test_security_headers_and_request_id(client: TestClient) -> None:
    response = client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-request-id"]


def _wait_for_generation(client: TestClient) -> None:
    import time

    # Generous deadline for slow CI runners; a healthy run returns in ~0.1 s.
    broadcaster = client.app.state.gateway.broadcaster
    deadline = time.monotonic() + 10
    while not broadcaster.current.fragments:
        if time.monotonic() >= deadline:
            raise AssertionError("the broadcaster built no generation within 10 s")
        time.sleep(0.02)


def test_saved_formation_by_public_number(client: TestClient, harness: Harness) -> None:
    key = redis_keys.FORMATION_CATALOG
    assert client.get("/api/v1/formations/201").status_code == 404
    saved = make_trajectory(9, 100, 14)["consist"]
    harness.redis.hset(key, "201", json.dumps(saved))
    assert client.get("/api/v1/formations/201").json() == saved
