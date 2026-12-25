"""Which AI (cloud or this Mac) does each text task, per channel; empty = cloud only.

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "020_channel_ai_routes"
down_revision = "019_series_image_provider"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return column in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_column("channels", "ai_routes"):
        op.add_column("channels", sa.Column("ai_routes", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("channels", "ai_routes")
