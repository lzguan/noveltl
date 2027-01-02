"""
Database models for novels and chapters.
"""

import uuid

from sqlalchemy import (
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UUID

from src.model_base import Base
from src.novels.constants import (
    MAX_AUTHOR_LENGTH,
    MAX_CHAPTER_TITLE_LEN,
    MAX_NOVEL_TITLE_LEN,
    NovelType,
    Role,
)


class SourceWork(Base):
    """
    Database model to track the source work for a novel, for example if the novel is a translation of another novel.
    """

    __tablename__ = "source_works"

    source_work_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=func.gen_random_uuid())
    source_work_title: Mapped[str] = mapped_column(String(MAX_NOVEL_TITLE_LEN), nullable=False)
    source_work_description: Mapped[str | None] = mapped_column(Text, nullable=True)


class Novel(Base):
    """
    Database model for novel.

    Attributes:
        novel_id: Integer primary key identifier.
        novel_title: Title of novel.
        novel_description: Description/summary of novel.
        novel_author: Author of novel.
        novel_type: Type of novel. Encoded as a NovelType enum.
        novel_parent_id: Integer foreign key identifier to parent novel, for example if this novel is a translation of another novel.
        language_code: String foreign key for the language the novel is written in.
        source_work_id: Integer foreign key identifier to the source work for this novel.

    Note:
        novel_title is non-nullable.
        novel_author must have length at most MAX_AUTHOR_LENGTH.
    """

    __tablename__ = "novels"

    novel_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=func.gen_random_uuid())
    novel_title: Mapped[str] = mapped_column(String(MAX_NOVEL_TITLE_LEN), nullable=False)
    novel_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    novel_author: Mapped[str | None] = mapped_column(String(MAX_AUTHOR_LENGTH), nullable=True)
    novel_type: Mapped[NovelType] = mapped_column(
        Enum(NovelType, native_enum=False, length=16, values_callable=lambda x: [str(e.value) for e in x]),
        nullable=False,
    )

    source_work_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_works.source_work_id", ondelete="CASCADE"),
        nullable=False,
    )

    language_code: Mapped[str] = mapped_column(
        ForeignKey("languages.language_code", ondelete="RESTRICT"),
        nullable=False,
    )


class NovelContributor(Base):
    """
    Database model for a contributor to a novel. Effectively an associative array for a many-many relationship between users and novels.

    Attributes:
        contributor_id: Integer primary key identifier.
        contributor_role: Role of the contributor in the novel.
        novel_id: Integer foreign key identifier to the novel this contributor contributes to.
        user_id: Integer foreign key identifier to the user who is the contributor.
    """

    __tablename__ = "novel_contributors"

    contributor_role: Mapped[Role] = mapped_column(
        Enum(Role, native_enum=False, length=10, values_callable=lambda x: [str(e.value) for e in x]), nullable=False
    )

    novel_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("novels.novel_id", ondelete="CASCADE"), primary_key=True)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)


class Chapter(Base):
    """
    Database model for metadata for a specific chapter number in the novel.

    Attributes:
        chapter_id: Integer primary key identifier.
        chapter_num: Integer chapter numbering. For example, a value of 5 would correspond to chapter 5.
        chapter_title: String chapter title.
        novel_id: Integer foreign key identifier to the novel this chapter belongs to.

    Note:
        Each pair (chapter_num, novel_id) should be unique.
        chapter_num and novel_id are non-nullable.
    """

    __tablename__ = "chapters"

    chapter_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=func.gen_random_uuid())
    chapter_num: Mapped[int] = mapped_column(Integer, nullable=False)
    chapter_title: Mapped[str] = mapped_column(String(MAX_CHAPTER_TITLE_LEN), nullable=False)

    novel_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("novels.novel_id", ondelete="CASCADE"), nullable=False)

    __table_args__ = (
        UniqueConstraint("chapter_num", "novel_id"),
        Index("ix_chapters_novel_id_chapter_num", "novel_id", "chapter_num"),
    )


class ChapterContent(Base):
    """
    Database model for the text of a specific chapter. ChapterTextVersions are versioned separately from the metadata of a chapter (for example, whether it is public or primary) since we want to be able to update the metadata of a chapter without modifying the text, and we want to be able to store the text in a separate table for organizational purposes.

    Attributes:
        chapter_content_id: UUID primary key for the chapter content, used for uniquely identifying a specific chapter content across different versions.
        chapter_content_text: Text content of the chapter.
        chapter_content_version: Integer version number for the chapter text. For each chapter_id, the pair (chapter_id, chapter_text_version) should be unique.

        chapter_id: UUID foreign key identifier to the chapter this text corresponds to.
    """

    __tablename__ = "chapter_contents"

    chapter_content_id: Mapped[uuid.UUID] = mapped_column(UUID, primary_key=True, server_default=func.gen_random_uuid())
    chapter_content_text: Mapped[str] = mapped_column(Text, nullable=False)
    chapter_content_version: Mapped[int] = mapped_column(Integer, nullable=False)

    chapter_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("chapters.chapter_id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (UniqueConstraint("chapter_id", "chapter_content_version"),)
