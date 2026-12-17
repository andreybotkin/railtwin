"""Open TTS v3 live state collection (``ttsMain``, ``viewSubTrain``, network status)."""

from __future__ import annotations

import asyncio
import contextlib
import re
import time
from typing import TYPE_CHECKING, Any

import aiohttp
import socketio

from railtwin_core.contracts import LiveStopUpdate, LiveTrainState, LiveTtsSnapshot
from railtwin_core.delays import LiveTtsStore
from railtwin_core.observability import get_logger

if TYPE_CHECKING:
    from collections.abc import Mapping

    from redis.asyncio import Redis

    from app.config import Settings

logger = get_logger(__name__)

_VIEW_SUB_TRAIN_EVENT = "viewSubTrain"
_NETWORK_STATUS_PATH = "/ttsAPI/public/network-status"
_DUE_TO_RE = re.compile(r"^due\s+to\s+", re.IGNORECASE)


def clean_delay_cause(value: Any) -> str | None:
    """Normalize a TTS delay cause string, removing redundant ``due to`` prefixes."""
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text:
        return None
    text = _DUE_TO_RE.sub("", text).strip(" ,.;:")
    return text or None


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _opt_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except TypeError, ValueError:
        return None


def _parse_tts_main_train(item: Mapping[str, Any]) -> LiveTrainState | None:
    train_number = str(item.get("train_code") or "").strip()
    if not train_number:
        return None

    raw_delay = item.get("act_dep_late")
    if raw_delay is None:
        raw_delay = item.get("act_arr_late")
    delay_minutes = _opt_int(raw_delay) or 0

    current_status = _opt_int(item.get("current_status")) or 0
    cancelled = _opt_int(item.get("cancel_flag")) == 1 or current_status == 99

    return LiveTrainState(
        train_number=train_number,
        runhash=_opt_str(item.get("runhash")),
        delay_minutes=delay_minutes,
        cancelled=cancelled,
        diverted=_opt_int(item.get("is_divert")) == 1,
        at_station=_opt_int(item.get("at_station_f")) == 1,
        current_stop_code=_opt_str(item.get("stop_code")),
        next_stop_code=_opt_str(item.get("next_stop_code")),
        next_stop_delay_minutes=_opt_int(item.get("next_est_arr_late")),
        train_sub_type_id=_opt_int(item.get("train_sub_type_id")),
        subtype_en=_opt_str(item.get("code_en")),
        subtype_th=_opt_str(item.get("code_th")),
        delay_cause_en=clean_delay_cause(item.get("delay_cause_en")),
        delay_cause_th=_opt_str(item.get("delay_cause_th")),
        effective_origin_en=_opt_str(item.get("eff_begin_stop_name_en")),
        effective_origin_th=_opt_str(item.get("eff_begin_stop_name")),
        effective_destination_en=_opt_str(item.get("eff_end_stop_name_en")),
        effective_destination_th=_opt_str(item.get("eff_end_stop_name")),
    )


def parse_tts_main_states(payload: Any) -> dict[str, LiveTrainState]:
    """Parse ``ttsMain`` into ``{train_number: LiveTrainState}``."""
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return {}
    trains: dict[str, LiveTrainState] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        state = _parse_tts_main_train(row)
        if state is not None:
            trains[state.train_number] = state
    return trains


def parse_subtrain_stops(payload: Any) -> list[LiveStopUpdate]:
    """Parse ``viewSubTrain`` stop rows into ordered :class:`LiveStopUpdate` items."""
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return []
    stops: list[LiveStopUpdate] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = _opt_str(row.get("station_code"))
        if not code:
            continue
        cs = _opt_int(row.get("current_status")) or 0
        departed = cs == 14 or bool(_opt_str(row.get("act_deptime")))
        at_station = (not departed) and (9 <= cs < 14 or cs == 16)
        delay_minutes: int | None = None
        candidates = (
            ("act_dep_late", "est_dep_late", "act_arr_late", "est_arr_late")
            if departed
            else ("est_dep_late", "act_dep_late", "act_arr_late", "est_arr_late")
        )
        for field in candidates:
            parsed = _opt_int(row.get(field))
            if parsed is not None:
                delay_minutes = parsed
                break
        stops.append(
            LiveStopUpdate(
                station_code=code,
                platform=_opt_str(row.get("platform")),
                gate=_opt_str(row.get("gate")),
                delay_minutes=delay_minutes,
                departed=departed,
                at_station=at_station,
            )
        )
    return stops


