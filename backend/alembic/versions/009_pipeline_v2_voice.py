"""Enhanced pipeline flag, scene cache hashes, and character voice profiles.

Additive only: existing channels stay on the classic pipeline ("v1").
"""

import sqlalchemy as sa
from alembic import context, op

revision = "009_pipeline_v2_voice"
down_revision = "008_analytics_automation"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return any(col["name"] == column for col in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_column("channels", "pipeline_version"):
        op.add_column("channels", sa.Column("pipeline_version", sa.String(8), nullable=False, server_default="v1"))
    if not _has_column("scene_renders", "input_hash"):
        op.add_column("scene_renders", sa.Column("input_hash", sa.String(64), nullable=True))
    if not _has_column("characters", "voice_profile"):
        op.add_column("characters", sa.Column("voice_profile", sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has_column("characters", "voice_profile"):
        op.drop_column("characters", "voice_profile")
    if _has_column("scene_renders", "input_hash"):
        op.drop_column("scene_renders", "input_hash")
    if _has_column("channels", "pipeline_version"):
        op.drop_column("channels", "pipeline_version")
