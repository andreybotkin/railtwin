"""Live operational state contracts produced by ``raildatacollector``."""

from __future__ import annotations

from pydantic import ConfigDict, Field

from railtwin_core.contracts._base import WireModel


class LiveStopUpdate(WireModel):
    """Per-stop live state from SRT TTS (``viewSubTrain``)."""

    model_config = ConfigDict(frozen=True)

    station_code: str
    platform: str | None = None
    gate: str | None = None
    delay_minutes: int | None = None
    departed: bool = False
    at_station: bool = False


class LiveTrainState(WireModel):
    """Live running and operational notice state for one train."""

    model_config = ConfigDict(frozen=True)

    train_number: str
    runhash: str | None = None
    delay_minutes: int = 0
    cancelled: bool = False
    diverted: bool = False
    at_station: bool = False
    current_stop_code: str | None = None
    next_stop_code: str | None = None
    next_stop_delay_minutes: int | None = None
    train_sub_type_id: int | None = None
    subtype_en: str | None = None
    subtype_th: str | None = None
    delay_cause_en: str | None = None
    delay_cause_th: str | None = None
    effective_origin_en: str | None = None
    effective_origin_th: str | None = None
    effective_destination_en: str | None = None
    effective_destination_th: str | None = None
    stops: list[LiveStopUpdate] = Field(default_factory=list)


class LiveTtsSnapshot(WireModel):
    """Full snapshot written to Redis by ``raildatacollector``."""

    model_config = ConfigDict(frozen=True)

    collected_at_ms: int
    trains: dict[str, LiveTrainState] = Field(default_factory=dict)
    cancelled_trains: list[str] = Field(default_factory=list)
