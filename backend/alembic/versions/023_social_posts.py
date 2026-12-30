"""Facebook and Instagram: the connected account and the posted videos. Additive only."""

import sqlalchemy as sa
from alembic import context, op

revision = "023_social_posts"
down_revision = "022_production_slots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode() and "social_posts" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "social_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("user_token", sa.Text(), nullable=False),
        sa.Column("page_id", sa.String(64), nullable=True),
        sa.Column("page_name", sa.Text(), nullable=True),
        sa.Column("page_token", sa.Text(), nullable=True),
        sa.Column("instagram_id", sa.String(64), nullable=True),
        sa.Column("instagram_name", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "social_posts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("episode_id", sa.Uuid(), sa.ForeignKey("episodes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("channels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("platform", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("caption", sa.Text(), nullable=False),
        sa.Column("upload_id", sa.String(64), nullable=True),
        sa.Column("account_id", sa.String(64), nullable=True),
        sa.Column("publishing", sa.Boolean(), nullable=False),
        sa.Column("remote_id", sa.String(64), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("episode_id", "platform", name="uq_social_post"),
    )
    op.create_index("ix_social_posts_episode_id", "social_posts", ["episode_id"])
    op.create_index("ix_social_posts_channel_id", "social_posts", ["channel_id"])


def downgrade() -> None:
    op.drop_table("social_posts")
    op.drop_table("social_accounts")
