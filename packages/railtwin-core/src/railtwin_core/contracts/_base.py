"""Base class of every model that crosses a process boundary."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class WireModel(BaseModel):
    """A wire contract.

    A field with a default is still always present in serialized output, so
    ``json_schema_serialization_defaults_required`` marks it required in
    response schemas: clients generated from the OpenAPI documents (the
    frontend's TypeScript types) then see it as non-optional, which is what
    they actually receive.
    """

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)
