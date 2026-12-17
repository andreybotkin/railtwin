from unittest.mock import AsyncMock, MagicMock

import fakeredis
import pytest
from pydantic import SecretStr

from app.formations import collect_formations, parse_formation, parse_runs
from railtwin_core import redis_keys
from railtwin_core.contracts import ConsistSpec
from railtwin_core.formations import FormationStore

RUN = {"train_code": "39", "started_on": "2026-12-17T00:00:00.000Z", "runhash": "abc"}
KEY = "39:2026-12-17"
DATA = {
    "source": "plan",
    "cars": [
        {"is_loco": 1},
        {
            "is_loco": "0",
            "car_number": 3,
            "pax_class": 2,
            "pax_berth": "2",
            "aircon_flag": 1,
        },
        {"use_type_name": "รถเสบียง"},
        {"is_loco": True},
    ],
}


def test_runs():
    assert parse_runs({"data": [RUN, RUN, {}, None]}) == {KEY: "abc"}
    assert parse_runs([RUN, {**RUN, "runhash": "def"}]) == {}
    assert parse_runs([{**RUN, "cancel_flag": 1}]) == {}
    assert parse_runs([{**RUN, "started_on": "2026-12-17"}]) == {KEY: "abc"}


def test_order_and_lengths():
    f = parse_formation("abc", DATA)
    assert f.source == "plan"
    assert [c.kind for c in f.vehicles] == [
        "locomotive",
        "sleeper",
        "dining",
        "locomotive",
    ]
    assert f.vehicles[1].aircon and f.vehicles[1].number == "3"
    spec = ConsistSpec.build(locomotive_length_m=20, car_count=11, car_length_m=24)
    assert spec.with_formation(f).car_count == 2
    assert spec.with_formation(f).total_length_m == 88
    assert spec.car_count == 11
    unit = parse_formation("def", {"cars": [{"pax_berth": 1, "aircon_flag": "0"}]})
    assert unit.source == "tts" and unit.vehicles[0].aircon is False
    assert spec.with_formation(unit).total_length_m == 24


@pytest.mark.parametrize(
    "cars", [[], [None], [{}], [{"is_loco": 1}, {}], [{"is_loco": 1}] * 101]
)
def test_invalid_formation(cars):
    with pytest.raises(ValueError):
        parse_formation("abc", {"cars": cars})


@pytest.mark.parametrize("status", [None, 200, 403, 429, 500])
async def test_fetch(monkeypatch, status):
    redis = fakeredis.FakeAsyncRedis()
    session = MagicMock()
    monkeypatch.setattr("app.formations.aiohttp.ClientSession", session)
    monkeypatch.setattr("app.formations.asyncio.sleep", AsyncMock())
    session.return_value.__aenter__.return_value = MagicMock()
    get = session.return_value.__aenter__.return_value.get
    response = get.return_value.__aenter__.return_value
    response.status = status
    response.json = AsyncMock(return_value=DATA)
    await collect_formations(
        redis,
        {KEY: "abc", "26:2026-12-17": "def"},
        SecretStr("test") if status else None,
    )
    assert get.call_count == (2 if status == 200 else 1 if status else 0)
    runs = await FormationStore(redis).read()
    assert runs[KEY].source == ("plan" if status == 200 else "estimate")
    assert await redis.ttl(redis_keys.TRAIN_FORMATIONS) > 0
    await redis.aclose()


async def test_export_only_applies_to_active_hash(tmp_path):
    import json

    redis = fakeredis.FakeAsyncRedis()
    (tmp_path / "abc.json").write_text(json.dumps(DATA))
    (tmp_path / "def.json").write_text("invalid")
    await collect_formations(
        redis, {KEY: "abc", "26:2026-12-17": "def"}, None, tmp_path
    )
    runs = await FormationStore(redis).read()
    assert runs[KEY].vehicles[2].kind == "dining"
    assert runs["26:2026-12-17"].source == "estimate"
    await collect_formations(redis, {KEY: "another"}, None, tmp_path)
    assert (await FormationStore(redis).read())[KEY].source == "estimate"
    await redis.aclose()


