"""Video templates: engine + spec on content templates, revisions, channel and series templates.

Additive only (docs/video-templates-plan.md).
"""

import sqlalchemy as sa
from alembic import context, op

revision = "016_video_templates"
down_revision = "015_cast_locks"
branch_labels = None
depends_on = None

COLUMNS = (
    ("content_templates", sa.Column("slug", sa.String(64), nullable=True)),
    ("content_templates", sa.Column("engine", sa.String(32), nullable=True)),
    ("content_templates", sa.Column("spec", sa.JSON(), nullable=True)),
    ("content_templates", sa.Column("version", sa.Integer(), nullable=False, server_default="1")),
    ("content_templates", sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default=sa.false())),
    ("content_templates", sa.Column("parent_id", sa.Uuid(), nullable=True)),
    ("content_templates", sa.Column("tags", sa.JSON(), nullable=True)),
    ("content_templates", sa.Column("est_render_s", sa.Integer(), nullable=True)),
    ("content_templates", sa.Column("preview_path", sa.Text(), nullable=True)),
    ("channels", sa.Column("default_template_id", sa.Uuid(), nullable=True)),
    ("series", sa.Column("template_id", sa.Uuid(), nullable=True)),
)


def _inspector():
    return sa.inspect(op.get_bind())


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return column in {c["name"] for c in _inspector().get_columns(table)}


def upgrade() -> None:
    for table, column in COLUMNS:
        if not _has_column(table, column.name):
            op.add_column(table, column)
    if context.is_offline_mode() or "template_revisions" not in _inspector().get_table_names():
        op.create_table(
            "template_revisions",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("template_id", sa.Uuid(), sa.ForeignKey("content_templates.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("engine", sa.String(32), nullable=False),
            sa.Column("spec", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("template_id", "version", name="uq_template_revision"),
        )
        op.create_index("ix_template_revisions_template_id", "template_revisions", ["template_id"])


def downgrade() -> None:
    if not context.is_offline_mode() and "template_revisions" in _inspector().get_table_names():
        op.drop_index("ix_template_revisions_template_id", table_name="template_revisions")
        op.drop_table("template_revisions")
    for table, column in reversed(COLUMNS):
        if _has_column(table, column.name):
            op.drop_column(table, column.name)
