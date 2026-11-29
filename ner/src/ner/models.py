import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import UUID


class Base(DeclarativeBase):
    pass


class NerBatch(Base):
    __tablename__ = "ner_batches"
    __table_args__ = (
        CheckConstraint(
            "state IN ('active', 'paused', 'cancelled')",
            name="ck_ner_batches_state",
        ),
    )

    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    idempotency_key: Mapped[str | None] = mapped_column(Text, nullable=True, unique=True)
    state: Mapped[str] = mapped_column(Text, nullable=False, default="active", server_default=sa.text("'active'"))
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=sa.text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    items: Mapped[list[NerItem]] = relationship(back_populates="batch", cascade="all, delete-orphan")


class NerItem(Base):
    __tablename__ = "ner_items"
    __table_args__ = (
        UniqueConstraint("batch_id", "item_id", name="uq_ner_items_batch_item_id"),
        CheckConstraint(
            "status IN ('pending', 'running', 'done', 'failed')",
            name="ck_ner_items_status",
        ),
        Index(
            "ix_ner_items_pending_queue",
            "model_name",
            "created_at",
            "batch_id",
            "seq",
            postgresql_where=sa.text("status = 'pending'"),
        ),
        Index("ix_ner_items_batch_status_seq", "batch_id", "status", "seq"),
    )

    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ner_batches.batch_id", name="fk_ner_items_batch_id_ner_batches", ondelete="CASCADE"),
        primary_key=True,
    )
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str] = mapped_column(Text, nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending", server_default=sa.text("'pending'"))
    labels: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    warnings: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    batch: Mapped[NerBatch] = relationship(back_populates="items")
