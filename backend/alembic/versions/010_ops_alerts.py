"""Operator alerts (expired YouTube login, quota, budget, stuck work).

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "010_ops_alerts"
down_revision = "009_pipeline_v2_voice"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    if context.is_offline_mode():
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("system_alerts"):
        return
    op.create_table(
        "system_alerts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("channels.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(48), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="warning"),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_system_alerts_channel_id", "system_alerts", ["channel_id"])
    op.create_index("ix_system_alerts_kind", "system_alerts", ["kind"])
    op.create_index("ix_system_alerts_resolved_at", "system_alerts", ["resolved_at"])


def downgrade() -> None:
    if _has_table("system_alerts"):
        op.drop_table("system_alerts")
