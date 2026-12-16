"""Minimal, strictly typed GeoJSON models (RFC 7946) used on the wire."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from railtwin_core.contracts._base import WireModel

Position = tuple[float, float]


class Point(WireModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["Point"] = "Point"
    coordinates: Position


class LineString(WireModel):
    model_config = ConfigDict(frozen=True)

    type: Literal["LineString"] = "LineString"
    coordinates: list[Position] = Field(..., min_length=2)


class Feature[GeometryT: (Point, LineString), PropertiesT: BaseModel](WireModel):
    type: Literal["Feature"] = "Feature"
    id: int | str | None = None
    geometry: GeometryT
    properties: PropertiesT


class FeatureCollection[FeatureT: BaseModel](WireModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[FeatureT] = Field(default_factory=list)
