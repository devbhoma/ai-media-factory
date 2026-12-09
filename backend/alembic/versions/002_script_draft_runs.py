"""Store progress for script drafts."""

import sqlalchemy as sa
from alembic import op

revision = "002_script_draft_runs"
down_revision = "001_initial"


def upgrade() -> None:
    # The initial revision uses the current model metadata on a fresh database.
    op.create_table(
        "script_draft_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("channels.id", ondelete="CASCADE"), nullable=False),
        sa.Column("topic_id", sa.Uuid(), sa.ForeignKey("topic_ideas.id", ondelete="CASCADE"), nullable=False),
        sa.Column("script_id", sa.Uuid(), sa.ForeignKey("scripts.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("phase", sa.String(24), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        if_not_exists=True,
    )
    active = sa.text("status IN ('queued', 'running')")
    op.create_index(
        "uq_active_script_draft", "script_draft_runs", ["topic_id"], unique=True,
        postgresql_where=active, sqlite_where=active, if_not_exists=True,
    )
    op.create_index("ix_script_draft_runs_topic_created", "script_draft_runs", ["topic_id", "created_at"], if_not_exists=True)
    op.create_index("ix_script_draft_runs_channel_id", "script_draft_runs", ["channel_id"], if_not_exists=True)


def downgrade() -> None:
    op.drop_table("script_draft_runs")
