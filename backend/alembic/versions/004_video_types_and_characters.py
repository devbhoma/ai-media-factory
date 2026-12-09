"""Add video_type, render_config, characters, and scene_renders tables."""

import sqlalchemy as sa
from alembic import context, op

revision = "004_video_types_and_characters"
down_revision = "003_render_progress"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return any(col["name"] == column for col in sa.inspect(op.get_bind()).get_columns(table))


def _has_table(table: str) -> bool:
    if context.is_offline_mode():
        return False
    return sa.inspect(op.get_bind()).has_table(table)


def upgrade() -> None:
    if not _has_column("channels", "default_video_type"):
        op.add_column("channels", sa.Column("default_video_type", sa.String(32), server_default="2d_animated", nullable=False))
    if not _has_column("channels", "render_config"):
        op.add_column("channels", sa.Column("render_config", sa.JSON(), nullable=True))
    if not _has_column("scripts", "video_type"):
        op.add_column("scripts", sa.Column("video_type", sa.String(32), server_default="2d_animated", nullable=False))
    if not _has_column("scripts", "render_config"):
        op.add_column("scripts", sa.Column("render_config", sa.JSON(), nullable=True))
    if not _has_column("episodes", "video_type"):
        op.add_column("episodes", sa.Column("video_type", sa.String(32), server_default="2d_animated", nullable=False))
    if not _has_column("episodes", "render_config"):
        op.add_column("episodes", sa.Column("render_config", sa.JSON(), nullable=True))

    if not _has_table("characters"):
        op.create_table(
            "characters",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("channel_id", sa.Uuid(as_uuid=True), sa.ForeignKey("channels.id", ondelete="CASCADE"), index=True),
            sa.Column("slug", sa.String(64), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("rig_type", sa.String(32), server_default="stick_bean", nullable=False),
            sa.Column("palette", sa.JSON(), nullable=True),
            sa.Column("voice_id", sa.String(64), nullable=True),
            sa.Column("appearance_prompt", sa.Text(), server_default="", nullable=False),
            sa.Column("reference_sheet_path", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("channel_id", "slug", name="uq_character_channel_slug"),
        )

    if not _has_table("scene_renders"):
        op.create_table(
            "scene_renders",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("episode_id", sa.Uuid(as_uuid=True), sa.ForeignKey("episodes.id", ondelete="CASCADE"), index=True),
            sa.Column("scene_index", sa.Integer(), nullable=False),
            sa.Column("engine", sa.String(32), nullable=False),
            sa.Column("status", sa.String(24), server_default="pending", nullable=False),
            sa.Column("clip_path", sa.Text(), nullable=True),
            sa.Column("cost_usd", sa.Float(), server_default="0", nullable=False),
            sa.Column("qc_passed", sa.Boolean(), nullable=True),
            sa.Column("qc_notes", sa.Text(), nullable=True),
            sa.Column("attempts", sa.Integer(), server_default="1", nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("episode_id", "scene_index", name="uq_scene_render_episode_index"),
        )


def downgrade() -> None:
    op.drop_table("scene_renders")
    op.drop_table("characters")
    op.drop_column("episodes", "render_config")
    op.drop_column("episodes", "video_type")
    op.drop_column("scripts", "render_config")
    op.drop_column("scripts", "video_type")
    op.drop_column("channels", "render_config")
    op.drop_column("channels", "default_video_type")
