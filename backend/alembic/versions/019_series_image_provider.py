"""A show's own picture source (local, Gemini...); empty = the channel's setting.

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "019_series_image_provider"
down_revision = "018_series_schedule"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return column in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if not _has_column("series", "image_provider"):
        op.add_column("series", sa.Column("image_provider", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("series", "image_provider")
