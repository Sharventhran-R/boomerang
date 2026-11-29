"""CLI to provision or manage administrator privileges (Milestone 1).

Usage:
    python scripts/promote_admin.py --email admin@example.com
    python scripts/promote_admin.py --email admin@example.com --check
    python scripts/promote_admin.py --email admin@example.com --demote
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

# Ensure repository root is on sys.path when invoked directly
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import select  # noqa: E402

from app.db.database import AsyncSessionLocal  # noqa: E402
from app.db.models import SecurityAuditLog, User, UserRole  # noqa: E402


async def manage_admin(
    email: str, check_only: bool = False, demote: bool = False
) -> int:
    email_clean = email.strip().lower()
    async with AsyncSessionLocal() as session:
        stmt = select(User).where(User.email == email_clean)
        res = await session.execute(stmt)
        user = res.scalar_one_or_none()

        if not user:
            print(
                f"[ERROR] User with email '{email_clean}' not found.", file=sys.stderr
            )
            print(
                "Note: The user must register an account first before being promoted.",
                file=sys.stderr,
            )
            return 1

        if check_only:
            print(f"User: {user.name} ({user.email})")
            print(f"ID:   {user.id}")
            print(f"Role: {user.role.value}")
            print(f"Suspended: {user.is_suspended}")
            return 0

        target_role = UserRole.USER if demote else UserRole.ADMIN
        action = "DEMOTE_ADMIN" if demote else "PROMOTE_ADMIN"

        if user.role == target_role:
            print(f"[INFO] User '{email_clean}' is already {target_role.value}.")
            return 0

        before_role = user.role.value
        user.role = target_role
        user.updated_at = datetime.now(UTC)

        audit_entry = SecurityAuditLog(
            admin_id=user.id,
            action=action,
            target_type="USER",
            target_id=user.id,
            reason=f"CLI operation: {action} by system operator",
            before_state={"role": before_role},
            after_state={"role": target_role.value},
            ip_address="127.0.0.1",
            user_agent="CLI scripts/promote_admin.py",
        )
        session.add(audit_entry)
        await session.commit()

        print(
            f"[SUCCESS] User '{email_clean}' (ID: {user.id}) role updated: "
            f"{before_role} -> {target_role.value}"
        )
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Manage Boomerang administrator privileges."
    )
    parser.add_argument(
        "--email", required=True, help="Email address of the user to manage."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check current role and status without modifying.",
    )
    parser.add_argument(
        "--demote",
        action="store_true",
        help="Demote an administrator to ordinary USER.",
    )

    args = parser.parse_args()
    code = asyncio.run(
        manage_admin(email=args.email, check_only=args.check, demote=args.demote)
    )
    sys.exit(code)


if __name__ == "__main__":
    main()
