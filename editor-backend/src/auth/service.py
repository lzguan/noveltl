import asyncio
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from psycopg.errors import StringDataRightTruncation, UniqueViolation
from sqlalchemy import or_, select, update
from sqlalchemy.exc import DataError, IntegrityError, NoResultFound
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth import models, schemas
from src.auth.constants import UserType
from src.auth.exceptions import (
    InvalidInviteCodeException,
    InviteCodeNotFoundException,
    UserAuthenticationFailedException,
    UserNameDuplicateException,
    UserNotFoundException,
)
from src.auth.utils import (
    DUMMY_PASSWORD_HASH,
    generate_invite_code,
    hash_invite_code,
    hash_password,
    verify_password,
)
from src.exceptions import DataTooLongException


async def query_user_by_user_name(db: AsyncSession, user_name: str) -> models.User:
    """
    Finds exactly one user in the database with user_name, or raises an exception

    Args:
        db: Database from which we are querying.
        user_name: Username of the user we are querying.

    Raises:
        UserNotFoundException: No user with username user_name found in db.
    """
    q = select(models.User).where(models.User.user_name == user_name)
    try:
        result = await db.execute(q)
        result_user = result.scalar_one()
    except NoResultFound as e:
        raise UserNotFoundException from e
    return result_user


async def query_user_by_id(db: AsyncSession, user_id: uuid.UUID) -> models.User:
    """
    Finds exactly one user in the database with user_id, or raises an exception

    Args:
        db: Database from which we are querying.
        user_id: id of the user we are querying.

    Raises:
        UserNotFoundException: No user with user id user_id found in db.
    """
    q = select(models.User).where(models.User.user_id == user_id)
    try:
        result = await db.execute(q)
        result_user = result.scalar_one()
    except NoResultFound as e:
        raise UserNotFoundException from e
    return result_user


async def authenticate_user(db: AsyncSession, user_name: str, password: str) -> models.User:
    try:
        db_user = await query_user_by_user_name(db, user_name)
    except UserNotFoundException as e:
        await asyncio.to_thread(verify_password, password, DUMMY_PASSWORD_HASH)
        raise UserAuthenticationFailedException from e
    if not await asyncio.to_thread(verify_password, password, db_user.user_hashed_password):
        raise UserAuthenticationFailedException
    return db_user


async def bump_user_token_version(db: AsyncSession, user: models.User) -> int:
    stmt = (
        update(models.User)
        .where(models.User.user_id == user.user_id)
        .values(token_version=models.User.token_version + 1)
        .returning(models.User.token_version)
    )
    new_version = (await db.execute(stmt)).scalar_one()
    await db.commit()
    user.token_version = new_version
    return new_version


async def register_user_with_invite(db: AsyncSession, request: schemas.RegisterUser) -> models.User:
    hashed_password = await asyncio.to_thread(hash_password, request.user_password)
    code_hash = hash_invite_code(request.invite_code)
    now = datetime.now(UTC)

    consume_stmt = (
        update(models.InviteCode)
        .where(models.InviteCode.code_hash == code_hash)
        .where(models.InviteCode.revoked_at.is_(None))
        .where(or_(models.InviteCode.expires_at.is_(None), models.InviteCode.expires_at > now))
        .where(or_(models.InviteCode.max_uses.is_(None), models.InviteCode.uses_count < models.InviteCode.max_uses))
        .values(uses_count=models.InviteCode.uses_count + 1)
        .returning(models.InviteCode.invite_code_id)
    )
    consumed_id = (await db.execute(consume_stmt)).scalar_one_or_none()
    if consumed_id is None:
        await db.rollback()
        raise InvalidInviteCodeException

    new_user = models.User(
        user_name=request.user_name,
        user_hashed_password=hashed_password,
        user_type=UserType.USER,
    )
    try:
        db.add(new_user)
        await db.commit()
        await db.refresh(new_user)
    except IntegrityError as e:
        await db.rollback()
        if isinstance(e.orig, UniqueViolation):
            raise UserNameDuplicateException from e
        raise
    except DataError as e:
        await db.rollback()
        if isinstance(e.orig, StringDataRightTruncation):
            raise DataTooLongException from e
        raise
    return new_user


async def create_invite_code(
    db: AsyncSession, created_by: models.User, request: schemas.CreateInviteCode
) -> tuple[models.InviteCode, str]:
    raw_code, code_prefix, code_hash = generate_invite_code()
    invite = models.InviteCode(
        code_prefix=code_prefix,
        code_hash=code_hash,
        note=request.note,
        max_uses=request.max_uses,
        expires_at=request.expires_at,
        created_by_user_id=created_by.user_id,
    )
    db.add(invite)
    await db.commit()
    await db.refresh(invite)
    return invite, raw_code


async def list_invite_codes(db: AsyncSession) -> Sequence[models.InviteCode]:
    q = select(models.InviteCode).order_by(models.InviteCode.created_at.desc())
    result = await db.execute(q)
    return result.scalars().all()


async def revoke_invite_code(db: AsyncSession, invite_code_id: uuid.UUID) -> models.InviteCode:
    q = select(models.InviteCode).where(models.InviteCode.invite_code_id == invite_code_id)
    invite = (await db.execute(q)).scalar_one_or_none()
    if invite is None:
        raise InviteCodeNotFoundException
    if invite.revoked_at is None:
        invite.revoked_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(invite)
    return invite
