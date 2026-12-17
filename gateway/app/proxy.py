"""Read-only reverse proxy to the simulation query API.

Only an explicit allowlist of public resources is forwarded; internal
endpoints such as ``/movement-plans`` diagnostics are never reachable from
the internet even though the simulation API serves them.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import httpx2
from fastapi import HTTPException, Request, Response, status

from railtwin_core.observability import get_logger
from railtwin_core.observability.http import REQUEST_ID_HEADER

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = get_logger(__name__)

PUBLIC_RESOURCES = re.compile(
    r"^(stations|routes|trains|schedules|timetables|network)(/[\w\-./]*)?$"
)
_FORWARDED_REQUEST_HEADERS = frozenset(
    {"accept", "accept-language", "if-none-match", "if-modified-since"}
)
_HOP_BY_HOP_RESPONSE_HEADERS = frozenset(
    {
        "connection",
        "content-encoding",
        "content-length",
        "transfer-encoding",
        "server",
        "date",
    }
)


def validate_public_path(path: str) -> None:
    """Reject anything outside the allowlist, including traversal attempts."""
    if ".." in path or "//" in path or not PUBLIC_RESOURCES.fullmatch(path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


def _forward_headers(
    headers: Mapping[str, str], request_id: str | None
) -> dict[str, str]:
    forwarded = {
        k: v for k, v in headers.items() if k.lower() in _FORWARDED_REQUEST_HEADERS
    }
    if request_id:
        forwarded[REQUEST_ID_HEADER] = request_id
    return forwarded


async def proxy_get(
    client: httpx2.AsyncClient, path: str, request: Request
) -> Response:
    validate_public_path(path)
    try:
        upstream = await client.get(
            f"/api/v1/{path}",
            params=request.query_params,
            headers=_forward_headers(
                request.headers, request.headers.get(REQUEST_ID_HEADER)
            ),
        )
    except httpx2.TimeoutException:
        logger.warning("upstream_timeout", path=path)
        raise HTTPException(
            status.HTTP_504_GATEWAY_TIMEOUT, "Upstream timeout"
        ) from None
    except httpx2.TransportError as exc:
        logger.warning("upstream_unavailable", path=path, error=repr(exc))
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Upstream unavailable"
        ) from None

    headers = {
        k: v
        for k, v in upstream.headers.items()
        if k.lower() not in _HOP_BY_HOP_RESPONSE_HEADERS
    }
    return Response(
        content=upstream.content, status_code=upstream.status_code, headers=headers
    )
