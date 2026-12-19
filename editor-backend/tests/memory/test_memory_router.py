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
from src.memory.types import Creator, ReviewStatus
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


def test_glossary_endpoints_embed_term_translation_or_null(
    client: TestClient,
    test_db: Session,
    novel_permission_scenario: DatabaseScenario,
) -> None:
    owner = novel_permission_scenario.users["owner"]
    novel = novel_permission_scenario.novels["put"]
    chapter = novel_permission_scenario.chapters["public"]

    memory_group = MemoryGroup(memory_group_name="Embedded translations", novel_id=novel.novel_id, memory_language="zh")
    test_db.add(memory_group)
    test_db.flush()

    translated_term = GlossaryTerm(memory_group_id=memory_group.memory_group_id, term="青云剑")
    untranslated_term = GlossaryTerm(memory_group_id=memory_group.memory_group_id, term="玄铁盾")
    test_db.add_all([translated_term, untranslated_term])
    test_db.flush()

    test_db.add(
        TermTranslation(
            term_id=translated_term.term_id,
            translation="Azure Cloud Sword",
            creator_type=Creator.USER,
            review_status=ReviewStatus.APPROVED,
        )
    )
    test_db.commit()

    base_url = f"/memory-groups/{memory_group.memory_group_id}/glossary"
    headers = _auth_headers(owner)

    create_response = client.post(
        f"{base_url}/memories",
        json={
            "chapterId": str(chapter.chapter_id),
            "memoryType": "fact",
            "memoryContent": "Both relics belong to the sect.",
            "termIds": [str(translated_term.term_id), str(untranslated_term.term_id)],
        },
        headers=headers,
    )
    assert create_response.status_code == status.HTTP_200_OK
    created_payload = create_response.json()
    memory_id = created_payload["memory"]["memoryId"]

    def assert_embedded_translations(terms_payload: list[dict]) -> None:
        by_id = {row["termId"]: row for row in terms_payload}
        assert set(by_id) == {str(translated_term.term_id), str(untranslated_term.term_id)}

        embedded = by_id[str(translated_term.term_id)]["translation"]
        assert embedded is not None
        assert embedded["termId"] == str(translated_term.term_id)
        assert embedded["translation"] == "Azure Cloud Sword"
        assert embedded["reviewStatus"] == "approved"
        assert embedded["creatorType"] == "user"
        assert embedded["createdAt"] is not None
        assert embedded["updatedAt"] is not None

        assert by_id[str(untranslated_term.term_id)]["translation"] is None

    assert_embedded_translations(created_payload["terms"])

    terms_response = client.get(f"{base_url}/terms", headers=headers)
    assert terms_response.status_code == status.HTTP_200_OK
    assert_embedded_translations(terms_response.json()["rows"])

    term_memories_response = client.get(f"{base_url}/terms/{translated_term.term_id}/memories", headers=headers)
    assert term_memories_response.status_code == status.HTTP_200_OK
    term_memories_rows = term_memories_response.json()["rows"]
    assert len(term_memories_rows) == 1
    assert_embedded_translations(term_memories_rows[0]["terms"])

    memory_terms_response = client.get(f"{base_url}/memories/{memory_id}/terms", headers=headers)
    assert memory_terms_response.status_code == status.HTTP_200_OK
    assert_embedded_translations(memory_terms_response.json())
