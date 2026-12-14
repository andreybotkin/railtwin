import fakeredis

from app.collector import DelayCollector
from railtwin_core.delays import DelayStore


class StubSource:
    def __init__(self, result: dict[str, int] | Exception | None) -> None:
        self.result = result

    async def fetch_delays(self) -> dict[str, int] | None:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _store() -> DelayStore:
    return DelayStore(fakeredis.FakeAsyncRedis(decode_responses=True))


async def test_successful_run_publishes_snapshot() -> None:
    store = _store()
    status = await DelayCollector(StubSource({"7": 5, "8": -2}), store).run()

    assert status.outcome == "success"
    assert status.delayed_trains == 2
    assert await store.read() == {"7": 5, "8": -2}


async def test_unavailable_source_keeps_previous_snapshot() -> None:
    store = _store()
    await store.replace({"7": 5})
    status = await DelayCollector(StubSource(None), store).run()

    assert status.outcome == "source_unavailable"
    assert await store.read() == {"7": 5}


async def test_unexpected_error_is_reported_not_raised() -> None:
    collector = DelayCollector(StubSource(RuntimeError("boom")), _store())
    status = await collector.run()

    assert status.outcome == "error"
    assert "boom" in (status.error or "")
    assert collector.last_run is status
