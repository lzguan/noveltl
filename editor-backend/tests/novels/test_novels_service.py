"""
Service-level permission and contract tests for novels and chapters.
"""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.exceptions import InsufficientPermissionsException
from src.novels import schemas
from src.novels.constants import NovelType, Visibility
from src.novels.exceptions import (
    ChapterNotFoundException,
    NovelNotFoundException,
)
from src.novels.service import (
    insert_chapter,
    query_chapter_by_id,
    query_chapter_content_by_most_recent,
    query_chapters_by_novel,
    query_novel_by_id,
    query_novels_by_title,
)
from test_support.test_data.scenarios import DatabaseScenario


async def test_query_novels_by_title(async_test_db: AsyncSession, novel_access_scenario: DatabaseScenario) -> None:
    s = novel_access_scenario
    owner_results = await query_novels_by_title(async_test_db, s.users["owner"], "")
    assert {n.novel_title for n in owner_results} == {"pt", "ut", "rt", "prt", "oe", "ov"}

    other_results = await query_novels_by_title(async_test_db, s.users["other"], "")
    assert {n.novel_title for n in other_results} == {"ps", "us", "rs", "prs", "oe", "ov"}

    admin_results = await query_novels_by_title(async_test_db, s.users["admin"], "")
    assert admin_results == []

    filtered = await query_novels_by_title(async_test_db, s.users["owner"], "pt")
    assert [n.novel_title for n in filtered] == ["pt"]


async def test_query_novel_by_id(async_test_db: AsyncSession, novel_access_scenario: DatabaseScenario) -> None:
    s = novel_access_scenario

    ut = await query_novel_by_id(async_test_db, s.users["owner"], s.novels["ut"].novel_id)
    assert (ut.novel_title, ut.novel_visibility, ut.novel_type) == ("ut", Visibility.UNLISTED, NovelType.ORIGINAL)

    rt = await query_novel_by_id(async_test_db, s.users["owner"], s.novels["rt"].novel_id)
    assert (rt.novel_title, rt.novel_visibility) == ("rt", Visibility.RESTRICTED)

    oe_editor = await query_novel_by_id(async_test_db, s.users["other"], s.novels["oe"].novel_id)
    assert oe_editor.novel_title == "oe"

    for actor, novel_key in (
        (s.users["owner"], "pus"),
        (s.users["owner"], "us"),
        (s.users["other"], "put"),
        (s.users["other"], "ut"),
        (s.users["other"], "rt"),
        (s.users["other"], "prt"),
        (s.users["admin"], "put"),
        (s.users["admin"], "prt"),
    ):
        with pytest.raises(NovelNotFoundException):
            await query_novel_by_id(async_test_db, actor, s.novels[novel_key].novel_id)


async def test_query_chapters_by_novel(async_test_db: AsyncSession, novel_access_scenario: DatabaseScenario) -> None:
    s = novel_access_scenario
    rt, ov = s.novels["rt"], s.novels["ov"]
    for i in range(3):
        await insert_chapter(async_test_db, s.users["owner"], rt.novel_id, schemas.CreateChapter(chapter_num=i))
    await insert_chapter(async_test_db, s.users["owner"], ov.novel_id, schemas.CreateChapter(chapter_num=1))

    assert len(await query_chapters_by_novel(async_test_db, s.users["owner"], rt.novel_id, start=None, end=None)) == 3
    assert len(await query_chapters_by_novel(async_test_db, s.users["other"], ov.novel_id, start=None, end=None)) == 1

    for actor, novel_id in (
        (s.users["other"], rt.novel_id),
        (s.users["admin"], rt.novel_id),
        (s.users["admin"], ov.novel_id),
    ):
        with pytest.raises(NovelNotFoundException):
            await query_chapters_by_novel(async_test_db, actor, novel_id, start=None, end=None)


async def test_query_chapter_by_id(async_test_db: AsyncSession, novel_access_scenario: DatabaseScenario) -> None:
    s = novel_access_scenario
    rt_ch, _ = await insert_chapter(
        async_test_db, s.users["owner"], s.novels["rt"].novel_id, schemas.CreateChapter(chapter_num=0)
    )
    ov_ch, _ = await insert_chapter(
        async_test_db, s.users["owner"], s.novels["ov"].novel_id, schemas.CreateChapter(chapter_num=1)
    )

    assert (await query_chapter_by_id(async_test_db, s.users["owner"], rt_ch.chapter_id)).chapter_id == rt_ch.chapter_id
    assert (await query_chapter_by_id(async_test_db, s.users["other"], ov_ch.chapter_id)).chapter_id == ov_ch.chapter_id

    for actor, chapter_id in (
        (s.users["other"], rt_ch.chapter_id),
        (s.users["admin"], rt_ch.chapter_id),
        (s.users["admin"], ov_ch.chapter_id),
    ):
        with pytest.raises(ChapterNotFoundException):
            await query_chapter_by_id(async_test_db, actor, chapter_id)


async def test_query_chapter_content_by_most_recent(
    async_test_db: AsyncSession, novel_permission_scenario: DatabaseScenario
) -> None:
    s = novel_permission_scenario
    public_ch = s.chapters["public"]
    private_ch = s.chapters["private"]

    # Public chapter has v1 and v2; must return the latest version for contributors and hide from non-contributors.
    latest = await query_chapter_content_by_most_recent(async_test_db, s.users["owner"], public_ch.chapter_id)
    assert latest.chapter_content_id == s.contents["public_v2"].chapter_content_id

    owner_private = await query_chapter_content_by_most_recent(async_test_db, s.users["owner"], private_ch.chapter_id)
    assert owner_private.chapter_content_id == s.contents["private_v1"].chapter_content_id

    for actor, chapter in (
        (s.users["other"], public_ch),
        (s.users["other"], private_ch),
        (s.users["admin"], private_ch),
    ):
        with pytest.raises(ChapterNotFoundException):
            await query_chapter_content_by_most_recent(async_test_db, actor, chapter.chapter_id)


async def test_insert_chapter_permissions(async_test_db: AsyncSession, novel_access_scenario: DatabaseScenario) -> None:
    s = novel_access_scenario
    ov = s.novels["ov"]

    with pytest.raises(InsufficientPermissionsException):
        await insert_chapter(async_test_db, s.users["other"], ov.novel_id, schemas.CreateChapter(chapter_num=2))

    with pytest.raises(NovelNotFoundException):
        await insert_chapter(async_test_db, s.users["admin"], ov.novel_id, schemas.CreateChapter(chapter_num=2))

    chapter, content = await insert_chapter(
        async_test_db, s.users["owner"], ov.novel_id, schemas.CreateChapter(chapter_num=2)
    )
    assert chapter.chapter_id is not None
    assert content.chapter_content_id is not None
