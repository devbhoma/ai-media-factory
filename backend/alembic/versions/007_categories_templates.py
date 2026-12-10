"""Hierarchical categories, reusable content templates, and topic configuration."""

import sqlalchemy as sa
from alembic import context, op

revision = "007_categories_templates"
down_revision = "006_stories"
branch_labels = None
depends_on = None


def _has_table(table: str) -> bool:
    return False if context.is_offline_mode() else sa.inspect(op.get_bind()).has_table(table)


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return any(col["name"] == column for col in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    if not _has_table("categories"):
        op.create_table(
            "categories",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("channel_id", sa.Uuid(as_uuid=True), sa.ForeignKey("channels.id", ondelete="CASCADE"), index=True),
            sa.Column("parent_id", sa.Uuid(as_uuid=True), sa.ForeignKey("categories.id", ondelete="CASCADE"), nullable=True, index=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("slug", sa.String(400), nullable=False),
            sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("content_type", sa.String(24), nullable=False, server_default="entertainment"),
            sa.Column("is_evergreen", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("status", sa.String(16), nullable=False, server_default="active", index=True),
            sa.Column("automation_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("preferences", sa.JSON(), nullable=True),
            sa.Column("source", sa.String(16), nullable=False, server_default="seed"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("channel_id", "slug", name="uq_category_channel_slug"),
        )
    if not _has_table("content_templates"):
        op.create_table(
            "content_templates",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("channel_id", sa.Uuid(as_uuid=True), sa.ForeignKey("channels.id", ondelete="CASCADE"), index=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("config", sa.JSON(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("channel_id", "name", name="uq_content_template_name"),
        )
    if not _has_table("topic_categories"):
        op.create_table(
            "topic_categories",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("topic_id", sa.Uuid(as_uuid=True), sa.ForeignKey("topic_ideas.id", ondelete="CASCADE"), index=True),
            sa.Column("category_id", sa.Uuid(as_uuid=True), sa.ForeignKey("categories.id", ondelete="CASCADE"), index=True),
            sa.UniqueConstraint("topic_id", "category_id", name="uq_topic_category"),
        )
    with op.batch_alter_table("topic_ideas") as batch:
        if not _has_column("topic_ideas", "category_id"):
            batch.add_column(sa.Column("category_id", sa.Uuid(as_uuid=True), nullable=True))
            batch.create_foreign_key("fk_topic_category", "categories", ["category_id"], ["id"], ondelete="SET NULL")
            batch.create_index("ix_topic_ideas_category_id", ["category_id"])
        if not _has_column("topic_ideas", "template_id"):
            batch.add_column(sa.Column("template_id", sa.Uuid(as_uuid=True), nullable=True))
            batch.create_foreign_key("fk_topic_template", "content_templates", ["template_id"], ["id"], ondelete="SET NULL")
        for name, column in (
            ("description", sa.Column("description", sa.Text(), nullable=True)),
            ("keywords", sa.Column("keywords", sa.JSON(), nullable=True)),
            ("config", sa.Column("config", sa.JSON(), nullable=True)),
            ("automation", sa.Column("automation", sa.JSON(), nullable=True)),
            ("last_story_at", sa.Column("last_story_at", sa.DateTime(timezone=True), nullable=True)),
        ):
            if not _has_column("topic_ideas", name):
                batch.add_column(column)
    # The category tree is seeded and existing topics are mapped by app.modules.content_library.backfill.


def downgrade() -> None:
    with op.batch_alter_table("topic_ideas") as batch:
        for name in ("last_story_at", "automation", "config", "keywords", "description"):
            batch.drop_column(name)
        batch.drop_constraint("fk_topic_template", type_="foreignkey")
        batch.drop_column("template_id")
        batch.drop_index("ix_topic_ideas_category_id")
        batch.drop_constraint("fk_topic_category", type_="foreignkey")
        batch.drop_column("category_id")
    op.drop_table("topic_categories")
    op.drop_table("content_templates")
    op.drop_table("categories")
