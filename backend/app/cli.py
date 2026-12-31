"""Server-side administrative CLI commands (bootstrap first admin & staff invitations).

Usage:
  python -m backend.app.cli create-admin --username root.admin --display-name "Hospital Admin"
  python -m backend.app.cli create-invite --role clinician --ttl-hours 48 --note "Medical Oncology"
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import timedelta
import getpass
import secrets
from typing import Literal, Optional

from backend.app.config import get_settings
from backend.app.database.mongodb import db_manager
from backend.app.models.staff_invitation import StaffInvitation
from backend.app.models.user import User
from backend.app.services.agent.agent_manager import AgentManager
from backend.app.services.auth_service import AuthService
from backend.app.utils import utc_now

INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_invite_code() -> str:
    raw = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(16))
    return f"{raw[0:4]}-{raw[4:8]}-{raw[8:12]}-{raw[12:16]}"


async def bootstrap_first_admin(
    username: str,
    display_name: str,
    password: str,
    *,
    specialty: Optional[str] = "Hospital Operations",
) -> User:
    """Create a hospital_admin account via trusted server CLI (refuses duplicate usernames)."""
    clean_user = username.strip().lower()
    clean_name = display_name.strip()
    if len(clean_user) < 3 or not all(ch.isalnum() or ch in "._-" for ch in clean_user):
        raise ValueError("Username must be >= 3 chars using letters, numbers, '.', '_', '-'")
    if not clean_name:
        raise ValueError("Display name cannot be blank")
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters")

    auth = AuthService()
    existing = await auth.user_repo.get_by_username(clean_user)
    if existing is not None:
        raise ValueError(f"Username '{clean_user}' already exists")

    now = utc_now()
    admin = User(
        username=clean_user,
        display_name=clean_name,
        password_hash=auth.hash_password(password),
        role="hospital_admin",
        specialty=(specialty.strip() or None) if specialty else None,
        is_active=True,
        is_claimed=True,
        created_at=now,
        last_seen=now,
    )
    await auth.user_repo.create_user(admin)
    await AgentManager().ensure_user_agent(admin.id)
    return admin


async def create_staff_invitation(
    role: Literal["clinician", "hospital_admin"],
    *,
    ttl_hours: int = 48,
    intended_username: Optional[str] = None,
    created_by_admin_id=None,
    note: Optional[str] = None,
) -> tuple[StaffInvitation, str]:
    """Create a single-use, expiring StaffInvitation and return (doc, plaintext_code)."""
    if role not in ("clinician", "hospital_admin"):
        raise ValueError("Staff invitation role must be 'clinician' or 'hospital_admin'")
    auth = AuthService()
    code = generate_invite_code()
    now = utc_now()
    clean_target = intended_username.strip().lower() if intended_username and intended_username.strip() else None
    inv = StaffInvitation(
        code_hash=auth.hash_token(code),
        role=role,
        intended_username=clean_target,
        created_by_admin_id=created_by_admin_id,
        note=(note.strip() or None) if note else None,
        expires_at=now + timedelta(hours=max(1, min(int(ttl_hours), 168))),
        created_at=now,
    )
    await inv.insert()
    return inv, code


async def _run_create_admin(args: argparse.Namespace) -> None:
    settings = get_settings()
    await db_manager.connect(settings)
    try:
        password = args.password or getpass.getpass("Admin password (min 6 chars): ")
        admin = await bootstrap_first_admin(
            args.username,
            args.display_name,
            password,
            specialty=args.specialty,
        )
        print(f"Created hospital_admin '{admin.username}' (id={admin.id})")
    finally:
        await db_manager.disconnect()


async def _run_create_invite(args: argparse.Namespace) -> None:
    settings = get_settings()
    await db_manager.connect(settings)
    try:
        inv, code = await create_staff_invitation(
            args.role,
            ttl_hours=args.ttl_hours,
            intended_username=args.intended_username,
            note=args.note,
        )
        print(f"Staff Invitation Created (role={inv.role}, expires_at={inv.expires_at.isoformat()})")
        print(f"Invite Code (shown once): {code}")
    finally:
        await db_manager.disconnect()


async def _run_deactivate_user(args: argparse.Namespace) -> None:
    settings = get_settings()
    await db_manager.connect(settings)
    try:
        auth = AuthService()
        user = await auth.user_repo.get_by_username(args.username)
        if user is None:
            raise SystemExit(f"User '{args.username}' not found")
        await auth.deactivate_user(user.id)
        print(f"Deactivated '{user.username}' (id={user.id}) and revoked active sessions/links")
    finally:
        await db_manager.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser(description="OncoCircle AI server administration CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_admin = sub.add_parser("create-admin", help="Bootstrap a hospital_admin account")
    p_admin.add_argument("--username", required=True)
    p_admin.add_argument("--display-name", required=True)
    p_admin.add_argument("--password", default=None, help="Optional password (prompts securely if omitted)")
    p_admin.add_argument("--specialty", default="Hospital Operations")

    p_inv = sub.add_parser("create-invite", help="Create a single-use staff invitation")
    p_inv.add_argument("--role", choices=["clinician", "hospital_admin"], required=True)
    p_inv.add_argument("--ttl-hours", type=int, default=48)
    p_inv.add_argument("--intended-username", default=None)
    p_inv.add_argument("--note", default=None)

    p_deact = sub.add_parser("deactivate-user", help="Deactivate a user and revoke sessions, WS & share links")
    p_deact.add_argument("--username", required=True)

    args = parser.parse_args()
    if args.command == "create-admin":
        asyncio.run(_run_create_admin(args))
    elif args.command == "create-invite":
        asyncio.run(_run_create_invite(args))
    elif args.command == "deactivate-user":
        asyncio.run(_run_deactivate_user(args))


if __name__ == "__main__":
    main()
