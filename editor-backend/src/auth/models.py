"""
Database models related to users/user authentication
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Enum, ForeignKey, Integer, String, UniqueConstraint, func, types
from sqlalchemy.orm import Mapped, mapped_column

from src.auth.constants import (
    INVITE_CODE_HASH_LEN,
    INVITE_CODE_PREFIX_LEN,
    MAX_INVITE_CODE_NOTE_LEN,
    MAX_USER_NAME_LEN,
    UserType,
)
from src.model_base import Base


class User(Base):
    """
    Database model for User.

    Attributes:
        user_id: Integer identifier for a user.
        user_name: String name for a user. Must be unique, cannot be null. Max length is MAX_USER_NAME_LEN.
        user_hashed_password: Hashed value of a user's password. Cannot be null. Has length up to 256 chars.
        user_type: A UserType (e.g. 'admin', 'user', etc.). Possible values can be found in ./constants.py.
    """

    __tablename__ = "users"

    user_id: Mapped[uuid.UUID] = mapped_column(types.UUID, primary_key=True, server_default=func.gen_random_uuid())
    user_name: Mapped[str] = mapped_column(String(MAX_USER_NAME_LEN), nullable=False)
    user_hashed_password: Mapped[str] = mapped_column(String(256), nullable=False)
    user_type: Mapped[UserType] = mapped_column(
        Enum(UserType, native_enum=False, length=10, values_callable=lambda x: [str(e.value) for e in x]),
        nullable=False,
    )
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    __table_args__ = (UniqueConstraint("user_name"),)


class InviteCode(Base):
    __tablename__ = "invite_codes"

    invite_code_id: Mapped[uuid.UUID] = mapped_column(
        types.UUID, primary_key=True, server_default=func.gen_random_uuid()
    )
    code_prefix: Mapped[str] = mapped_column(String(INVITE_CODE_PREFIX_LEN), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(INVITE_CODE_HASH_LEN), nullable=False)
    note: Mapped[str | None] = mapped_column(String(MAX_INVITE_CODE_NOTE_LEN), nullable=True)
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True, default=1, server_default="1")
    uses_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        types.UUID,
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("code_hash"),
        CheckConstraint("max_uses IS NULL OR max_uses >= 1", name="ck_invite_codes_max_uses_positive"),
        CheckConstraint("uses_count >= 0", name="ck_invite_codes_uses_count_non_negative"),
        CheckConstraint("max_uses IS NULL OR uses_count <= max_uses", name="ck_invite_codes_uses_within_max"),
    )
