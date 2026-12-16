"""Drop the legacy ``train_positions`` table.

Live positions are computed by the simulation worker and published to Redis as
trajectories; nothing has read or written ``train_positions`` since the
read-model refactor, so the table only carried dead weight and a GIST index.

Revision ID: 012_drop_train_positions
Revises: 011_physics_profiles
"""

from collections.abc import Sequence

import sqlalchemy as sa
from geoalchemy2 import Geometry

from alembic import op

revision: str = "012_drop_train_positions"
down_revision: str | None = "011_physics_profiles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS train_positions CASCADE")


def downgrade() -> None:
    op.create_table(
        "train_positions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "train_id",
            sa.Integer(),
            sa.ForeignKey("trains.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "location",
            Geometry("POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("speed", sa.Numeric(6, 2)),
        sa.Column("heading", sa.Numeric(5, 2)),
        sa.Column(
            "status", sa.String(20), nullable=False, server_default="moving"
        ),
        sa.Column("delay_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
            index=True,
        ),
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_train_positions_location "
        "ON train_positions USING gist (location)"
    )
