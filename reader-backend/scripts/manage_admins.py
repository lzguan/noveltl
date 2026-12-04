import argparse
import asyncio
import getpass
import re
import sys

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.admin.auth import hash_admin_password_async
from src.database import AsyncSessionLocal, async_engine
from src.models import ReaderAdmin

USERNAME_PATTERN = re.compile(r"[A-Za-z0-9._@-]{3,64}")


def _validate_username(username: str) -> str:
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError(
            "Invalid username: must be 3-64 characters using only letters, digits, '.', '_', '@', or '-' "
            "(no whitespace or control characters)."
        )
    return username


def _validate_password(password: str) -> str:
    if not password:
        raise ValueError("Password must not be empty.")
    return password


def _resolve_password(password_arg: str | None) -> str:
    if password_arg is not None:
        return _validate_password(password_arg)
    password = getpass.getpass("Admin password: ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        raise ValueError("Passwords do not match.")
    return _validate_password(password)


async def create_admin(db: AsyncSession, username: str, password: str) -> ReaderAdmin:
    validated_username = _validate_username(username)
    validated_password = _validate_password(password)
    password_hash = await hash_admin_password_async(validated_password)
    admin = ReaderAdmin(username=validated_username, password_hash=password_hash)
    db.add(admin)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ValueError(f"Admin already exists: {validated_username}") from exc
    await db.refresh(admin)
    return admin


async def set_admin_password(db: AsyncSession, username: str, password: str) -> ReaderAdmin:
    validated_username = _validate_username(username)
    validated_password = _validate_password(password)
    admin = (
        await db.execute(select(ReaderAdmin).where(ReaderAdmin.username == validated_username))
    ).scalar_one_or_none()
    if admin is None:
        raise ValueError(f"Admin not found: {validated_username}")

    password_hash = await hash_admin_password_async(validated_password)
    await db.execute(
        update(ReaderAdmin)
        .where(ReaderAdmin.admin_id == admin.admin_id)
        .values(
            password_hash=password_hash,
            token_version=ReaderAdmin.token_version + 1,
            updated_at=func.now(),
        )
    )
    await db.commit()
    await db.refresh(admin)
    return admin


async def list_admins(db: AsyncSession) -> list[ReaderAdmin]:
    stmt = select(ReaderAdmin).order_by(ReaderAdmin.created_at.asc(), ReaderAdmin.admin_id.asc())
    return list((await db.execute(stmt)).scalars().all())


async def disable_admin(db: AsyncSession, username: str) -> ReaderAdmin:
    validated_username = _validate_username(username)
    admin = (
        await db.execute(select(ReaderAdmin).where(ReaderAdmin.username == validated_username))
    ).scalar_one_or_none()
    if admin is None:
        raise ValueError(f"Admin not found: {validated_username}")

    if admin.disabled_at is None:
        await db.execute(
            update(ReaderAdmin)
            .where(ReaderAdmin.admin_id == admin.admin_id, ReaderAdmin.disabled_at.is_(None))
            .values(
                disabled_at=func.now(),
                token_version=ReaderAdmin.token_version + 1,
                updated_at=func.now(),
            )
        )
        await db.commit()
        await db.refresh(admin)
    return admin


async def enable_admin(db: AsyncSession, username: str) -> ReaderAdmin:
    validated_username = _validate_username(username)
    admin = (
        await db.execute(select(ReaderAdmin).where(ReaderAdmin.username == validated_username))
    ).scalar_one_or_none()
    if admin is None:
        raise ValueError(f"Admin not found: {validated_username}")

    if admin.disabled_at is not None:
        await db.execute(
            update(ReaderAdmin)
            .where(ReaderAdmin.admin_id == admin.admin_id, ReaderAdmin.disabled_at.is_not(None))
            .values(
                disabled_at=None,
                updated_at=func.now(),
            )
        )
        await db.commit()
        await db.refresh(admin)
    return admin


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage Reader API admin accounts.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_create = subparsers.add_parser("create-admin", help="Create a new admin account.")
    p_create.add_argument("--username", required=True, help="Unique admin username.")
    p_create.add_argument(
        "--password",
        default=None,
        help="Plaintext password (prompts interactively if omitted).",
    )

    p_set_pw = subparsers.add_parser("set-password", help="Rotate an admin password and revoke active tokens.")
    p_set_pw.add_argument("--username", required=True, help="Existing admin username.")
    p_set_pw.add_argument(
        "--password",
        default=None,
        help="New plaintext password (prompts interactively if omitted).",
    )

    subparsers.add_parser("list-admins", help="List admin accounts and their status.")

    p_disable = subparsers.add_parser("disable-admin", help="Disable an admin account and revoke active tokens.")
    p_disable.add_argument("--username", required=True, help="Existing admin username.")

    p_enable = subparsers.add_parser("enable-admin", help="Re-enable a disabled admin account.")
    p_enable.add_argument("--username", required=True, help="Existing admin username.")

    return parser


async def _run(args: argparse.Namespace) -> int:
    try:
        if args.command == "create-admin":
            password = _resolve_password(args.password)
            async with AsyncSessionLocal() as db:
                admin = await create_admin(db, args.username, password)
            print(f"admin_id={admin.admin_id} username={admin.username} token_version={admin.token_version}")
        elif args.command == "set-password":
            password = _resolve_password(args.password)
            async with AsyncSessionLocal() as db:
                admin = await set_admin_password(db, args.username, password)
            print(f"updated admin_id={admin.admin_id} username={admin.username} token_version={admin.token_version}")
        elif args.command == "list-admins":
            async with AsyncSessionLocal() as db:
                admins = await list_admins(db)
            for admin in admins:
                state = "disabled" if admin.disabled_at is not None else "active"
                disabled = admin.disabled_at.isoformat() if admin.disabled_at is not None else "-"
                print(
                    f"admin_id={admin.admin_id} username={admin.username} status={state} "
                    f"token_version={admin.token_version} created_at={admin.created_at.isoformat()} "
                    f"disabled_at={disabled}"
                )
        elif args.command == "disable-admin":
            async with AsyncSessionLocal() as db:
                admin = await disable_admin(db, args.username)
            print(
                f"disabled admin_id={admin.admin_id} username={admin.username} "
                f"token_version={admin.token_version} disabled_at={admin.disabled_at}"
            )
        elif args.command == "enable-admin":
            async with AsyncSessionLocal() as db:
                admin = await enable_admin(db, args.username)
            print(f"enabled admin_id={admin.admin_id} username={admin.username} token_version={admin.token_version}")
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        await async_engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
