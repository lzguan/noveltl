"""
Database models for labels.
"""

import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    and_,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UUID

from src.model_base import Base

from .constants import MAX_LABEL_ENTITY_GROUP_NAME_LEN, MAX_LABEL_GROUP_NAME_LEN, MAX_LABEL_WORD_LEN


class LabelGroup(Base):
    """
    Class for grouping labels for each chapter for a given novel and user

    Attributes:
        label_group_id: Integer identifier.
        label_group_name: Name given to this label group.
        novel_id: Novel this label group is referring to.
    """

    __tablename__ = "label_groups"
    label_group_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=func.gen_random_uuid())
    label_group_name: Mapped[str] = mapped_column(String(MAX_LABEL_GROUP_NAME_LEN))

    novel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("novels.novel_id", name="fk_label_groups_novel_id_novels", ondelete="CASCADE"), nullable=False
    )


class LabelData(Base):
    """
    Class for storing label data for a given chapter.

    Attributes:
        label_data_id: Integer identifier.
        label_group_id: Label group that label_data belongs to.
        chapter_content_id: UUID of chapter content this label data corresponds to.

    Note:
        Each label group can only have 1 label data corresponding to a given chapter.

    """

    __tablename__ = "label_datas"

    label_data_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=func.gen_random_uuid())

    label_group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "label_groups.label_group_id", name="fk_label_datas_label_group_id_label_groups", ondelete="CASCADE"
        ),
        nullable=False,
    )

    chapter_content_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "chapter_contents.chapter_content_id",
            name="fk_label_datas_chapter_content_id_chapter_contents",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    __table_args__ = (UniqueConstraint("label_group_id", "chapter_content_id", name="one_label_group_per_chapter"),)


class Label(Base):
    """
    Database model for a single labeled entity (e.g. a name, location, or term) within a specific text range.

    Attributes:
        label_id: UUID primary key identifier.
        label_entity_group: The category of the entity (e.g., 'PER', 'LOC', 'ORG', 'TECHNIQUE').
        label_score: Confidence score of the label, between 0.0 and 1.0. Defaults to 1.0.
        label_word: The exact text content of the label. Max length 128 characters.
        label_start: The starting character index of the label in the text (inclusive).
        label_end: The ending character index of the label in the text (exclusive).
        label_dirty: Boolean flag indicating if the label has been manually edited/verified (True) or is raw AI output (False).
        label_data_id: Foreign key identifier for the parent LabelData group.
        version: Integer version number for optimistic locking. Defaults to 1.

    Note:
        Constraints ensure that `label_start` < `label_end`.
        Constraints ensure `label_score` is between 0.0 and 1.0.
        An Exclusion Constraint ensures no two labels within the same `label_data_id` can have overlapping text ranges.
    """

    __tablename__ = "labels"

    label_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=func.gen_random_uuid())
    label_entity_group: Mapped[str | None] = mapped_column(
        String(MAX_LABEL_ENTITY_GROUP_NAME_LEN), default="MISC", nullable=True
    )
    label_score: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    label_word: Mapped[str] = mapped_column(String(MAX_LABEL_WORD_LEN), nullable=False)
    label_start: Mapped[int] = mapped_column(Integer, nullable=False)
    label_end: Mapped[int] = mapped_column(Integer, nullable=False)
    label_dirty: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    label_data_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("label_datas.label_data_id", name="fk_labels_label_data_id_label_datas", ondelete="CASCADE"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, server_default=text("1"), nullable=False)  # use as lock

    __table_args__ = (
        CheckConstraint(and_(label_score >= 0.0, label_score <= 1.0), name="chk_score_bounds"),
        CheckConstraint(label_start < label_end, name="chk_label_start_lt_label_end"),
        ExcludeConstraint(
            (label_data_id, "="),
            (func.int4range(label_start, label_end, "[)"), "&&"),
            name="no_overlapping_labels_per_group",
            using="gist",
        ),
    )
