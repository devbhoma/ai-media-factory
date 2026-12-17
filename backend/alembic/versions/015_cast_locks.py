"""Series cast S1: name variants and locked voices per cast member.

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "015_cast_locks"
down_revision = "014_roadmap_v2"
branch_labels = None
depends_on = None

COLUMNS = (
    ("characters", "name_variants"),
    ("characters", "voice_locks"),
)


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    for table, column in COLUMNS:
        if not _has_column(table, column):
            op.add_column(table, sa.Column(column, sa.JSON(), nullable=True))


def downgrade() -> None:
    for table, column in reversed(COLUMNS):
        if _has_column(table, column):
            op.drop_column(table, column)
