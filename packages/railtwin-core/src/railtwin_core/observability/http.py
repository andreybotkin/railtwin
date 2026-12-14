"""ASGI observability: request ids, structured access logs, Prometheus metrics.

``install_observability(app)`` wires everything into a FastAPI application:

* every request gets an ``X-Request-ID`` (propagated if the caller sent one)
  that is bound to the structlog context and echoed in the response;
* one structured access-log line per request (probe endpoints excluded);
* ``http_requests_total`` and ``http_request_duration_seconds`` labelled by the
  matched *route template* to keep metric cardinality bounded;
* ``GET /metrics`` in the Prometheus text format.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import TYPE_CHECKING

import structlog
from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "x-request-id"
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_QUIET_PATHS = frozenset({"/health", "/ready", "/metrics"})

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "HTTP requests by method, route template and status code.",
    ["method", "route", "status"],
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency by method and route template.",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

access_logger = structlog.get_logger("http.access")


class ObservabilityMiddleware:
    """Pure ASGI middleware (no ``BaseHTTPMiddleware`` overhead)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        request_id = _incoming_request_id(scope) or uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        status_code = 500
        started = time.perf_counter()

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.encode(), request_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            if scope["type"] == "http":
                self._record(scope, status_code, time.perf_counter() - started)
            structlog.contextvars.clear_contextvars()

    @staticmethod
    def _record(scope: Scope, status_code: int, elapsed: float) -> None:
        template = route_template(scope)
        method = scope["method"]
        HTTP_REQUESTS.labels(method, template, str(status_code)).inc()
        HTTP_LATENCY.labels(method, template).observe(elapsed)
        if scope["path"] in _QUIET_PATHS:
            return
        access_logger.info(
            "http_request",
            method=method,
            path=scope["path"],
            route=template,
            status=status_code,
            duration_ms=round(elapsed * 1000, 2),
        )


def route_template(scope: Scope) -> str:
    """Return the matched route as a template, e.g. ``/api/v1/trains/{train_id}``.

    The template is rebuilt from the concrete path and its path parameters
    instead of ``scope["route"].path``: routers included with a prefix only
    know their path *relative* to that prefix. Unmatched requests share one
    label so scanners cannot blow up metric cardinality.
    """
    if scope.get("route") is None:
        return "unmatched"
    template: str = scope["path"]
    params: dict[str, object] = scope.get("path_params") or {}
    # Longest values first, so a value never replaces part of a longer one.
    for name, value in sorted(params.items(), key=lambda item: -len(str(item[1]))):
        pattern = rf"(?<=/){re.escape(str(value))}(?=/|$)"
        template = re.sub(pattern, "{" + name + "}", template, count=1)
    return template


def _incoming_request_id(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == REQUEST_ID_HEADER.encode():
            candidate: str = value.decode("latin-1")
            return candidate if _SAFE_REQUEST_ID.match(candidate) else None
    return None


def install_observability(app: FastAPI) -> None:
    """Add the observability middleware and the ``/metrics`` endpoint."""
    app.add_middleware(ObservabilityMiddleware)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
