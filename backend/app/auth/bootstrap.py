"""Explicit CLI command to bootstrap the initial workspace Owner without hardcoded passwords."""

import argparse
import getpass
import os
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.schemas import normalize_email, validate_workspace_slug
from app.auth.service import (
    AuthServiceError,
    create_user,
    create_workspace_for_user,
)
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models.auth import User, Workspace, WorkspaceMembership, WorkspaceRole


def bootstrap_initial_owner(
    db: Session,
    *,
    email: str,
    display_name: str,
    password: str,
    workspace_name: str = "Default Workspace",
    workspace_slug: str = "default",
    min_password_length: int = 12,
) -> tuple[User, str]:
    """Create the initial Owner user and attach to existing default workspace or create one."""
    existing_users = int(db.execute(select(func.count()).select_from(User)).scalar_one())
    if existing_users > 0:
        raise RuntimeError(
            "Bootstrap aborted: at least one user already exists in the database."
        )

    clean_slug = validate_workspace_slug(workspace_slug)
    existing_ws = db.scalars(
        select(Workspace).where(Workspace.slug == clean_slug)
    ).first()

    clean_email = normalize_email(email)
    user = create_user(
        db,
        email=clean_email,
        display_name=display_name,
        password=password,
        min_password_length=min_password_length,
        is_active=True,
    )
    if existing_ws is not None:
        if existing_ws.created_by_user_id is None:
            existing_ws.created_by_user_id = user.id
        existing_ws.is_active = True
        db.add(
            WorkspaceMembership(
                workspace_id=existing_ws.id,
                user_id=user.id,
                role=WorkspaceRole.OWNER,
                is_default=True,
            )
        )
        db.commit()
        return user, existing_ws.slug

    membership = create_workspace_for_user(
        db,
        user=user,
        name=workspace_name,
        slug=clean_slug,
    )
    return user, membership.workspace_slug


def _read_password_explicitly(args: argparse.Namespace) -> str:
    if args.password_env:
        val = os.environ.get(args.password_env)
        if not val:
            raise ValueError(
                f"Environment variable '{args.password_env}' is empty or unset."
            )
        return val
    if args.password_stdin:
        val = sys.stdin.readline().rstrip("\r\n")
        if not val:
            raise ValueError("No password received from stdin.")
        return val
    if not sys.stdin.isatty():
        raise ValueError(
            "Non-interactive shell requires --password-env or --password-stdin."
        )
    pw1 = getpass.getpass("Initial Owner password: ")
    pw2 = getpass.getpass("Confirm password: ")
    if pw1 != pw2:
        raise ValueError("Passwords do not match.")
    return pw1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bootstrap the initial OpsBridge AI Owner user and workspace."
    )
    parser.add_argument("--email", required=True, help="Initial Owner email address")
    parser.add_argument("--display-name", required=True, help="Initial Owner display name")
    parser.add_argument(
        "--workspace-name",
        default="Default Workspace",
        help="Initial workspace display name",
    )
    parser.add_argument(
        "--workspace-slug",
        default="default",
        help="Initial workspace slug (default: 'default')",
    )
    parser.add_argument(
        "--password-env",
        default=None,
        help="Read password from the named environment variable (avoid shell history)",
    )
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read password from stdin",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    try:
        password = _read_password_explicitly(args)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    session_factory = get_session_factory()
    db = session_factory()
    try:
        user, slug = bootstrap_initial_owner(
            db,
            email=args.email,
            display_name=args.display_name,
            password=password,
            workspace_name=args.workspace_name,
            workspace_slug=args.workspace_slug,
            min_password_length=settings.auth_password_min_length,
        )
    except (AuthServiceError, RuntimeError, ValueError) as exc:
        print(f"Bootstrap failed: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()

    print(
        f"Bootstrapped initial Owner user_id={user.id} email={user.email} "
        f"workspace_slug={slug}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
