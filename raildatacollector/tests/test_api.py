from collections.abc import AsyncIterator

import fakeredis
import httpx2
import pytest

from app import main
from app.config import Settings


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[httpx2.AsyncClient]:
    fake = fakeredis.FakeAsyncRedis(decode_responses=True)
    monkeypatch.setattr(main.Redis, "from_url", lambda *_a, **_k: fake)

    class NoopTts:
        def __init__(self, _settings: Settings) -> None:
            self.runs = {}

        async def fetch_delays(self) -> dict[str, int]:
            return {"21": 3}

    monkeypatch.setattr(main, "TtsClient", NoopTts)
    app = main.create_app(Settings(log_format="console"))
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://test"
        ) as http,
    ):
        yield http


async def test_probes_and_metrics(client: httpx2.AsyncClient) -> None:
    assert (await client.get("/health")).json() == {"status": "ok", "detail": None}
    assert (await client.get("/ready")).status_code == 200
    assert "collector_delay_runs_total" in (await client.get("/metrics")).text


async def test_manual_trigger_runs_collection(client: httpx2.AsyncClient) -> None:
    response = await client.post("/api/v1/collect/delays")
    assert response.status_code == 202

    status = (await client.get("/api/v1/status")).json()
    assert status["last_run"]["outcome"] == "success"
    assert status["last_run"]["delayed_trains"] == 1
    assert status["next_run_at"] is not None
