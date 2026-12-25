"""A show's own publishing schedule (days of the week and times, IST).

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "018_series_schedule"
down_revision = "017_channel_stats_daily"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return column in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_column("series", "schedule"):
        op.add_column("series", sa.Column("schedule", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("series", "schedule")
