"""The reference-data snapshot: PostgreSQL rows projected into Redis.

The worker's :class:`RedisReferenceDataLoader` writes a complete snapshot into
a fresh slot and switches readers to it atomically; every process reads it
through :class:`RedisReferenceReader`. See ``ARCHITECTURE.md``.
"""

from app.repositories.reference_snapshot.keys import (
    DEFAULT_NAMESPACE,
    LOADING_SLOT_TTL_SECONDS,
    RETIRED_SLOT_TTL_SECONDS,
    SCHEMA_VERSION,
    ReferenceDataKeys,
)
from app.repositories.reference_snapshot.loader import RedisReferenceDataLoader
from app.repositories.reference_snapshot.payloads import (
    schedule_payloads_to_domain,
    train_payload_to_domain,
)
from app.repositories.reference_snapshot.reader import RedisReferenceReader

__all__ = [
    "DEFAULT_NAMESPACE",
    "LOADING_SLOT_TTL_SECONDS",
    "RETIRED_SLOT_TTL_SECONDS",
    "SCHEMA_VERSION",
    "RedisReferenceDataLoader",
    "RedisReferenceReader",
    "ReferenceDataKeys",
    "schedule_payloads_to_domain",
    "train_payload_to_domain",
]
