"""Performance rollups, automation runs, and channel automation settings."""

import sqlalchemy as sa
from alembic import context, op

revision = "008_analytics_automation"
down_revision = "007_categories_templates"
branch_labels = None
depends_on = None

SCHEDULED = sa.text("trigger = 'scheduled'")


def _has_table(table: str) -> bool:
    return False if context.is_offline_mode() else sa.inspect(op.get_bind()).has_table(table)


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return any(col["name"] == column for col in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("channels", "automation"):
        op.add_column("channels", sa.Column("automation", sa.JSON(), nullable=True))
    if not _has_table("performance_rollups"):
        op.create_table(
            "performance_rollups",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("channel_id", sa.Uuid(as_uuid=True), sa.ForeignKey("channels.id", ondelete="CASCADE"), index=True),
            sa.Column("dimension", sa.String(40), nullable=False),
            sa.Column("key", sa.String(400), nullable=False),
            sa.Column("label", sa.String(300), nullable=False, server_default=""),
            sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("metrics", sa.JSON(), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("channel_id", "dimension", "key", name="uq_rollup_dimension_key"),
        )
    if not _has_table("automation_runs"):
        op.create_table(
            "automation_runs",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("channel_id", sa.Uuid(as_uuid=True), sa.ForeignKey("channels.id", ondelete="CASCADE"), index=True),
            sa.Column("trigger", sa.String(16), nullable=False, server_default="manual"),
            sa.Column("run_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
            sa.Column("summary", sa.JSON(), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index(
            "uq_scheduled_automation_day", "automation_runs", ["channel_id", "run_date"], unique=True,
            postgresql_where=SCHEDULED, sqlite_where=SCHEDULED,
        )


def downgrade() -> None:
    op.drop_index("uq_scheduled_automation_day", table_name="automation_runs")
    op.drop_table("automation_runs")
    op.drop_table("performance_rollups")
    op.drop_column("channels", "automation")
