"""Store episode render milestones."""

import sqlalchemy as sa
from alembic import context, op

revision = "003_render_progress"
down_revision = "002_script_draft_runs"


def upgrade() -> None:
    # A fresh installation already gets this column from the initial metadata migration.
    if not context.is_offline_mode():
        columns = sa.inspect(op.get_bind()).get_columns("episodes")
        if any(column["name"] == "render_progress" for column in columns):
            return
    op.add_column(
        "episodes",
        sa.Column("render_progress", sa.JSON()),
        if_not_exists=context.is_offline_mode() and op.get_context().dialect.name == "postgresql",
    )


def downgrade() -> None:
    op.drop_column("episodes", "render_progress")
