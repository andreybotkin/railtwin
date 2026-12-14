"""Collector configuration (environment variables, case-insensitive)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field

from railtwin_core.settings import ServiceSettings


class Settings(ServiceSettings):
    service_name: str = "raildatacollector"

    tts_server_url: str = "https://ttsview.railway.co.th:5000"
    tts_origin: str = "https://ttsview.railway.co.th"
    # The public TTS endpoint serves an incomplete certificate chain, so TLS
    # verification is disabled by default. The service only *reads* public
    # data from it; flip this on as soon as the upstream chain is fixed.
    tts_verify_tls: bool = False
    tts_connect_timeout_seconds: float = Field(15.0, gt=0)
    tts_response_timeout_seconds: float = Field(40.0, gt=0)

    delays_update_interval_seconds: int = Field(300, ge=30)


@lru_cache
def get_settings() -> Settings:
    return Settings()
