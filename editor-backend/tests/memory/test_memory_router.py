from datetime import timedelta
from uuid import UUID

from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.auth.models import User
from src.auth.utils import create_user_access_token
from src.memory.models import Memory, MemoryGroup
from src.memory.plugins.glossary.models import GlossaryTerm
from src.memory.plugins.translations.models import TermTranslation
from src.memory.types import Creator
from src.novels.models import Chapter
from test_support.test_data.scenarios import DatabaseScenario


def _auth_headers(user: User) -> dict[str, str]:
    token = create_user_access_token(user, timedelta(minutes=30))
    return {"Authorization": f"Bearer {token}"}


def _create_memory_group(
    client: TestClient,
    user: User,
    novel_id: UUID,
    *,
    language: str = "zh",
):
    return client.post(
        "/memory-groups",
        json={
            "memoryGroupName": "Main memory",
            "novelId": str(novel_id),
            "memoryLanguage": language,
        },
        headers=_auth_headers(user),
    )


def test_create_memory_group_access_and_validation(
    client: TestClient,
    test_db: Session,
    novel_access_scenario: DatabaseScenario,
) -> None:
    user = novel_access_scenario.users["other"]
    viewer_novel = novel_access_scenario.novels["ov"]
    editor_novel = novel_access_scenario.novels["oe"]

    viewer_response = _create_memory_group(client, user, viewer_novel.novel_id)
    assert viewer_response.status_code == status.HTTP_404_NOT_FOUND
    assert test_db.scalars(select(MemoryGroup).where(MemoryGroup.novel_id == viewer_novel.novel_id)).all() == []

    bad_lang_response = _create_memory_group(client, user, editor_novel.novel_id, language="xx")
    assert bad_lang_response.status_code == status.HTTP_404_NOT_FOUND
    assert test_db.scalars(select(MemoryGroup).where(MemoryGroup.novel_id == editor_novel.novel_id)).all() == []

    response = _create_memory_group(client, user, editor_novel.novel_id)
    assert response.status_code == status.HTTP_200_OK
    payload = response.json()
    assert payload == {
        "memoryGroupId": payload["memoryGroupId"],
        "memoryGroupName": "Main memory",
        "novelId": str(editor_novel.novel_id),
        "memoryLanguage": "zh",
    }
    memory_group = test_db.scalar(
        select(MemoryGroup).where(MemoryGroup.memory_group_id == UUID(payload["memoryGroupId"]))
    )
    assert memory_group is not None
    assert memory_group.memory_group_name == "Main memory"


def test_glossary_terms_search_matches_term_or_translation_and_escapes_wildcards(
    client: TestClient,
    test_db: Session,
    novel_permission_scenario: DatabaseScenario,
) -> None:
    owner = novel_permission_scenario.users["owner"]
    novel = novel_permission_scenario.novels["put"]
    primary_group = MemoryGroup(memory_group_name="Primary", novel_id=novel.novel_id, memory_language="zh")
    other_group = MemoryGroup(memory_group_name="Other", novel_id=novel.novel_id, memory_language="zh")
    test_db.add_all([primary_group, other_group])
    test_db.flush()

    sword_term = GlossaryTerm(memory_group_id=primary_group.memory_group_id, term="青云剑")
    both_match_term = GlossaryTerm(memory_group_id=primary_group.memory_group_id, term="IronBlade")
    literal_term = GlossaryTerm(memory_group_id=primary_group.memory_group_id, term="100% Pure")
    decoy_term = GlossaryTerm(memory_group_id=primary_group.memory_group_id, term="1000 Pure")
    other_group_term = GlossaryTerm(memory_group_id=other_group.memory_group_id, term="外组剑")
    test_db.add_all([sword_term, both_match_term, literal_term, decoy_term, other_group_term])
    test_db.flush()

    test_db.add_all(
        [
            TermTranslation(term_id=sword_term.term_id, translation="Azure Cloud Sword", creator_type=Creator.USER),
            TermTranslation(term_id=both_match_term.term_id, translation="IronBlade", creator_type=Creator.USER),
            TermTranslation(
                term_id=literal_term.term_id, translation="Fifty_Percent\\Ratio", creator_type=Creator.USER
            ),
            TermTranslation(term_id=decoy_term.term_id, translation="FiftyXPercentRatio", creator_type=Creator.USER),
            TermTranslation(
                term_id=other_group_term.term_id, translation="Azure Cloud Sword", creator_type=Creator.USER
            ),
        ]
    )
    test_db.commit()

    url = f"/memory-groups/{primary_group.memory_group_id}/glossary/terms"
    headers = _auth_headers(owner)

    for query, expected_terms in (
        ("azure cloud", ["青云剑"]),
        ("IRONBLADE", ["IronBlade"]),
        ("100%", ["100% Pure"]),
        ("fifty_percent", ["100% Pure"]),
        ("percent\\ratio", ["100% Pure"]),
    ):
        response = client.get(url, params={"search": query}, headers=headers)
        assert response.status_code == status.HTTP_200_OK
        payload = response.json()
        assert payload["count"] == len(expected_terms)
        assert [row["term"] for row in payload["rows"]] == expected_terms


