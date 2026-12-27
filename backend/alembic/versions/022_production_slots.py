"""Videos made by schedule: which idea is being made for which publish time. Additive only."""

import sqlalchemy as sa
from alembic import context, op

revision = "022_production_slots"
down_revision = "021_control_room"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode() and "production_slots" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "production_slots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("channels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("series_id", sa.Uuid(), sa.ForeignKey("series.id", ondelete="CASCADE"), nullable=False),
        sa.Column("format", sa.String(8), nullable=False),
        sa.Column("publish_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("topic_id", sa.Uuid(), sa.ForeignKey("topic_ideas.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("tries", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("series_id", "format", "publish_at", name="uq_production_slot"),
        sa.UniqueConstraint("topic_id", name="uq_production_slot_topic"),
    )
    op.create_index("ix_production_slots_channel_id", "production_slots", ["channel_id"])


def downgrade() -> None:
    op.drop_table("production_slots")
