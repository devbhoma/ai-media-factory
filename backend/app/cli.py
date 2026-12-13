"""Create or update the administrator account.

    MF_ADMIN_PASSWORD=... python -m app.cli create-admin --email a@b.com --name "Full Name" --phone +91...

The password comes from the environment or a prompt, so it is never written to a file.
"""

import argparse
import getpass
import os

from sqlalchemy import select

from app.core.db import get_session, init_engine
from app.core.passwords import hash_password
from app.core.tenant import bind_channel
from app.models import Channel, Membership, OAuthCredential, User, Workspace
from app.modules.identity import service as identity


def create_admin(db, *, email: str, password: str, name: str, phone: str, made_for_kids: bool | None = None) -> User:
    identity.check_password(password)
    email = identity.normalize_email(email)
    user = db.scalars(select(User).where(User.email == email)).first()
    if user is None:
        user = identity.create_user(db, email=email, password=password, full_name=name, phone=phone, is_admin=True)
    else:
        user.password_hash, user.is_admin, user.is_active = hash_password(password), True, True
        user.token_version += 1

    membership = db.scalars(select(Membership).where(Membership.user_id == user.id)).first()
    if membership is None:
        # Adopt the workspace the migration created for the data that already existed.
        taken = select(Membership.workspace_id)
        workspace = db.scalars(
            select(Workspace).where(Workspace.id.not_in(taken)).order_by(Workspace.created_at.asc())
        ).first()
        if workspace is None:
            workspace = identity.create_workspace(db, user)
        else:
            workspace.name = f"{user.full_name}'s workspace"[:200]
            db.add(Membership(workspace_id=workspace.id, user_id=user.id, role="owner"))
    else:
        workspace = db.get(Workspace, membership.workspace_id)
    workspace.uses_env_keys = True

    channel = db.scalars(select(Channel).where(Channel.workspace_id == workspace.id)).first()
    if channel is not None:
        bind_channel(db, channel)
        if made_for_kids is not None:
            channel.made_for_kids = made_for_kids
        # Re-save tokens written before encryption so they are no longer stored as plain text.
        for row in db.scalars(select(OAuthCredential).where(OAuthCredential.channel_id == channel.id)):
            access, refresh = row.access_token, row.refresh_token
            row.access_token, row.refresh_token = "", None
            db.flush()
            row.access_token, row.refresh_token = access, refresh
    db.commit()
    return user


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)
    admin.add_argument("--phone", required=True)
    admin.add_argument("--made-for-kids", action="store_true", default=None, help="declare the channel as made for kids")
    args = parser.parse_args()
    password = os.environ.get("MF_ADMIN_PASSWORD") or getpass.getpass("Password: ")
    init_engine()
    with get_session() as db:
        user = create_admin(db, email=args.email, password=password, name=args.name, phone=args.phone,
                            made_for_kids=args.made_for_kids)
        print(f"Administrator ready: {user.email}")


if __name__ == "__main__":
    main()
