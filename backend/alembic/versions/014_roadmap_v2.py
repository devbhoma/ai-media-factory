"""Roadmap v2: cast sprite sets, meaning vectors for topics and stories, story shapes.

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "014_roadmap_v2"
down_revision = "013_series_and_cast"
branch_labels = None
depends_on = None

COLUMNS = (
    ("characters", "sprite_set"),
    ("stories", "embedding"),
    ("stories", "shape"),
    ("topic_ideas", "embedding"),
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
