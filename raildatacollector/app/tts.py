"""Client for the State Railway of Thailand Train Tracking System (TTS).

TTS exposes live running data over Socket.IO: emitting ``ttsMain`` returns a
list of trains with their current arrival/departure lateness in minutes.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any, Protocol

import socketio

from app.formations import parse_runs
from railtwin_core.observability import get_logger

if TYPE_CHECKING:
    from app.config import Settings

logger = get_logger(__name__)

TTS_MAIN_EVENT = "ttsMain"


class DelaySource(Protocol):
    """Anything that can report ``{train_number: delay_minutes}``."""

    async def fetch_delays(self) -> dict[str, int] | None:
        """Return the current delays, or ``None`` when the source is unavailable."""
        ...


def parse_delays(payload: Any) -> dict[str, int]:
    """Convert a raw ``ttsMain`` payload into ``{train_number: delay_minutes}``.

    The departure lateness is preferred and the arrival lateness is the
    fallback. Negative values (trains running early) are preserved; trains
    exactly on time are omitted.
    """
    if isinstance(payload, dict):
        payload = payload.get("data")
    if not isinstance(payload, list):
        logger.warning("tts_unexpected_payload", payload_type=type(payload).__name__)
        return {}

    delays: dict[str, int] = {}
    for item in payload:
        if not isinstance(item, dict):
            continue
        train_number = str(item.get("train_code", "")).strip()
        if not train_number:
            continue
        raw = item.get("act_dep_late") or item.get("act_arr_late") or 0
        try:
            minutes = int(raw)
        except TypeError, ValueError:
            continue
        if minutes:
            delays[train_number] = minutes
    return delays


class TtsClient:
    """One-shot Socket.IO client: connect, call ``ttsMain``, disconnect."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.runs: dict[str, str] = {}
        self.last_payload: Any = None

    async def fetch_delays(self) -> dict[str, int] | None:
        sio = socketio.AsyncClient(
            ssl_verify=self._settings.tts_verify_tls,
            logger=False,
            engineio_logger=False,
            reconnection=False,
        )
        response: asyncio.Future[Any] = asyncio.get_running_loop().create_future()

        async def connect() -> None:
            try:
                payload = await sio.call(
                    TTS_MAIN_EVENT,
                    timeout=self._settings.tts_response_timeout_seconds,
                )
            except Exception as exc:
                if not response.done():
                    response.set_exception(exc)
            else:
                if not response.done():
                    response.set_result(payload)

        async def connect_error(data: Any) -> None:
            if not response.done():
                response.set_exception(ConnectionError(str(data)))

        sio.on("connect", connect)
        sio.on("connect_error", connect_error)

        try:
            await sio.connect(
                self._settings.tts_server_url,
                transports=["websocket"],
                headers={
                    "Origin": self._settings.tts_origin,
                    "Referer": f"{self._settings.tts_origin}/v3/",
                },
                wait_timeout=int(self._settings.tts_connect_timeout_seconds),
            )
            payload = await asyncio.wait_for(
                response, timeout=self._settings.tts_response_timeout_seconds
            )
        except Exception as exc:
            logger.warning("tts_fetch_failed", error=repr(exc))
            return None
        finally:
            with contextlib.suppress(Exception):
                await sio.disconnect()

        self.last_payload = payload
        self.runs = parse_runs(payload)
        delays = parse_delays(payload)
        logger.info(
            "tts_fetch_succeeded",
            trains=len(payload) if isinstance(payload, list) else None,
            delayed=len(delays),
        )
        return delays
