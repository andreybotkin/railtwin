from fastapi.testclient import TestClient

from app.rate_limit import TokenBucketLimiter


def test_bucket_allows_burst_then_reports_retry_after() -> None:
    limiter = TokenBucketLimiter(per_minute=60, burst=2)

    assert limiter.acquire("ip", now=0.0) == 0
    assert limiter.acquire("ip", now=0.0) == 0
    assert limiter.acquire("ip", now=0.0) == 1.0  # one token per second
    assert limiter.acquire("ip", now=1.0) == 0


def test_client_table_is_bounded() -> None:
    limiter = TokenBucketLimiter(per_minute=60, burst=1, max_clients=2)
    for key in ("a", "b", "c"):
        limiter.acquire(key, now=0.0)

    # "a" was evicted, so it starts with a full bucket again.
    assert limiter.acquire("a", now=0.0) == 0


def test_middleware_returns_429_and_exempts_probes(client: TestClient) -> None:
    limiter = client.app.state.gateway  # ensure lifespan ran
    assert limiter is not None
    statuses = [client.get("/api/v1/stations").status_code for _ in range(150)]

    assert 429 in statuses
    rejected = client.get("/api/v1/stations")
    assert rejected.headers["retry-after"].isdigit()
    assert client.get("/health").status_code == 200
