"""Router tests for novel endpoints."""

import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import status
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.auth.models import User
from src.auth.utils import create_user_access_token
from src.labels.models import Label, LabelData, LabelGroup
from src.main import app
from src.novels.constants import Role
from src.novels.models import Chapter, ChapterContent, Novel
from src.translations.models import TranslationBatch, TranslationJob, TranslationJobChapter
from test_support.test_data.scenarios import DatabaseScenario

STARFALL_UPLOAD_ARTIFACT = (
    Path(__file__).parents[1] / "test_data" / "artifacts" / "chapter-upload" / "v1" / "starfall.json"
)


def _auth_headers(user: User) -> dict[str, str]:
    token = create_user_access_token(user, timedelta(minutes=30))
    return {"Authorization": f"Bearer {token}"}


def _with_contributors_url(novel_id: uuid.UUID) -> str:
    return f"/novels/{novel_id}/with-contributors"


def _contributors(payload: dict[str, Any]) -> set[tuple[str, str, str]]:
    return {
        (entry["userId"], entry["novelId"], entry["contributorRole"])
        for entry in payload["users"]
        if isinstance(entry, dict)
    }


def _expected_contributors(novel: Novel, *users_and_roles: tuple[User, Role]) -> set[tuple[str, str, str]]:
    return {(str(user.user_id), str(novel.novel_id), role.value) for user, role in users_and_roles}


def _chapter_upload(chapters: list[dict[str, Any]]) -> dict[str, Any]:
    return {"chapters": chapters}


def _post_chapter_upload(
    client: TestClient,
    user: User,
    novel_id: uuid.UUID,
    document: dict[str, Any] | bytes,
    *,
    on_conflict: str | None = None,
) -> Response:
    content = document if isinstance(document, bytes) else json.dumps(document).encode()
    data = {"novelId": str(novel_id), "version": "v1"}
    if on_conflict is not None:
        data["onConflict"] = on_conflict
    return client.post(
        "/chapters/upload",
        data=data,
        files={"file": ("chapters.json", content, "application/json")},
        headers=_auth_headers(user),
    )


