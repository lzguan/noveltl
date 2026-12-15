import hashlib
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func

MAX_IDENTIFIER_LEN = 63


def _bounded_name(name: str) -> str:
    if len(name) <= MAX_IDENTIFIER_LEN:
        return name
    digest = hashlib.sha256(name.encode()).hexdigest()[:8]
    return f"{name[: MAX_IDENTIFIER_LEN - len(digest) - 1]}_{digest}"


def _column_names(constraint: Any) -> str:
    return "_".join(column.name for column in constraint.columns)


def _ix_name(constraint: Any, table: Any) -> str:
    return _bounded_name(f"ix_{table.name}_{_column_names(constraint)}")


def _uq_name(constraint: Any, table: Any) -> str:
    return _bounded_name(f"uq_{table.name}_{_column_names(constraint)}")


def _fk_name(constraint: Any, table: Any) -> str:
    return _bounded_name(f"fk_{table.name}_{_column_names(constraint)}")


def _ck_name(constraint: Any, table: Any) -> str:
    digest = hashlib.sha256(str(constraint.sqltext).encode()).hexdigest()[:8]
    return _bounded_name(f"ck_{table.name}_{digest}")


def _pk_name(_constraint: Any, table: Any) -> str:
    return _bounded_name(f"pk_{table.name}")


NAMING_CONVENTION: dict[str, Any] = {
    "ix_name": _ix_name,
    "uq_name": _uq_name,
    "fk_name": _fk_name,
    "ck_name": _ck_name,
    "pk_name": _pk_name,
    "ix": "%(ix_name)s",
    "uq": "%(uq_name)s",
    "ck": "%(ck_name)s",
    "fk": "%(fk_name)s",
    "pk": "%(pk_name)s",
}


class Base(DeclarativeBase):
    """
    Class for base model.

    Attributes:
        created_at: Date and time object was created in db.
        updated_at: Date and time object was last updated in db.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now(), nullable=False)