def parse_network_cancellations(payload: Any) -> set[str]:
    """Extract cancelled train numbers from ``/ttsAPI/public/network-status``."""
    if not isinstance(payload, dict):
        return set()
    zones = payload.get("zones")
    if not isinstance(zones, list):
        return set()
    cancelled: set[str] = set()
    for zone in zones:
        if not isinstance(zone, dict):
            continue
        raw_trains = zone.get("cancel_trains")
        if not isinstance(raw_trains, list):
            continue
        for train in raw_trains:
            number = str(train or "").strip()
            if number:
                cancelled.add(number)
    return cancelled


async def _fetch_subtrain_stops_map(
    runhashes: list[str],
    settings: Settings,
) -> dict[str, list[LiveStopUpdate]]:
    if not runhashes:
        return {}
    sio = socketio.AsyncClient(
        ssl_verify=settings.tts_verify_tls,
        logger=False,
        engineio_logger=False,
        reconnection=False,
    )
    results: dict[str, list[LiveStopUpdate]] = {}
    semaphore = asyncio.Semaphore(settings.tts_subtrain_concurrency)

    try:
        await sio.connect(
            settings.tts_server_url,
            transports=["websocket"],
            headers={
                "Origin": settings.tts_origin,
                "Referer": f"{settings.tts_origin}/v3/",
            },
            wait_timeout=int(settings.tts_connect_timeout_seconds),
        )

        async def _query(runhash: str) -> None:
            async with semaphore:
                try:
                    raw = await sio.call(
                        _VIEW_SUB_TRAIN_EVENT,
                        runhash,
                        timeout=settings.tts_response_timeout_seconds,
                    )
                    stops = parse_subtrain_stops(raw)
                    if stops:
                        results[runhash] = stops
                except Exception as exc:
                    logger.debug(
                        "tts_subtrain_fetch_failed",
                        runhash=runhash,
                        error=repr(exc),
                    )

        await asyncio.gather(*(_query(runhash) for runhash in runhashes))
    except Exception as exc:
        logger.warning("tts_subtrain_connect_failed", error=repr(exc))
    finally:
        with contextlib.suppress(Exception):
            await sio.disconnect()

    return results


async def _fetch_network_cancellations(settings: Settings) -> set[str]:
    url = f"{settings.tts_origin.rstrip('/')}{_NETWORK_STATUS_PATH}"
    timeout = aiohttp.ClientTimeout(
        total=min(15.0, settings.tts_response_timeout_seconds)
    )
    connector = aiohttp.TCPConnector(ssl=settings.tts_verify_tls)
    try:
        async with (
            aiohttp.ClientSession(timeout=timeout, connector=connector) as session,
            session.get(
                url,
                headers={"Referer": f"{settings.tts_origin}/v3/"},
            ) as response,
        ):
            if response.status != 200:
                logger.warning(
                    "tts_network_status_unexpected_status", status=response.status
                )
                return set()
            return parse_network_cancellations(await response.json())
    except Exception as exc:
        logger.warning("tts_network_status_fetch_failed", error=repr(exc))
        return set()


async def collect_live_tts(
    redis: Redis,
    main_payload: Any,
    settings: Settings,
) -> LiveTtsSnapshot:
    """Collect open TTS v3 details (stops, causes, cancellations) into Redis."""
    trains = parse_tts_main_states(main_payload)
    network_cancelled = await _fetch_network_cancellations(settings)

    runhashes = [
        state.runhash
        for state in trains.values()
        if state.runhash and not state.cancelled
    ]
    stops_by_hash = (
        await _fetch_subtrain_stops_map(runhashes, settings)
        if settings.tts_fetch_subtrain_details and runhashes
        else {}
    )

    cancelled: set[str] = set(network_cancelled)
    updated_trains: dict[str, LiveTrainState] = {}
    for number, state in trains.items():
        is_cancelled = state.cancelled or number in network_cancelled
        if is_cancelled:
            cancelled.add(number)
        stops = stops_by_hash.get(state.runhash or "", [])
        if is_cancelled != state.cancelled or stops:
            updated_trains[number] = state.model_copy(
                update={"cancelled": is_cancelled, "stops": stops}
            )
        else:
            updated_trains[number] = state

    snapshot = LiveTtsSnapshot(
        collected_at_ms=int(time.time() * 1000),
        trains=updated_trains,
        cancelled_trains=sorted(cancelled),
    )
    await LiveTtsStore(redis).replace(snapshot)
    logger.info(
        "tts_live_snapshot_stored",
        trains=len(updated_trains),
        with_stops=sum(bool(s.stops) for s in updated_trains.values()),
        cancelled=len(snapshot.cancelled_trains),
    )
    return snapshot
