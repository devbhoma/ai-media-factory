"""Users, workspaces, invitations and per-workspace keys; every channel belongs to a workspace.

Existing channels (and therefore all their content) move into one workspace, which the
`python -m app.cli create-admin` command hands to the administrator.
"""

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "011_users_workspaces"
down_revision = "010_ops_alerts"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", sa.Uuid(), primary_key=True)


def _ref(name, table, **kw):
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(f"{table}.id", ondelete="CASCADE"), nullable=False, **kw)


def _time(name, nullable=False):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("users"):
        return
    op.create_table(
        "users", _id(),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("phone", sa.String(20), nullable=True, unique=True),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"),
        _time("created_at"),
    )
    op.create_table(
        "workspaces", _id(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("uses_env_keys", sa.Boolean(), nullable=False, server_default=sa.false()),
        _time("created_at"),
    )
    op.create_table(
        "memberships", _id(), _ref("workspace_id", "workspaces", index=True), _ref("user_id", "users", index=True),
        sa.Column("role", sa.String(16), nullable=False, server_default="owner"),
        _time("created_at"),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_membership"),
    )
    op.create_table(
        "invitations", _id(),
        sa.Column("email", sa.String(254), nullable=False, index=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        _ref("invited_by", "users"),
        _time("expires_at"), _time("accepted_at", nullable=True), _time("created_at"),
    )
    op.create_table(
        "workspace_secrets", _id(), _ref("workspace_id", "workspaces", index=True),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        _time("updated_at"),
        sa.UniqueConstraint("workspace_id", "name", name="uq_workspace_secret"),
    )
    op.add_column("channels", sa.Column("workspace_id", sa.Uuid(), nullable=True))
    bind = op.get_bind()
    if bind.execute(sa.text("select count(*) from channels")).scalar():
        workspaces = sa.table(
            "workspaces", sa.column("id", sa.Uuid()), sa.column("name", sa.String()),
            sa.column("uses_env_keys", sa.Boolean()), sa.column("created_at", sa.DateTime(timezone=True)),
        )
        workspace_id = uuid.uuid4()
        bind.execute(workspaces.insert().values(
            id=workspace_id, name="Default workspace", uses_env_keys=True, created_at=datetime.now(timezone.utc)))
        channels = sa.table("channels", sa.column("workspace_id", sa.Uuid()))
        bind.execute(channels.update().values(workspace_id=workspace_id))
    with op.batch_alter_table("channels") as batch:
        batch.alter_column("workspace_id", existing_type=sa.Uuid(), nullable=False)
        batch.create_foreign_key("fk_channels_workspace", "workspaces", ["workspace_id"], ["id"], ondelete="CASCADE")
        batch.create_index("ix_channels_workspace_id", ["workspace_id"])


def downgrade() -> None:
    with op.batch_alter_table("channels") as batch:
        batch.drop_index("ix_channels_workspace_id")
        batch.drop_constraint("fk_channels_workspace", type_="foreignkey")
        batch.drop_column("workspace_id")
    for table in ("workspace_secrets", "invitations", "memberships", "workspaces", "users"):
        op.drop_table(table)
