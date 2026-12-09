"""Add video_type and render_config to script_draft_runs so video type is chosen before scripting."""

import sqlalchemy as sa
from alembic import context, op

revision = "005_draft_run_video_config"
down_revision = "004_video_types_and_characters"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return any(col["name"] == column for col in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("script_draft_runs", "video_type"):
        op.add_column("script_draft_runs", sa.Column("video_type", sa.String(32), nullable=True))
    if not _has_column("script_draft_runs", "render_config"):
        op.add_column("script_draft_runs", sa.Column("render_config", sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has_column("script_draft_runs", "render_config"):
        op.drop_column("script_draft_runs", "render_config")
    if _has_column("script_draft_runs", "video_type"):
        op.drop_column("script_draft_runs", "video_type")
