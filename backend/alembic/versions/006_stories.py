"""Stories between topics and scripts; one active script draft per topic or story scope."""

import sqlalchemy as sa
from alembic import context, op

revision = "006_stories"
down_revision = "005_draft_run_video_config"
branch_labels = None
depends_on = None

ACTIVE = sa.text("status IN ('queued', 'running')")


def _inspector():
    return sa.inspect(op.get_bind())


def _has_table(table: str) -> bool:
    return False if context.is_offline_mode() else _inspector().has_table(table)


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return any(col["name"] == column for col in _inspector().get_columns(table))


def _has_index(table: str, name: str) -> bool:
    if context.is_offline_mode():
        return False
    return any(index["name"] == name for index in _inspector().get_indexes(table))


def upgrade() -> None:
    if not _has_table("story_generation_runs"):
        op.create_table(
            "story_generation_runs",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("channel_id", sa.Uuid(as_uuid=True), sa.ForeignKey("channels.id", ondelete="CASCADE"), index=True),
            sa.Column("topic_id", sa.Uuid(as_uuid=True), sa.ForeignKey("topic_ideas.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
            sa.Column("trigger", sa.String(16), nullable=False, server_default="manual"),
            sa.Column("requested", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("skipped_duplicates", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("guidance", sa.Text(), nullable=False, server_default=""),
            sa.Column("idempotency_key", sa.String(80), nullable=True),
            sa.Column("story_ids", sa.JSON(), nullable=True),
            sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0"),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("channel_id", "idempotency_key", name="uq_story_run_idempotency"),
        )
        op.create_index(
            "uq_active_story_run", "story_generation_runs", ["topic_id"], unique=True,
            postgresql_where=ACTIVE, sqlite_where=ACTIVE,
        )

    if not _has_table("stories"):
        op.create_table(
            "stories",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("channel_id", sa.Uuid(as_uuid=True), sa.ForeignKey("channels.id", ondelete="CASCADE"), index=True),
            sa.Column("topic_id", sa.Uuid(as_uuid=True), sa.ForeignKey("topic_ideas.id", ondelete="CASCADE"), index=True),
            sa.Column("run_id", sa.Uuid(as_uuid=True), sa.ForeignKey("story_generation_runs.id", ondelete="SET NULL"), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="draft", index=True),
            sa.Column("title", sa.Text(), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("concept", sa.Text(), nullable=False, server_default=""),
            sa.Column("hook", sa.Text(), nullable=False, server_default=""),
            sa.Column("characters", sa.JSON(), nullable=True),
            sa.Column("setting", sa.Text(), nullable=False, server_default=""),
            sa.Column("progression", sa.JSON(), nullable=True),
            sa.Column("conflict", sa.Text(), nullable=False, server_default=""),
            sa.Column("climax", sa.Text(), nullable=False, server_default=""),
            sa.Column("ending", sa.Text(), nullable=False, server_default=""),
            sa.Column("estimated_duration_s", sa.Integer(), nullable=False, server_default="45"),
            sa.Column("target_audience", sa.String(200), nullable=False, server_default=""),
            sa.Column("production_style", sa.JSON(), nullable=True),
            sa.Column("content_nature", sa.String(16), nullable=False, server_default="fiction"),
            sa.Column("config_overrides", sa.JSON(), nullable=True),
            sa.Column("fingerprint", sa.String(200), nullable=False, server_default="", index=True),
            sa.Column("originality_score", sa.Float(), nullable=False, server_default="1"),
            sa.Column("similar_to_id", sa.Uuid(as_uuid=True), nullable=True),
            sa.Column("predicted_engagement", sa.Float(), nullable=False, server_default="0"),
            sa.Column("priority_score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("score_breakdown", sa.JSON(), nullable=True),
            sa.Column("quality_flags", sa.JSON(), nullable=True),
            sa.Column("source", sa.String(16), nullable=False, server_default="ai"),
            sa.Column("prompt_version", sa.String(32), nullable=False, server_default=""),
            sa.Column("gen_model", sa.String(80), nullable=False, server_default=""),
            sa.Column("gen_cost_usd", sa.Float(), nullable=False, server_default="0"),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    with op.batch_alter_table("scripts") as batch:
        if not _has_column("scripts", "story_id"):
            batch.add_column(sa.Column("story_id", sa.Uuid(as_uuid=True), nullable=True))
            batch.create_foreign_key("fk_scripts_story", "stories", ["story_id"], ["id"], ondelete="SET NULL")
            batch.create_index("ix_scripts_story_id", ["story_id"])
        if not _has_column("scripts", "version"):
            batch.add_column(sa.Column("version", sa.Integer(), nullable=True, server_default="1"))
        if not _has_column("scripts", "content_config"):
            batch.add_column(sa.Column("content_config", sa.JSON(), nullable=True))

    with op.batch_alter_table("script_draft_runs") as batch:
        if not _has_column("script_draft_runs", "story_id"):
            batch.add_column(sa.Column("story_id", sa.Uuid(as_uuid=True), nullable=True))
            batch.create_foreign_key("fk_draft_runs_story", "stories", ["story_id"], ["id"], ondelete="SET NULL")
        if not _has_column("script_draft_runs", "scope_key"):
            batch.add_column(sa.Column("scope_key", sa.String(80), nullable=True))
    # The old index allowed only one active draft per topic, which blocks drafting two stories of one topic.
    if _has_index("script_draft_runs", "uq_active_script_draft"):
        op.drop_index("uq_active_script_draft", table_name="script_draft_runs")
    if not _has_index("script_draft_runs", "uq_active_script_draft_scope"):
        op.create_index(
            "uq_active_script_draft_scope", "script_draft_runs", ["scope_key"], unique=True,
            postgresql_where=ACTIVE, sqlite_where=ACTIVE,
        )
    # Existing scripts get their Story rows from app.modules.content_library.backfill at startup.


def downgrade() -> None:
    op.drop_index("uq_active_script_draft_scope", table_name="script_draft_runs")
    with op.batch_alter_table("script_draft_runs") as batch:
        batch.drop_column("scope_key")
        batch.drop_column("story_id")
    op.create_index(
        "uq_active_script_draft", "script_draft_runs", ["topic_id"], unique=True,
        postgresql_where=ACTIVE, sqlite_where=ACTIVE,
    )
    with op.batch_alter_table("scripts") as batch:
        batch.drop_column("content_config")
        batch.drop_column("version")
        batch.drop_index("ix_scripts_story_id")
        batch.drop_column("story_id")
    op.drop_table("stories")
    op.drop_index("uq_active_story_run", table_name="story_generation_runs")
    op.drop_table("story_generation_runs")
