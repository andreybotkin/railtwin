from unittest.mock import AsyncMock, MagicMock

import fakeredis
import pytest

from app.config import Settings
from app.live_tts import (
    clean_delay_cause,
    collect_live_tts,
    parse_network_cancellations,
    parse_subtrain_stops,
    parse_tts_main_states,
)
from railtwin_core import redis_keys
from railtwin_core.delays import LiveTtsStore


def test_clean_delay_cause() -> None:
    assert (
        clean_delay_cause(" due to  Waiting for passengers. ")
        == "Waiting for passengers"
    )
    assert clean_delay_cause("   ") is None
    assert clean_delay_cause(None) is None


def test_parse_tts_main_states_extracts_metadata_and_cancellations() -> None:
    payload = [
        {
            "train_code": "9",
            "runhash": "lyMHo7e9OZlgDc7G",
            "act_dep_late": -6,
            "cancel_flag": 0,
            "is_divert": 1,
            "at_station_f": 1,
            "stop_code": 1146,
            "next_stop_code": 1151,
            "next_est_arr_late": -4,
            "train_sub_type_id": 10,
            "code_en": "Uttrawithi",
            "code_th": "อุตราวิถี",
            "delay_cause_en": "due to Track maintenance",
            "delay_cause_th": "เนื่องจากซ่อมทาง",
            "eff_begin_stop_name_en": "Ayutthaya",
            "eff_begin_stop_name": "อยุธยา",
            "eff_end_stop_name_en": "Lampang",
            "eff_end_stop_name": "ลำปาง",
        },
        {
            "train_code": "9502",
            "runhash": "cancelled123",
            "current_status": 99,
        },
        {"train_code": "  "},
        "invalid",
    ]
    states = parse_tts_main_states(payload)
    assert set(states) == {"9", "9502"}
    t9 = states["9"]
    assert t9.delay_minutes == -6
    assert t9.diverted is True
    assert t9.at_station is True
    assert t9.train_sub_type_id == 10
    assert t9.subtype_en == "Uttrawithi"
    assert t9.delay_cause_en == "Track maintenance"
    assert t9.effective_origin_en == "Ayutthaya"
    assert t9.effective_destination_en == "Lampang"
    assert states["9502"].cancelled is True


def test_parse_subtrain_stops_and_network_cancellations() -> None:
    stops = parse_subtrain_stops(
        [
            {
                "station_code": 1000,
                "current_status": 14,
                "platform": "2",
                "gate": "B",
                "act_deptime": "20:05",
                "act_dep_late": 0,
            },
            {
                "station_code": 1031,
                "current_status": 10,
                "platform": "1",
                "est_dep_late": 17,
            },
            {"station_code": ""},
        ]
    )
    assert len(stops) == 2
    assert stops[0].station_code == "1000"
    assert stops[0].departed is True
    assert stops[0].platform == "2"
    assert stops[0].gate == "B"
    assert stops[1].at_station is True
    assert stops[1].delay_minutes == 17

    cancelled = parse_network_cancellations(
        {
            "zones": [
                {"cancel_trains": ["9502", " 201 "]},
                {"cancel_trains": None},
            ]
        }
    )
    assert cancelled == {"9502", "201"}


@pytest.mark.asyncio
async def test_collect_live_tts_stores_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    socket = MagicMock()
    socket.connect = AsyncMock()
    socket.disconnect = AsyncMock()
    socket.call = AsyncMock(
        return_value=[
            {
                "station_code": 1000,
                "current_status": 14,
                "platform": "2",
                "gate": "B",
                "act_dep_late": 5,
            }
        ]
    )
    monkeypatch.setattr("app.live_tts.socketio.AsyncClient", lambda **_kw: socket)

    session = MagicMock()
    monkeypatch.setattr("app.live_tts.aiohttp.ClientSession", session)
    session.return_value.__aenter__.return_value = MagicMock()
    get = session.return_value.__aenter__.return_value.get
    resp = get.return_value.__aenter__.return_value
    resp.status = 200
    resp.json = AsyncMock(return_value={"zones": [{"cancel_trains": ["777"]}]})

    payload = [
        {
            "train_code": "9",
            "runhash": "hash9",
            "act_dep_late": 5,
            "code_en": "Uttrawithi",
        },
        {"train_code": "777", "runhash": "hash777", "act_dep_late": 0},
    ]
    snap = await collect_live_tts(redis, payload, Settings())
    assert snap.cancelled_trains == ["777"]
    assert snap.trains["777"].cancelled is True
    assert snap.trains["9"].stops[0].platform == "2"

    stored = await LiveTtsStore(redis).read()
    assert stored == snap
    assert await redis.ttl(redis_keys.LIVE_TTS_SNAPSHOT) > 0
    await redis.aclose()