async def test_socket_includes_on_time_runs(monkeypatch):
    from app.config import Settings
    from app.tts import TtsClient

    socket = MagicMock()
    events = {}
    socket.on = lambda event, handler: events.update({event: handler})

    async def connect(*args, **kwargs):
        await events["connect"]()

    socket.connect = connect
    socket.disconnect = AsyncMock()
    socket.call = AsyncMock(return_value=[RUN])
    monkeypatch.setattr("app.tts.socketio.AsyncClient", lambda **kw: socket)
    client = TtsClient(Settings())
    assert await client.fetch_delays() == {}
    assert client.runs == {KEY: "abc"}


async def test_train_201_export():
    from pathlib import Path

    directory = Path(__file__).parent / "fixtures" / "consists"
    key = "201:test-service-date"
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    await collect_formations(redis, {key: "yc81zdxTNhoOHUio"}, None, directory)
    formation = (await FormationStore(redis).read())[key]
    assert formation.source == "tts"
    assert formation.latest_station == "พิษณุโลก"
    assert [v.kind for v in formation.vehicles] == ["locomotive", "crew"] + ["seat"] * 6
    assert formation.vehicles[1].bogey_name == "บสพ."
    assert [v.position for v in formation.vehicles] == list(range(1, 9))
    assert all(v.number is None for v in formation.vehicles)
    assert all(
        v.aircon is False and v.travel_class == "3" and v.bogey_name == "บชส."
        for v in formation.vehicles[2:]
    )
    assert sum(v.seats or 0 for v in formation.vehicles) == 456
    spec = ConsistSpec.build(locomotive_length_m=20, car_count=8, car_length_m=20)
    assert spec.with_formation(formation).car_count == 7
    await collect_formations(redis, {key: "different"}, None, directory)
    assert (await FormationStore(redis).read())[key].source == "estimate"
    await redis.aclose()


def test_position_and_count():
    cars = [
        {"position": 2, "is_loco": False, "sort_number": 1},
        {"position": 1, "is_loco": True, "sort_number": 2},
    ]
    assert parse_formation("abc", {"cars": cars}).vehicles[0].kind == "locomotive"
    with pytest.raises(ValueError, match="Incomplete"):
        parse_formation("abc", {"cars": cars, "count": 3})
    with pytest.raises(ValueError, match="Ambiguous"):
        parse_formation("abc", {"cars": [cars[0], cars[0]]})


def test_parse_formation_with_changes_and_no_dining() -> None:
    payload = {
        "source": "tts",
        "cars": [
            {"is_loco": True, "position": 1},
            {
                "car_number": "1",
                "pax_class": "2",
                "pax_berth": 2,
                "aircon_flag": 1,
                "position": 2,
            },
            {
                "car_number": "2",
                "pax_class": "2",
                "pax_berth": 2,
                "aircon_flag": 1,
                "position": 3,
            },
        ],
        "changes": [
            {
                "type": "downgrade",
                "cars": "2",
                "from_en": "2nd Class A/C Sleeper",
                "to_en": "2nd Class Fan Seat",
                "from_th": "รถนอนปรับอากาศชั้น 2",
                "to_th": "รถนั่งพัดลมชั้น 2",
            },
            {"type": "no_dining"},
        ],
    }
    f = parse_formation("abc", payload)
    assert f.vehicles[1].changed is False
    assert f.vehicles[2].changed is True
    assert f.notice_en == (
        "Car 2: 2nd Class A/C Sleeper → 2nd Class Fan Seat; "
        "Dining car not in service on this trip"
    )
    assert (
        f.notice_th
        == "คันที่ 2: เดิม รถนอนปรับอากาศชั้น 2 → รถนั่งพัดลมชั้น 2; ตู้เสบียง งดให้บริการเที่ยวนี้"
    )


def test_tts_api_token_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import Settings

    monkeypatch.setenv("TTS_API_TOKEN", "official-token")
    settings = Settings()
    assert settings.effective_consist_token is not None
    assert settings.effective_consist_token.get_secret_value() == "official-token"
