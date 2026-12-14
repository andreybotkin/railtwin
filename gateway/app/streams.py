"""``/ws/trajectory`` session handling (protocol: ``docs/api/asyncapi.yaml``).

Each session keeps the per-train versions it has already sent. When the
broadcaster publishes a new generation, the session sends one batched
``delta`` message with the trajectories that changed inside the client's
viewport and the ids that left it. A full ``snapshot`` is sent on connect and
after every viewport change or ``RESET``.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

from fastapi import WebSocket, WebSocketDisconnect
from prometheus_client import Gauge
from starlette.websockets import WebSocketState

from app.broadcaster import Generation, now_ms
from app.viewport import BBox

if TYPE_CHECKING:
    from app.broadcaster import TrajectoryBroadcaster
    from app.viewport import ViewportFilter

ACTIVE_SESSIONS = Gauge("gateway_ws_sessions", "Open trajectory WebSocket sessions.")

CLOSE_POLICY_VIOLATION = 1008
CLOSE_TRY_AGAIN_LATER = 1013


def _dump(message: dict[str, Any]) -> str:
    return json.dumps(message, separators=(",", ":"))


class TrajectorySession:
    def __init__(
        self,
        websocket: WebSocket,
        broadcaster: TrajectoryBroadcaster,
        viewport: ViewportFilter,
        *,
        bbox: BBox | None,
        keepalive_interval: float,
    ) -> None:
        self._ws = websocket
        self._broadcaster = broadcaster
        self._viewport = viewport
        self._bbox = bbox
        self._keepalive_interval = keepalive_interval
        self._sent: dict[int, int] = {}
        self._needs_snapshot = True
        self._client_changed = asyncio.Event()

    async def run(self) -> None:
        ACTIVE_SESSIONS.inc()
        reader = asyncio.create_task(self._read_client_messages())
        try:
            await self._send_loop(reader)
        except WebSocketDisconnect, RuntimeError, OSError:
            # The client went away mid-send (uvicorn raises ClientDisconnected,
            # an OSError subclass; Starlette raises RuntimeError after close).
            pass
        finally:
            reader.cancel()
            ACTIVE_SESSIONS.dec()

    async def _send_loop(self, reader: asyncio.Task[None]) -> None:
        generation = self._broadcaster.current
        while not reader.done():
            if self._needs_snapshot:
                await self._send_snapshot(generation)
            else:
                await self._send_delta(generation)

            next_generation = asyncio.create_task(
                self._broadcaster.wait_for_change(
                    generation.number, max_wait=self._keepalive_interval
                )
            )
            client_changed = asyncio.create_task(self._client_changed.wait())
            done, pending = await asyncio.wait(
                {next_generation, client_changed, reader},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending - {reader}:
                task.cancel()
            self._client_changed.clear()
            if next_generation in done:
                newer = next_generation.result()
                if newer.number == generation.number and not self._needs_snapshot:
                    await self._send({"source": "keepalive", "timestamp": now_ms()})
                generation = newer
            else:
                generation = self._broadcaster.current

    async def _send_snapshot(self, generation: Generation) -> None:
        selected = self._viewport.select(generation.trajectories, self._bbox)
        await self._send(
            {
                "source": "snapshot",
                "content": [generation.trajectories[i] for i in sorted(selected)],
                "timestamp": now_ms(),
            }
        )
        self._sent = {i: generation.versions[i] for i in selected}
        self._needs_snapshot = False

    async def _send_delta(self, generation: Generation) -> None:
        selected = self._viewport.select(generation.trajectories, self._bbox)
        updated = [
            i for i in sorted(selected) if self._sent.get(i) != generation.versions[i]
        ]
        deleted = sorted(set(self._sent) - selected)
        if not updated and not deleted:
            return
        await self._send(
            {
                "source": "delta",
                "updated": [generation.trajectories[i] for i in updated],
                "deleted": deleted,
                "timestamp": now_ms(),
            }
        )
        self._sent = {i: generation.versions[i] for i in selected}

    async def _send(self, message: dict[str, Any]) -> None:
        if self._ws.application_state is WebSocketState.CONNECTED:
            await self._ws.send_text(_dump(message))

    async def _read_client_messages(self) -> None:
        """Handle ``BBOX …``, ``RESET`` and ``PING`` until the client disconnects."""
        try:
            while True:
                message = (await self._ws.receive_text()).strip()
                if message.upper() == "PING":
                    await self._ws.send_text("pong")
                elif message.upper() == "RESET":
                    self._bbox = None
                    self._request_snapshot()
                elif message.upper().startswith("BBOX "):
                    bbox = BBox.parse(message[5:].strip())
                    if bbox is None:
                        await self._ws.close(CLOSE_POLICY_VIOLATION, "Invalid bbox")
                        return
                    if bbox != self._bbox:
                        self._bbox = bbox
                        self._request_snapshot()
        except WebSocketDisconnect:
            return

    def _request_snapshot(self) -> None:
        self._needs_snapshot = True
        self._client_changed.set()
