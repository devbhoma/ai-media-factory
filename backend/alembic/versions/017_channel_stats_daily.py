"""Daily channel totals (subscribers, views, videos) for the weekly growth report.

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "017_channel_stats_daily"
down_revision = "016_video_templates"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    if context.is_offline_mode():
        return False
    return name in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if _has_table("channel_stats_daily"):
        return
    op.create_table(
        "channel_stats_daily",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("channels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("subscribers", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("views", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("videos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("channel_id", "day", name="uq_channel_stats_day"),
    )
    op.create_index("ix_channel_stats_daily_channel_id", "channel_stats_daily", ["channel_id"])


def downgrade() -> None:
    if _has_table("channel_stats_daily"):
        op.drop_index("ix_channel_stats_daily_channel_id", table_name="channel_stats_daily")
        op.drop_table("channel_stats_daily")
