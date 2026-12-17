"""Durable TTS formation catalogue, independent of timetable replacements."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "013_train_formations"
down_revision: str | None = "012_drop_train_positions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "train_formations",
        sa.Column("train_number", sa.String(32), primary_key=True),
        sa.Column("consist", JSONB, nullable=False),
        sa.Column("source_data", JSONB, nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    op.drop_table("train_formations")