def test_create_glossary_memory_resolves_latest_chapter_content_when_omitted(
    client: TestClient,
    test_db: Session,
    novel_permission_scenario: DatabaseScenario,
) -> None:
    owner = novel_permission_scenario.users["owner"]
    novel = novel_permission_scenario.novels["put"]
    chapter = novel_permission_scenario.chapters["public"]
    latest_content = novel_permission_scenario.contents["public_v2"]
    other_novel_chapter = novel_permission_scenario.chapters["restricted"]

    memory_group = MemoryGroup(memory_group_name="Glossary", novel_id=novel.novel_id, memory_language="zh")
    empty_chapter = Chapter(chapter_num=2, chapter_title="Empty Ch2", novel_id=novel.novel_id)
    test_db.add_all([memory_group, empty_chapter])
    test_db.flush()

    term = GlossaryTerm(memory_group_id=memory_group.memory_group_id, term="Alpha")
    test_db.add(term)
    test_db.commit()

    url = f"/memory-groups/{memory_group.memory_group_id}/glossary/memories"
    headers = _auth_headers(owner)

    response = client.post(
        url,
        json={
            "chapterId": str(chapter.chapter_id),
            "memoryType": "fact",
            "memoryContent": "Alpha arrived at the gate.",
            "termIds": [str(term.term_id)],
        },
        headers=headers,
    )
    assert response.status_code == status.HTTP_200_OK
    payload = response.json()
    assert payload["memory"]["memoryStartNum"] == chapter.chapter_num
    assert payload["memory"]["memoryContent"] == "Alpha arrived at the gate."
    assert [row["termId"] for row in payload["terms"]] == [str(term.term_id)]

    saved_memory = test_db.get(Memory, UUID(payload["memory"]["memoryId"]))
    assert saved_memory is not None
    assert saved_memory.memory_observed_in == latest_content.chapter_content_id

    no_content_response = client.post(
        url,
        json={
            "chapterId": str(empty_chapter.chapter_id),
            "memoryType": "fact",
            "memoryContent": "Should fail without content.",
            "termIds": [str(term.term_id)],
        },
        headers=headers,
    )
    assert no_content_response.status_code == status.HTTP_404_NOT_FOUND

    wrong_novel_response = client.post(
        url,
        json={
            "chapterId": str(other_novel_chapter.chapter_id),
            "memoryType": "fact",
            "memoryContent": "Should fail for another novel.",
            "termIds": [str(term.term_id)],
        },
        headers=headers,
    )
    assert wrong_novel_response.status_code == status.HTTP_404_NOT_FOUND
