"""Gateway configuration (environment variables, case-insensitive)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field

from railtwin_core.settings import CorsSettingsMixin, ServiceSettings


class Settings(ServiceSettings, CorsSettingsMixin):
    service_name: str = "gateway"

    simulation_url: str = "http://simulation:8000"
    upstream_timeout_seconds: float = Field(10.0, gt=0)

    # Live trajectories: the broadcaster refreshes on every pub/sub
    # notification and, as a safety net, at least this often.
    trajectory_refresh_interval_seconds: float = Field(10.0, gt=0)
    ws_keepalive_interval_seconds: float = Field(30.0, gt=0)
    ws_max_connections: int = Field(2_000, ge=1)
    # Per client IP (``--proxy-headers`` behind the ingress): one browser tab
    # holds one session, so a few dozen covers a shared NAT.
    ws_max_connections_per_client: int = Field(20, ge=1)
    # Viewport changes are coalesced into at most one snapshot this often.
    ws_min_snapshot_interval_seconds: float = Field(0.5, ge=0)
    # A client that cannot take a frame this fast is disconnected (1013).
    ws_send_timeout_seconds: float = Field(10.0, gt=0)

    # Viewport filtering pads the client bbox so trains entering the screen
    # are already known when they appear.
    viewport_buffer_ratio: float = Field(0.1, ge=0)
    viewport_min_buffer_degrees: float = Field(0.05, ge=0)

    gzip_minimum_size: int = Field(1_024, ge=0)

    # Per-client token bucket for REST requests (WebSockets are exempt).
    rate_limit_per_minute: int = Field(120, ge=1)
    rate_limit_burst: int = Field(60, ge=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
