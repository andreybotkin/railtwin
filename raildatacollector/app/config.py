"""Collector configuration (environment variables, case-insensitive)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path  # noqa: TC003 - Pydantic resolves the field at runtime

from pydantic import Field, SecretStr

from railtwin_core.settings import ServiceSettings


class Settings(ServiceSettings):
    service_name: str = "raildatacollector"

    tts_server_url: str = "https://ttsview.railway.co.th:5000"
    tts_consist_dir: Path | None = None
    tts_consist_token: SecretStr | None = None
    tts_api_token: SecretStr | None = None
    tts_fetch_subtrain_details: bool = True
    tts_subtrain_concurrency: int = Field(8, ge=1, le=20)
    tts_origin: str = "https://ttsview.railway.co.th"
    # The TTS endpoint now serves a complete GlobalSign chain (verified
    # 2026-12-14). Turn this off only as a stopgap if the chain breaks again:
    # unverified, a man in the middle could feed fake delays into the twin.
    tts_verify_tls: bool = True
    tts_connect_timeout_seconds: float = Field(15.0, gt=0)
    tts_response_timeout_seconds: float = Field(40.0, gt=0)

    delays_update_interval_seconds: int = Field(300, ge=30)

    @property
    def effective_consist_token(self) -> SecretStr | None:
        return self.tts_consist_token or self.tts_api_token


@lru_cache
def get_settings() -> Settings:
    return Settings()
