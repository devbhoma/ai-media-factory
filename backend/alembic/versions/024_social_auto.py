"""Posting to Facebook and Instagram by itself: the switch, on the connected account. Additive only."""

import sqlalchemy as sa
from alembic import context, op

revision = "024_social_auto"
down_revision = "023_social_posts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode() and "auto" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("social_accounts")}:
        return
    op.add_column("social_accounts", sa.Column("auto", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("social_accounts", "auto")
