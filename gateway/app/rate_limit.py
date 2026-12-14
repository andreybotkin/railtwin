"""Per-client token-bucket rate limiting as pure ASGI middleware.

The limit is enforced per gateway replica (state is in memory), so the
effective cluster-wide limit is the per-replica limit times the replica
count. Clients are identified by ``scope["client"]``,
which uvicorn rewrites from ``X-Forwarded-For`` when started with
``--proxy-headers`` behind the trusted ingress.
"""

from __future__ import annotations

import json
import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from prometheus_client import Counter

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

REJECTED = Counter("gateway_rate_limited_total", "Requests rejected with HTTP 429.")


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated_at: float


class TokenBucketLimiter:
    """Classic token bucket with a bounded, LRU-evicted client table."""

    def __init__(
        self, *, per_minute: int, burst: int, max_clients: int = 50_000
    ) -> None:
        self.rate = per_minute / 60.0
        self.burst = float(burst)
        self.max_clients = max_clients
        self._buckets: OrderedDict[str, _Bucket] = OrderedDict()

    def acquire(self, key: str, now: float | None = None) -> float:
        """Take a token; return 0 if allowed, else the seconds until one is free."""
        now = time.monotonic() if now is None else now
        bucket = self._buckets.pop(key, None) or _Bucket(self.burst, now)
        bucket.tokens = min(
            self.burst, bucket.tokens + (now - bucket.updated_at) * self.rate
        )
        bucket.updated_at = now
        self._buckets[key] = bucket
        if len(self._buckets) > self.max_clients:
            self._buckets.popitem(last=False)
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return 0.0
        return (1 - bucket.tokens) / self.rate


class RateLimitMiddleware:
    EXEMPT_PATHS = frozenset({"/health", "/ready", "/metrics"})

    def __init__(self, app: ASGIApp, *, limiter: TokenBucketLimiter) -> None:
        self.app = app
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in self.EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        retry_after = self.limiter.acquire(client[0] if client else "unknown")
        if retry_after == 0:
            await self.app(scope, receive, send)
            return

        REJECTED.inc()
        body = json.dumps({"detail": "Too many requests"}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"retry-after", str(math.ceil(retry_after)).encode()),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