class TestReadNovelWithContributors:
    def test_owner_gets_private_novel_with_contributors(
        self, client: TestClient, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["oe"]

        response = client.get(
            _with_contributors_url(novel.novel_id), headers=_auth_headers(novel_access_scenario.users["owner"])
        )

        assert response.status_code == status.HTTP_200_OK
        payload = response.json()
        assert payload["novel"]["novelId"] == str(novel.novel_id)
        assert _contributors(payload) == _expected_contributors(
            novel,
            (novel_access_scenario.users["owner"], Role.OWNER),
            (novel_access_scenario.users["other"], Role.EDITOR),
        )

    def test_editor_gets_private_novel_with_contributors(
        self, client: TestClient, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["oe"]

        response = client.get(
            _with_contributors_url(novel.novel_id), headers=_auth_headers(novel_access_scenario.users["other"])
        )

        assert response.status_code == status.HTTP_200_OK
        payload = response.json()
        assert payload["novel"]["novelId"] == str(novel.novel_id)
        assert _contributors(payload) == _expected_contributors(
            novel,
            (novel_access_scenario.users["owner"], Role.OWNER),
            (novel_access_scenario.users["other"], Role.EDITOR),
        )

    def test_non_contributor_admin_cannot_get_private_novel_with_contributors(
        self, client: TestClient, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["oe"]

        response = client.get(
            _with_contributors_url(novel.novel_id), headers=_auth_headers(novel_access_scenario.users["admin"])
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_non_contributor_cannot_get_private_novel_with_contributors(
        self, client: TestClient, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["prt"]

        response = client.get(
            _with_contributors_url(novel.novel_id), headers=_auth_headers(novel_access_scenario.users["other"])
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_missing_novel_returns_404(self, client: TestClient, novel_access_scenario: DatabaseScenario) -> None:
        response = client.get(
            _with_contributors_url(uuid.uuid4()), headers=_auth_headers(novel_access_scenario.users["owner"])
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND


class TestCreateChaptersByUpload:
    def test_owner_uploads_chapters_and_initial_content_atomically(
        self, client: TestClient, test_db: Session, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["prt"]
        request = json.loads(STARFALL_UPLOAD_ARTIFACT.read_text(encoding="utf-8"))

        response = _post_chapter_upload(client, novel_access_scenario.users["owner"], novel.novel_id, request)

        assert response.status_code == status.HTTP_200_OK
        response_by_num = {chapter["chapterNum"]: chapter for chapter in response.json()}
        assert set(response_by_num) == {1, 2, 3, 4}
        assert response_by_num[1]["chapterTitle"] == "Chapter 1"
        assert "chapterIsPublic" not in response_by_num[1]

        chapters = test_db.scalars(
            select(Chapter).where(Chapter.novel_id == novel.novel_id).order_by(Chapter.chapter_num)
        ).all()
        assert [chapter.chapter_num for chapter in chapters] == [1, 2, 3, 4]

        contents = test_db.scalars(
            select(ChapterContent).where(ChapterContent.chapter_id.in_([chapter.chapter_id for chapter in chapters]))
        ).all()
        expected_texts = {chapter["chapterContentText"] for chapter in request["chapters"]}
        assert {content.chapter_content_text for content in contents} == expected_texts
        assert {content.chapter_content_version for content in contents} == {1}

    def test_duplicate_chapter_numbers_in_payload_return_validation_error_across_conflict_modes(
        self, client: TestClient, test_db: Session, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["prt"]
        request = _chapter_upload(
            [
                {"chapterNum": 201, "chapterContentText": "First duplicate."},
                {"chapterNum": 201, "chapterContentText": "Second duplicate."},
            ],
        )

        for mode in (None, "error", "skip", "replace"):
            response = _post_chapter_upload(
                client, novel_access_scenario.users["owner"], novel.novel_id, request, on_conflict=mode
            )
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

        assert (
            test_db.scalars(select(Chapter).where(Chapter.novel_id == novel.novel_id, Chapter.chapter_num == 201)).all()
            == []
        )

    def test_skip_mode_inserts_only_missing_chapters_and_handles_all_existing(
        self, client: TestClient, test_db: Session, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["prt"]
        owner = novel_access_scenario.users["owner"]

        initial = _post_chapter_upload(
            client,
            owner,
            novel.novel_id,
            _chapter_upload(
                [
                    {"chapterNum": 1, "chapterTitle": "Original 1", "chapterContentText": "Text 1"},
                    {"chapterNum": 2, "chapterTitle": "Original 2", "chapterContentText": "Text 2"},
                ]
            ),
        )
        assert initial.status_code == status.HTTP_200_OK
        initial_ids = {row["chapterNum"]: uuid.UUID(row["chapterId"]) for row in initial.json()}

        partial_skip = _post_chapter_upload(
            client,
            owner,
            novel.novel_id,
            _chapter_upload(
                [
                    {"chapterNum": 1, "chapterTitle": "Ignored 1", "chapterContentText": "New text 1"},
                    {"chapterNum": 2, "chapterTitle": "Ignored 2", "chapterContentText": "New text 2"},
                    {"chapterNum": 3, "chapterTitle": "New 3", "chapterContentText": "Text 3"},
                    {"chapterNum": 4, "chapterContentText": "Text 4"},
                ]
            ),
            on_conflict="skip",
        )
        assert partial_skip.status_code == status.HTTP_200_OK
        assert [row["chapterNum"] for row in partial_skip.json()] == [3, 4]

        chapters = test_db.scalars(
            select(Chapter).where(Chapter.novel_id == novel.novel_id).order_by(Chapter.chapter_num)
        ).all()
        assert [(c.chapter_num, c.chapter_title) for c in chapters] == [
            (1, "Original 1"),
            (2, "Original 2"),
            (3, "New 3"),
            (4, "Chapter 4"),
        ]
        assert chapters[0].chapter_id == initial_ids[1]
        assert chapters[1].chapter_id == initial_ids[2]

        ch1_contents = test_db.scalars(select(ChapterContent).where(ChapterContent.chapter_id == initial_ids[1])).all()
        assert [(c.chapter_content_version, c.chapter_content_text) for c in ch1_contents] == [(1, "Text 1")]

        all_existing = _post_chapter_upload(
            client,
            owner,
            novel.novel_id,
            _chapter_upload(
                [
                    {"chapterNum": 1, "chapterContentText": "Still ignored"},
                    {"chapterNum": 3, "chapterContentText": "Still ignored"},
                ]
            ),
            on_conflict="skip",
        )
        assert all_existing.status_code == status.HTTP_200_OK
        assert all_existing.json() == []

    def test_replace_mode_preserves_identity_versions_labels_titles_and_pinned_job_chapters(
        self, client: TestClient, test_db: Session, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["prt"]
        owner = novel_access_scenario.users["owner"]

        initial = _post_chapter_upload(
            client,
            owner,
            novel.novel_id,
            _chapter_upload(
                [
                    {"chapterNum": 1, "chapterTitle": "Original 1", "chapterContentText": "Hello world"},
                    {"chapterNum": 2, "chapterTitle": "Original 2", "chapterContentText": "Keep title"},
                ]
            ),
        )
        assert initial.status_code == status.HTTP_200_OK

        ch1 = test_db.scalar(select(Chapter).where(Chapter.novel_id == novel.novel_id, Chapter.chapter_num == 1))
        ch2 = test_db.scalar(select(Chapter).where(Chapter.novel_id == novel.novel_id, Chapter.chapter_num == 2))
        assert ch1 is not None and ch2 is not None
        ch1_v1 = test_db.scalar(select(ChapterContent).where(ChapterContent.chapter_id == ch1.chapter_id))
        assert ch1_v1 is not None
        ch1_id = ch1.chapter_id
        ch2_id = ch2.chapter_id
        ch1_v1_id = ch1_v1.chapter_content_id
        ch1_original_updated_at = ch1.updated_at

        label_group = LabelGroup(label_group_name="ner", novel_id=novel.novel_id)
        test_db.add(label_group)
        test_db.flush()
        label_data = LabelData(label_group_id=label_group.label_group_id, chapter_content_id=ch1_v1_id)
        test_db.add(label_data)
        test_db.flush()
        label = Label(
            label_data_id=label_data.label_data_id,
            label_word="Hello",
            label_start=0,
            label_end=5,
        )
        test_db.add(label)

        job = TranslationJob(novel_id=novel.novel_id, config={})
        test_db.add(job)
        test_db.flush()
        batch = TranslationBatch(job_id=job.job_id, batch_num=0)
        test_db.add(batch)
        test_db.flush()
        pinned = TranslationJobChapter(
            job_id=job.job_id,
            chapter_id=ch1_id,
            source_chapter_content_id=ch1_v1_id,
            batch_id=batch.batch_id,
            chapter_num=1,
        )
        test_db.add(pinned)
        test_db.commit()

        replaced = _post_chapter_upload(
            client,
            owner,
            novel.novel_id,
            _chapter_upload(
                [
                    {"chapterNum": 3, "chapterTitle": "Brand New 3", "chapterContentText": "Text 3"},
                    {"chapterNum": 2, "chapterContentText": "Replaced text 2"},
                    {"chapterNum": 1, "chapterTitle": "Updated 1", "chapterContentText": "Replaced text 1"},
                ]
            ),
            on_conflict="replace",
        )
        assert replaced.status_code == status.HTTP_200_OK
        payload = replaced.json()
        assert [(row["chapterNum"], row["chapterTitle"]) for row in payload] == [
            (1, "Updated 1"),
            (2, "Original 2"),
            (3, "Brand New 3"),
        ]
        assert uuid.UUID(payload[0]["chapterId"]) == ch1_id
        assert uuid.UUID(payload[1]["chapterId"]) == ch2_id

        test_db.expire_all()
        ch1_after = test_db.scalar(select(Chapter).where(Chapter.chapter_id == ch1_id))
        ch2_after = test_db.scalar(select(Chapter).where(Chapter.chapter_id == ch2_id))
        assert ch1_after is not None and ch2_after is not None
        assert ch1_after.chapter_title == "Updated 1"
        assert ch1_after.updated_at >= ch1_original_updated_at
        assert ch2_after.chapter_title == "Original 2"

        ch1_contents = test_db.scalars(
            select(ChapterContent)
            .where(ChapterContent.chapter_id == ch1_id)
            .order_by(ChapterContent.chapter_content_version)
        ).all()
        assert [(c.chapter_content_version, c.chapter_content_text) for c in ch1_contents] == [
            (1, "Hello world"),
            (2, "Replaced text 1"),
        ]

        # Old revision labels remain intact; replaced revision starts without ported offset labels.
        v1_labels = test_db.scalars(
            select(Label)
            .join(LabelData, LabelData.label_data_id == Label.label_data_id)
            .where(LabelData.chapter_content_id == ch1_v1_id)
        ).all()
        assert [row.label_word for row in v1_labels] == ["Hello"]
        v2_label_datas = test_db.scalars(
            select(LabelData).where(LabelData.chapter_content_id == ch1_contents[1].chapter_content_id)
        ).all()
        assert v2_label_datas == []

        # Pinned TranslationJobChapter row survives untouched.
        pinned_after = test_db.scalar(
            select(TranslationJobChapter).where(
                TranslationJobChapter.job_id == job.job_id,
                TranslationJobChapter.chapter_id == ch1_id,
            )
        )
        assert pinned_after is not None
        assert pinned_after.source_chapter_content_id == ch1_v1_id

        # Second replace increments chapter_content_version to 3.
        second_replace = _post_chapter_upload(
            client,
            owner,
            novel.novel_id,
            _chapter_upload([{"chapterNum": 1, "chapterContentText": "Third revision"}]),
            on_conflict="replace",
        )
        assert second_replace.status_code == status.HTTP_200_OK
        test_db.expire_all()
        ch1_versions = test_db.scalars(
            select(ChapterContent.chapter_content_version)
            .where(ChapterContent.chapter_id == ch1_id)
            .order_by(ChapterContent.chapter_content_version)
        ).all()
        assert ch1_versions == [1, 2, 3]

    def test_viewer_cannot_upload_chapters(
        self, client: TestClient, test_db: Session, novel_access_scenario: DatabaseScenario
    ) -> None:
        novel = novel_access_scenario.novels["ov"]
        request = _chapter_upload([{"chapterNum": 301, "chapterContentText": "Denied."}])

        response = _post_chapter_upload(client, novel_access_scenario.users["other"], novel.novel_id, request)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert (
            test_db.scalars(select(Chapter).where(Chapter.novel_id == novel.novel_id, Chapter.chapter_num == 301)).all()
            == []
        )

    def test_non_contributor_admin_cannot_upload_chapters(
        self, client: TestClient, novel_access_scenario: DatabaseScenario
    ) -> None:
        request = _chapter_upload([{"chapterNum": 401, "chapterContentText": "Denied."}])

        for novel_id in (novel_access_scenario.novels["prt"].novel_id, uuid.uuid4()):
            response = _post_chapter_upload(client, novel_access_scenario.users["admin"], novel_id, request)
            assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_empty_upload_returns_validation_error(
        self, client: TestClient, novel_access_scenario: DatabaseScenario
    ) -> None:
        response = _post_chapter_upload(
            client,
            novel_access_scenario.users["owner"],
            novel_access_scenario.novels["prt"].novel_id,
            _chapter_upload([]),
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        errors = response.json()["detail"]
        assert isinstance(errors, list) and len(errors) >= 1
        assert all("input" not in err and "url" not in err for err in errors)

    def test_invalid_json_upload_returns_validation_error_without_echoing_body(
        self, client: TestClient, novel_access_scenario: DatabaseScenario
    ) -> None:
        secret_snippet = "SECRET_UPLOAD_BODY_SHOULD_NOT_ECHO"
        response = _post_chapter_upload(
            client,
            novel_access_scenario.users["owner"],
            novel_access_scenario.novels["prt"].novel_id,
            f'{{"chapters": "{secret_snippet}'.encode(),
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
        assert secret_snippet not in response.text
        errors = response.json()["detail"]
        assert all("input" not in err and "url" not in err for err in errors)

    def test_bulk_upload_commits_and_rolls_back_atomically_on_existing_duplicate(
        self,
        client: TestClient,
        novel_access_scenario: DatabaseScenario,
    ) -> None:
        novel_id = novel_access_scenario.novels["prt"].novel_id
        owner = novel_access_scenario.users["owner"]

        ok_response = _post_chapter_upload(
            client,
            owner,
            novel_id,
            _chapter_upload([{"chapterNum": 600 + i, "chapterContentText": f"Body {i}"} for i in range(5)]),
        )
        assert ok_response.status_code == status.HTTP_200_OK
        assert [chapter["chapterNum"] for chapter in ok_response.json()] == [600, 601, 602, 603, 604]

        # A duplicate against an existing chapter rolls back the entire COPY transaction.
        conflict_response = _post_chapter_upload(
            client,
            owner,
            novel_id,
            _chapter_upload(
                [
                    {"chapterNum": 700, "chapterContentText": "New chapter 1"},
                    {"chapterNum": 701, "chapterContentText": "New chapter 2"},
                    {"chapterNum": 600, "chapterContentText": "Existing duplicate"},
                ]
            ),
        )
        assert conflict_response.status_code == status.HTTP_409_CONFLICT
        chapters_response = client.get("/chapters", params={"novelId": str(novel_id)}, headers=_auth_headers(owner))
        chapter_nums = {chapter["chapterNum"] for chapter in chapters_response.json()}
        assert 700 not in chapter_nums and 701 not in chapter_nums

    def test_missing_file_field_returns_validation_error(
        self, client: TestClient, novel_access_scenario: DatabaseScenario
    ) -> None:
        response = client.post(
            "/chapters/upload",
            data={"novelId": str(novel_access_scenario.novels["prt"].novel_id), "version": "v1"},
            headers=_auth_headers(novel_access_scenario.users["owner"]),
        )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    def test_openapi_contract_documents_upload_responses(self) -> None:
        openapi = app.openapi()
        operation = openapi["paths"]["/chapters/upload"]["post"]

        assert set(operation["responses"]) == {"200", "400", "401", "404", "409", "422"}
        for response_code in ("400", "401", "404", "409"):
            schema = operation["responses"][response_code]["content"]["application/json"]["schema"]
            assert schema == {"$ref": "#/components/schemas/DetailHTTPErrorResponse"}

        request_schema = operation["requestBody"]["content"]["multipart/form-data"]["schema"]
        schema_name = request_schema["$ref"].rsplit("/", maxsplit=1)[-1]
        multipart_schema = openapi["components"]["schemas"][schema_name]
        assert set(multipart_schema["required"]) == {"novelId", "version", "file"}
        assert multipart_schema["properties"]["version"]["const"] == "v1"
        assert multipart_schema["properties"]["onConflict"]["enum"] == ["error", "skip", "replace"]
        assert multipart_schema["properties"]["onConflict"]["default"] == "error"
