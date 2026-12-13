"""Periodic job runs for the in-process scheduler (single-process mode without Celery beat).

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "012_scheduled_job_runs"
down_revision = "011_users_workspaces"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    if context.is_offline_mode():
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if _has_table("scheduled_job_runs"):
        return
    op.create_table(
        "scheduled_job_runs",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="idle"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("scheduled_job_runs")
