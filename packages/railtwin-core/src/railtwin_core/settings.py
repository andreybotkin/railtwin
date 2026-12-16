"""Settings building blocks shared by every service."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "test", "staging", "production"]
LogFormat = Literal["json", "console"]


def parse_list(value: Any) -> list[str]:
    """Accept a JSON array or a comma-separated string from the environment."""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            decoded = json.loads(stripped)
            return [str(item).strip() for item in decoded if str(item).strip()]
        return [item.strip() for item in stripped.split(",") if item.strip()]
    return [str(item) for item in value]


class ServiceSettings(BaseSettings):
    """Fields every RailTwin service understands.

    Values come from environment variables (case-insensitive) and, in local
    development, from a ``.env`` file in the working directory.
    """

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    service_name: str = "railtwin"
    environment: Environment = "development"
    log_level: str = "INFO"
    log_format: LogFormat = "json"
    redis_url: str = "redis://localhost:6379/0"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


CorsOrigins = Annotated[list[str], NoDecode]


class CorsSettingsMixin(BaseSettings):
    """Adds a ``CORS_ORIGINS`` list parsed from JSON or CSV."""

    cors_origins: CorsOrigins = ["http://localhost:3000"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: Any) -> list[str]:
        return parse_list(value)
