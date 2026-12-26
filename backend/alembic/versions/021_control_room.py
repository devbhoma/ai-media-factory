"""Control room: one list of background work, worker state, an action log, and long-video schedules.

Additive only (docs/control-room-plan.md).
"""

import sqlalchemy as sa
from alembic import context, op

revision = "021_control_room"
down_revision = "020_channel_ai_routes"
branch_labels = None
depends_on = None

COLUMNS = (
    ("series", sa.Column("long_schedule", sa.JSON(), nullable=True)),
    ("series", sa.Column("automation", sa.JSON(), nullable=True)),
    ("scheduled_job_runs", sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false())),
    ("oauth_credentials", sa.Column("signed_in_at", sa.DateTime(timezone=True), nullable=True)),
)
OPEN = "status IN ('waiting', 'running', 'paused')"


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return column in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _missing(table: str) -> bool:
    return context.is_offline_mode() or table not in sa.inspect(op.get_bind()).get_table_names()


def _when(name: str, nullable: bool = True, **kwargs) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, **kwargs)


def upgrade() -> None:
    for table, column in COLUMNS:
        if not _has_column(table, column.name):
            op.add_column(table, column)
    if _missing("work_tasks"):
        op.create_table(
            "work_tasks",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("kind", sa.String(24), nullable=False),
            sa.Column("lane", sa.String(16), nullable=False),
            sa.Column("subject", sa.String(120), nullable=False),
            sa.Column("ref_id", sa.String(80), nullable=False),
            sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("channels.id", ondelete="CASCADE"), nullable=True),
            sa.Column("series_id", sa.Uuid(), nullable=True),
            sa.Column("title", sa.Text(), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("priority", sa.Integer(), nullable=False),
            sa.Column("attempt", sa.Integer(), nullable=False),
            sa.Column("auto_retries", sa.Integer(), nullable=False),
            sa.Column("crashes", sa.Integer(), nullable=False),
            sa.Column("not_before", sa.DateTime(timezone=True), nullable=True),
            sa.Column("progress", sa.JSON(), nullable=False),
            sa.Column("history", sa.JSON(), nullable=False),
            sa.Column("request", sa.String(16), nullable=True),
            sa.Column("worker", sa.String(80), nullable=True),
            sa.Column("error", sa.Text(), nullable=False),
            sa.Column("log", sa.Text(), nullable=False),
            _when("heartbeat_at"), _when("queued_at", False), _when("started_at"), _when("finished_at"),
            _when("created_at", False), _when("updated_at", False),
        )
        op.create_index("ix_work_tasks_channel_id", "work_tasks", ["channel_id"])
        op.create_index("ix_work_tasks_lane_status", "work_tasks", ["lane", "status"])
        op.create_index("uq_open_work_task", "work_tasks", ["subject"], unique=True,
                        postgresql_where=sa.text(OPEN), sqlite_where=sa.text(OPEN))
    if _missing("work_controls"):
        op.create_table(
            "work_controls",
            sa.Column("name", sa.String(40), primary_key=True),
            sa.Column("wanted", sa.String(16), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("mode", sa.String(16), nullable=False),
            sa.Column("worker", sa.String(80), nullable=True),
            sa.Column("pid", sa.Integer(), nullable=True),
            sa.Column("code_stamp", sa.String(40), nullable=False),
            sa.Column("detail", sa.Text(), nullable=False),
            _when("heartbeat_at"), _when("started_at"), _when("updated_at", False),
        )
    if _missing("work_actions"):
        op.create_table(
            "work_actions",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("user_id", sa.Uuid(), nullable=True),
            sa.Column("user_name", sa.String(200), nullable=False),
            sa.Column("action", sa.String(40), nullable=False),
            sa.Column("target", sa.String(300), nullable=False),
            sa.Column("detail", sa.Text(), nullable=False),
            _when("created_at", False),
        )
        op.create_index("ix_work_actions_created_at", "work_actions", ["created_at"])
    if _missing("realtime_outbox"):
        op.create_table(
            "realtime_outbox",
            sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
            sa.Column("event", sa.JSON(), nullable=False),
            _when("created_at", False),
        )


def downgrade() -> None:
    for table in ("realtime_outbox", "work_actions", "work_controls", "work_tasks"):
        op.drop_table(table)
    for table, column in reversed(COLUMNS):
        op.drop_column(table, column.name)
