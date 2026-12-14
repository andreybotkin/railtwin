import json
from typing import Any

from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from starlette.testclient import WebSocketTestSession

from railtwin_core.contracts import TrajectoryStreamMessage

from .conftest import Harness, make_trajectory

# Every frame the server sends must satisfy the published wire contract
# (docs/api/asyncapi.yaml), not just the fields a test happens to inspect.
_STREAM_MESSAGE: TypeAdapter[object] = TypeAdapter(TrajectoryStreamMessage)


def _receive(ws: WebSocketTestSession, source: str) -> dict[str, Any]:
    """Skip keepalives until a message of the wanted kind arrives."""
    for _ in range(50):
        message: dict[str, Any] = json.loads(ws.receive_text())
        _STREAM_MESSAGE.validate_python(message)
        if message["source"] == source:
            return message
    raise AssertionError(f"no {source} message received")


def test_snapshot_then_batched_delta(client: TestClient, harness: Harness) -> None:
    harness.publish_trajectories(
        [make_trajectory(1, 100.5, 13.5), make_trajectory(2, 100.6, 13.6)]
    )

    with client.websocket_connect("/ws/trajectory") as ws:
        snapshot = _receive(ws, "snapshot")
        assert [t["train_id"] for t in snapshot["content"]] == [1, 2]

        # Train 1 moves, train 2 finishes its run, train 3 departs.
        harness.publish_trajectories(
            [
                make_trajectory(1, 100.55, 13.5, version=2),
                make_trajectory(3, 100.7, 13.7),
            ]
        )
        delta = _receive(ws, "delta")
        assert sorted(t["train_id"] for t in delta["updated"]) == [1, 3]
        assert delta["deleted"] == [2]


def test_viewport_change_triggers_a_new_snapshot(
    client: TestClient, harness: Harness
) -> None:
    harness.publish_trajectories(
        [make_trajectory(1, 100.5, 13.5), make_trajectory(2, 99.0, 18.8)]
    )

    with client.websocket_connect("/ws/trajectory?bbox=100,13,101,14") as ws:
        assert [t["train_id"] for t in _receive(ws, "snapshot")["content"]] == [1]
        ws.send_text("BBOX 98.5,18.5,99.5,19.0")
        assert [t["train_id"] for t in _receive(ws, "snapshot")["content"]] == [2]
        ws.send_text("RESET")
        assert len(_receive(ws, "snapshot")["content"]) == 2


def test_keepalive_and_ping(client: TestClient, harness: Harness) -> None:
    harness.publish_trajectories([make_trajectory(1, 100.5, 13.5)])
    with client.websocket_connect("/ws/trajectory") as ws:
        _receive(ws, "snapshot")
        assert _receive(ws, "keepalive")["timestamp"] > 0
        ws.send_text("PING")
        for _ in range(20):
            if ws.receive_text() == "pong":
                break
        else:
            raise AssertionError("no pong")


def test_invalid_initial_bbox_closes_with_policy_violation(client: TestClient) -> None:
    with client.websocket_connect("/ws/trajectory?bbox=bad") as ws:
        message = ws.receive()
    assert message["type"] == "websocket.close"
    assert message["code"] == 1008
