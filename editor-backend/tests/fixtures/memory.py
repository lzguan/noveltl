from dataclasses import dataclass
from uuid import UUID

import pytest
from pydantic_ai import RunContext, RunUsage
from pydantic_ai.models.test import TestModel
from sqlalchemy.ext.asyncio import AsyncSession

from src.languages.models import Language
from src.memory.access import MemAccessContext
from src.memory.agent.dependencies import MemAgentDeps
from src.memory.models import MemoryGroup
from src.memory.plugins.glossary import access as glossary_access
from src.memory.plugins.glossary.types import TermKind
from src.memory.types import Creator, MemoryType
from src.novels.constants import NovelType, Visibility
from src.novels.models import Chapter, ChapterContent, Novel, SourceWork


async def seed_memory_novel(
    db: AsyncSession,
    chapter_texts: dict[int, list[str]],
    *,
    language_code: str = "zh",
    language_name: str = "Chinese",
    memory_language: str | None = None,
    name: str = "Memory test",
) -> tuple[Novel, MemoryGroup, dict[int, MemAccessContext]]:
    language = Language(language_name=language_name, language_code=language_code)
    source_work = SourceWork(source_work_title=f"{name} source")
    db.add_all([language, source_work])
    await db.flush()
    novel = Novel(
        novel_title=f"{name} novel",
        novel_description=None,
        novel_author=None,
        novel_visibility=Visibility.PRIVATE,
        novel_type=NovelType.ORIGINAL,
        source_work_id=source_work.source_work_id,
        language_code=language.language_code,
    )
    db.add(novel)
    await db.flush()
    group = MemoryGroup(
        memory_group_name=name,
        novel_id=novel.novel_id,
        memory_language=memory_language or language.language_code,
    )
    db.add(group)
    await db.flush()
    contexts: dict[int, MemAccessContext] = {}
    for chapter_num, versions in chapter_texts.items():
        chapter = Chapter(
            chapter_num=chapter_num,
            chapter_title=f"Ch{chapter_num}",
            chapter_is_public=False,
            novel_id=novel.novel_id,
        )
        db.add(chapter)
        await db.flush()
        for version, text in enumerate(versions, start=1):
            content = ChapterContent(
                chapter_id=chapter.chapter_id,
                chapter_content_version=version,
                chapter_content_text=text,
            )
            db.add(content)
            await db.flush()
            contexts[chapter_num] = MemAccessContext(
                group.memory_group_id,
                chapter.chapter_id,
                content.chapter_content_id,
            )
    return novel, group, contexts


@dataclass
class MemoryAgentHarness:
    db: AsyncSession
    novel: Novel
    group: MemoryGroup
    contexts: dict[int, MemAccessContext]
    ctx: RunContext[MemAgentDeps]

    @property
    def deps(self) -> MemAgentDeps:
        return self.ctx.deps

    @property
    def group_id(self) -> UUID:
        return self.deps.mem_access_context.memory_group_id

    async def add_terms(self, *names: str, kind: TermKind | None = None) -> None:
        for name in names:
            await glossary_access.create_term(self.db, self.group_id, name, kind)

    async def add_memory(
        self,
        terms: list[str],
        content: str,
        memory_type: MemoryType,
        mark: str | None = None,
    ) -> str:
        memory, _ = await glossary_access.create_memory(
            self.db,
            self.deps.mem_access_context,
            Creator.AGENT,
            memory_type,
            terms,
            content,
            mark=mark,
        )
        return self.deps.memory_handles.new(memory.memory_id)

    def advance_to(self, chapter_num: int) -> MemAccessContext:
        self.deps.mem_access_context = self.contexts[chapter_num]
        return self.deps.mem_access_context


@pytest.fixture
async def memory_agent_harness(async_test_db: AsyncSession) -> MemoryAgentHarness:
    novel, group, contexts = await seed_memory_novel(
        async_test_db,
        {1: ["Chapter 1 text."], 2: ["Chapter 2 text."]},
        language_code="en",
        language_name="English",
        memory_language="en",
    )
    ctx = RunContext(
        deps=MemAgentDeps(db=async_test_db, mem_access_context=contexts[1]),
        model=TestModel(),
        usage=RunUsage(),
    )
    return MemoryAgentHarness(db=async_test_db, novel=novel, group=group, contexts=contexts, ctx=ctx)
