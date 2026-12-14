import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
from pydantic import TypeAdapter
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketState

from app.broadcaster import Generation
from app.config import Settings
from app.streams import TrajectorySession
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


def test_connections_per_client_are_capped(
    client: TestClient, harness: Harness, settings: Settings
) -> None:
    harness.publish_trajectories([make_trajectory(1, 100.5, 13.5)])
    settings.ws_max_connections_per_client = 2
    with (
        client.websocket_connect("/ws/trajectory") as first,
        client.websocket_connect("/ws/trajectory") as second,
    ):
        _receive(first, "snapshot")
        _receive(second, "snapshot")
        with client.websocket_connect("/ws/trajectory") as third:
            message = third.receive()
        assert message["type"] == "websocket.close"
        assert message["code"] == 1013
    # The slots are released when the sessions end.
    with client.websocket_connect("/ws/trajectory") as again:
        _receive(again, "snapshot")


def test_a_burst_of_viewport_changes_yields_one_snapshot_of_the_last(
    client: TestClient, harness: Harness, settings: Settings
) -> None:
    harness.publish_trajectories(
        [make_trajectory(1, 100.5, 13.5), make_trajectory(2, 99.0, 18.8)]
    )
    settings.ws_min_snapshot_interval_seconds = 0.3
    with client.websocket_connect("/ws/trajectory?bbox=100,13,101,14") as ws:
        assert [t["train_id"] for t in _receive(ws, "snapshot")["content"]] == [1]
        for _ in range(5):
            ws.send_text("BBOX 100,13,101,14.5")
            ws.send_text("BBOX 100,13,101,14")
        ws.send_text("BBOX 98.5,18.5,99.5,19.0")
        assert [t["train_id"] for t in _receive(ws, "snapshot")["content"]] == [2]
        ws.send_text("PING")
        # Nothing but keepalives, deltas and the pong follow: no stale snapshots.
        for _ in range(20):
            raw = ws.receive_text()
            if raw == "pong":
                break
            assert json.loads(raw)["source"] != "snapshot"
        else:
            raise AssertionError("no pong")


def test_oversized_client_messages_close_the_session(
    client: TestClient, harness: Harness
) -> None:
    harness.publish_trajectories([make_trajectory(1, 100.5, 13.5)])
    with client.websocket_connect("/ws/trajectory") as ws:
        _receive(ws, "snapshot")
        ws.send_text("BBOX " + "1" * 1_000)
        for _ in range(20):
            message = ws.receive()
            if message["type"] == "websocket.close":
                break
        else:
            raise AssertionError("session was not closed")
    assert message["code"] == 1009


async def test_a_client_that_stops_reading_is_disconnected() -> None:
    async def never_returns(_text: str) -> None:
        await asyncio.Event().wait()

    async def no_messages() -> str:
        await asyncio.Event().wait()
        return ""

    websocket = MagicMock()
    websocket.application_state = WebSocketState.CONNECTED
    websocket.send_text = never_returns
    websocket.receive_text = no_messages
    websocket.close = AsyncMock()
    broadcaster = MagicMock()
    broadcaster.current = Generation(number=1)
    viewport = MagicMock()
    viewport.select.return_value = set()

    session = TrajectorySession(
        websocket,
        broadcaster,
        viewport,
        bbox=None,
        keepalive_interval=30,
        send_timeout=0.05,
    )
    await asyncio.wait_for(session.run(), timeout=2)

    websocket.close.assert_awaited_once_with(1013, "Client too slow")
