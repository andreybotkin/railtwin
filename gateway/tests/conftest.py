from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import fakeredis
import httpx2
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from railtwin_core import redis_keys


def make_trajectory(
    train_id: int, lon: float, lat: float, version: int = 1
) -> dict[str, Any]:
    return {
        "train_id": train_id,
        "generated_at_ms": version,
        "valid_until_ms": version + 600_000,
        "route_coords": [[lon, lat], [lon + 0.1, lat + 0.1]],
        "route_length_m": 15000.0,
        "frames": [
            {
                "t_ms": version,
                "lon": lon,
                "lat": lat,
                "geom_fraction": 0.0,
                "head_distance_m": 0.0,
                "rotation_deg": 0.0,
                "speed_kmh": 50.0,
            }
        ],
        "anchors": [],
        "consist": {
            "locomotive_length_m": 20.0,
            "car_count": 1,
            "car_length_m": 20.0,
            "total_length_m": 40.0,
        },
        "meta": {
            "train_id": train_id,
            "train_number": str(train_id),
            "train_type": "rapid",
            "color": "#000000",
            "route_progress_pct": 0.0,
            "segment_progress_pct": 0.0,
        },
        "bounds": [lon, lat, lon + 0.1, lat + 0.1],
    }


TOPOLOGY = {
    "topology_version": "v1",
    "physical_nodes_count": 2,
    "physical_edges_count": 1,
    "station_nodes_count": 2,
    "physical_components_count": 1,
    "station_components_count": 1,
    "operational_links_count": 0,
    "main_component_station_count": 2,
    "disconnected_station_count": 0,
    "unsnapped_station_count": 0,
    "max_snap_distance_m": None,
    "built_at": "2026-12-01T00:00:00Z",
}


class Harness:
    """Shared fake Redis server plus helpers to publish read-model data."""

    def __init__(self) -> None:
        self.server = fakeredis.FakeServer()
        self.redis = fakeredis.FakeRedis(server=self.server)

    def publish_trajectories(self, trajectories: list[dict[str, Any]]) -> None:
        self.redis.set(redis_keys.TRAJECTORIES_LATEST, json.dumps(trajectories))
        for trajectory in trajectories:
            self.redis.set(
                redis_keys.trajectory_key(trajectory["train_id"]),
                json.dumps(trajectory),
            )
        self.redis.publish(redis_keys.TRAJECTORIES_UPDATED_CHANNEL, "1")

    def publish_map(self) -> None:
        self.redis.set(redis_keys.TOPOLOGY_METADATA, json.dumps(TOPOLOGY))
        self.redis.set(redis_keys.MAP_STATIONS, json.dumps([]))
        self.redis.set(
            redis_keys.MAP_NETWORK_EDGES,
            json.dumps({"type": "FeatureCollection", "features": []}),
        )


@pytest.fixture
def harness() -> Harness:
    return Harness()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        log_format="console",
        trajectory_refresh_interval_seconds=0.05,
        ws_keepalive_interval_seconds=0.2,
        rate_limit_per_minute=600,
        rate_limit_burst=100,
    )


@pytest.fixture
def client(
    harness: Harness, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setattr(
        main.Redis,
        "from_url",
        lambda *_a, **_k: fakeredis.FakeAsyncRedis(server=harness.server),
    )

    def upstream(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200, json={"path": request.url.path, "query": str(request.url.params)}
        )

    real_client = httpx2.AsyncClient
    monkeypatch.setattr(
        main.httpx2,
        "AsyncClient",
        lambda **kwargs: real_client(
            transport=httpx2.MockTransport(upstream), **kwargs
        ),
    )
    with TestClient(main.create_app(settings)) as test_client:
        yield test_client
