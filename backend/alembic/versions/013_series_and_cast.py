"""Series (recurring shows with a fixed cast), cast fields on characters, per-channel blocked terms.

Additive only.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "013_series_and_cast"
down_revision = "012_scheduled_job_runs"
branch_labels = None
depends_on = None


def _inspector():
    return None if context.is_offline_mode() else sa.inspect(op.get_bind())


def _has_column(table: str, column: str) -> bool:
    inspector = _inspector()
    return bool(inspector) and column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    inspector = _inspector()
    if not (inspector and inspector.has_table("series")):
        op.create_table(
            "series",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("pillar", sa.String(40), nullable=False, server_default="stories"),
            sa.Column("premise", sa.Text(), nullable=False, server_default=""),
            sa.Column("lesson_focus", sa.Text(), nullable=False, server_default=""),
            sa.Column("audience", sa.String(200), nullable=False, server_default=""),
            sa.Column("language", sa.String(8), nullable=False, server_default=""),
            sa.Column("content_nature", sa.String(16), nullable=False, server_default="fiction"),
            sa.Column("cast_ids", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("seed_keywords", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("status", sa.String(16), nullable=False, server_default="active", index=True),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    if not _has_column("topic_ideas", "series_id"):
        op.add_column("topic_ideas", sa.Column("series_id", sa.Uuid(), sa.ForeignKey("series.id", ondelete="SET NULL"), nullable=True))
        op.create_index("ix_topic_ideas_series_id", "topic_ideas", ["series_id"])
    if not _has_column("channels", "blocked_terms"):
        op.add_column("channels", sa.Column("blocked_terms", sa.JSON(), nullable=True))
    for name, column in (
        ("is_cast", sa.Column("is_cast", sa.Boolean(), nullable=False, server_default=sa.false())),
        ("kind", sa.Column("kind", sa.String(24), nullable=False, server_default="custom")),
        ("role", sa.Column("role", sa.String(60), nullable=False, server_default="")),
        ("personality", sa.Column("personality", sa.Text(), nullable=False, server_default="")),
        ("description", sa.Column("description", sa.Text(), nullable=False, server_default="")),
    ):
        if not _has_column("characters", name):
            op.add_column("characters", column)


def downgrade() -> None:
    for name in ("description", "personality", "role", "kind", "is_cast"):
        op.drop_column("characters", name)
    op.drop_column("channels", "blocked_terms")
    op.drop_index("ix_topic_ideas_series_id", "topic_ideas")
    op.drop_column("topic_ideas", "series_id")
    op.drop_table("series")
