import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.auth.models import User
from src.auth.utils import create_user_access_token
from src.autolabels.constants import AutoLabelProgress, AutoLabelRunStatus, NerSyncStatus
from src.autolabels.models import AutoLabel, AutoLabelRun
from src.autolabels.ner.catalog import NerModelCatalogCache
from src.autolabels.ner.client import NerClient
from src.autolabels.router import get_ner_catalog, get_ner_client, get_run_dispatcher
from src.main import app
from test_support.test_data.scenarios import DatabaseScenario

_CLUENER_SCHEMA: dict[str, Any] = {
    "$defs": {"SepPriority": {"enum": [1, 2, 3], "type": "integer"}},
    "additionalProperties": False,
    "properties": {
        "chunkSize": {"default": 500, "exclusiveMinimum": 0, "maximum": 512, "type": "integer"},
        "separators": {
            "additionalProperties": {"$ref": "#/$defs/SepPriority"},
            "propertyNames": {"maxLength": 1, "minLength": 1, "type": "string"},
            "type": "object",
        },
        "forceChunk": {"default": False, "type": "boolean"},
    },
    "type": "object",
}

_MODELS_PAYLOAD: dict[str, Any] = {
    "models": [
        {"name": "cluener", "label": "CLUENER", "description": "Chinese NER", "paramsSchema": _CLUENER_SCHEMA},
        {
            "name": "do_nothing",
            "label": "Do Nothing",
            "description": "No-op",
            "paramsSchema": {"additionalProperties": False, "properties": {}, "type": "object"},
        },
    ]
}


@dataclass
class _RecordingRunDispatcher:
    submitted: list[uuid.UUID] = field(default_factory=list)
    synced: list[tuple[uuid.UUID, timedelta | None]] = field(default_factory=list)

    async def aenqueue_submit(self, run_id: uuid.UUID) -> None:
        self.submitted.append(run_id)

    async def aenqueue_sync(self, run_id: uuid.UUID, *, delay: timedelta | None = None) -> None:
        self.synced.append((run_id, delay))


@pytest.fixture
def ner_router_deps(client: TestClient):
    del client
    dispatcher = _RecordingRunDispatcher()
    control_calls: list[tuple[str, str]] = []
    control_status = {"code": 200}

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/models":
            return httpx2.Response(200, json=_MODELS_PAYLOAD, headers={"ETag": '"test-etag"'})
        if request.method == "POST" and request.url.path.startswith("/batches/"):
            control_calls.append((request.method, request.url.path))
            if control_status["code"] != 200:
                return httpx2.Response(control_status["code"], json={"detail": "ner error"})
            batch_id = request.url.path.split("/")[2]
            action = request.url.path.split("/")[3]
            derived = {"pause": "paused", "resume": "running", "cancel": "cancelled"}[action]
            now_iso = datetime.now(UTC).isoformat()
            return httpx2.Response(
                200,
                json={
                    "batchId": batch_id,
                    "status": derived,
                    "pending": 1,
                    "running": 0,
                    "done": 0,
                    "failed": 0,
                    "cancelled": 0,
                    "total": 1,
                    "createdAt": now_iso,
                    "updatedAt": now_iso,
                },
            )
        return httpx2.Response(404)

    ner_client = NerClient(base_url="http://ner-api.test", transport=httpx2.MockTransport(handler))
    catalog = NerModelCatalogCache(ner_client)
    app.dependency_overrides[get_ner_client] = lambda: ner_client
    app.dependency_overrides[get_ner_catalog] = lambda: catalog
    app.dependency_overrides[get_run_dispatcher] = lambda: dispatcher
    yield dispatcher, control_calls, control_status
    app.dependency_overrides.pop(get_ner_client, None)
    app.dependency_overrides.pop(get_ner_catalog, None)
    app.dependency_overrides.pop(get_run_dispatcher, None)


def _auth_headers(user: User) -> dict[str, str]:
    token = create_user_access_token(user, timedelta(minutes=30))
    return {"Authorization": f"Bearer {token}"}


def test_read_autolabel_runs_and_items(
    client: TestClient,
    xianxia_autolabels_scenario: DatabaseScenario,
) -> None:
    s = xianxia_autolabels_scenario
    novel = s.novels["novel"]
    user = s.users["owner"]
    headers = _auth_headers(user)
    run = s.autolabel_runs["cluener"]
    autolabel = s.autolabels["xianxia-source-chapter-0001"]

    runs_resp = client.get(f"/auto-label-runs?novelId={novel.novel_id}", headers=headers)
    assert runs_resp.status_code == status.HTTP_200_OK
    runs_payload = runs_resp.json()
    assert len(runs_payload) >= 1
    assert runs_payload[0]["modelName"] == "cluener"
    assert runs_payload[0]["status"] == "complete"
    assert "nerSyncStatus" not in runs_payload[0]
    assert "runId" in runs_payload[0] and "novelId" in runs_payload[0]

    mine_resp = client.get(f"/auto-label-runs?novelId={novel.novel_id}&mine=true", headers=headers)
    assert mine_resp.status_code == status.HTTP_200_OK
    assert all(entry["triggeredBy"] == str(user.user_id) for entry in mine_resp.json())

    item_resp = client.get(f"/auto-labels/{autolabel.auto_label_id}", headers=headers)
    assert item_resp.status_code == status.HTTP_200_OK
    item = item_resp.json()
    assert item["autoLabelId"] == str(autolabel.auto_label_id)
    assert item["runId"] == str(autolabel.run_id)
    assert item["autoLabelStatus"] == "done"
    assert isinstance(item["autoLabelData"], list) and len(item["autoLabelData"]) > 0

    assert client.get(f"/auto-labels/{uuid.uuid4()}", headers=headers).status_code == status.HTTP_404_NOT_FOUND

    by_run_resp = client.get(f"/auto-label-runs/{run.run_id}/auto-labels", headers=headers)
    assert by_run_resp.status_code == status.HTTP_200_OK
    by_run = by_run_resp.json()
    assert len(by_run) == len(s.autolabels)
    assert all(
        entry["autoLabelMeta"]["runId"] == str(run.run_id) and entry["autoLabelMeta"]["autoLabelStatus"] == "done"
        for entry in by_run
    )

    range_resp = client.get(f"/auto-label-runs/{run.run_id}/auto-labels?start=1&end=2", headers=headers)
    assert range_resp.status_code == status.HTTP_200_OK
    assert len(range_resp.json()) == 1


def test_create_autolabels_and_request_cache(
    client: TestClient,
    ner_router_deps: tuple[_RecordingRunDispatcher, list[tuple[str, str]], dict[str, int]],
    xianxia_scenario: DatabaseScenario,
) -> None:
    dispatcher, _, _ = ner_router_deps
    novel = xianxia_scenario.novels["novel"]
    user = xianxia_scenario.users["owner"]
    chapter_ids = [chapter.chapter_id for key, chapter in xianxia_scenario.chapters.items() if key.startswith("novel:")]
    assert len(chapter_ids) > 0

    body = {
        "novelId": str(novel.novel_id),
        "chapterIds": [str(cid) for cid in chapter_ids],
        "modelName": "cluener",
        "params": {},
    }
    request_key = uuid.uuid4()
    response = client.post(
        f"/auto-labels?requestKey={request_key}",
        json=body,
        headers=_auth_headers(user),
    )
    assert response.status_code == status.HTTP_200_OK
    payload = response.json()

    run = payload["run"]
    assert run["modelName"] == "cluener"
    assert run["status"] == "active"
    assert run["novelId"] == str(novel.novel_id)
    assert run["triggeredBy"] == str(user.user_id)
    assert len(payload["autolabels"]) == len(chapter_ids)
    assert dispatcher.submitted == [uuid.UUID(run["runId"])]

    cached_response = client.get(f"/cached/{request_key}", headers=_auth_headers(user))
    assert cached_response.status_code == status.HTTP_200_OK
    cached_payload = cached_response.json()
    assert cached_payload["status"] == "success"
    assert cached_payload["status_code"] == status.HTTP_200_OK
    assert cached_payload["response"] == payload
    assert cached_payload["error"] is None


def test_create_autolabels_scoping_and_permissions(
    client: TestClient,
    ner_router_deps: tuple[_RecordingRunDispatcher, list[tuple[str, str]], dict[str, int]],
    test_db: Session,
    novel_permission_scenario: DatabaseScenario,
) -> None:
    del ner_router_deps
    s = novel_permission_scenario
    public_novel = s.novels["put"]
    public_chapter = s.chapters["public"]
    run_count_before = test_db.query(AutoLabelRun).count()

    for denied_user in (s.users["other"], s.users["admin"]):
        denied = client.post(
            "/auto-labels",
            json={"novelId": str(public_novel.novel_id), "modelName": "cluener", "params": {}},
            headers=_auth_headers(denied_user),
        )
        assert denied.status_code == status.HTTP_404_NOT_FOUND
        assert test_db.query(AutoLabelRun).count() == run_count_before

    scoped = client.post(
        "/auto-labels",
        json={"novelId": str(public_novel.novel_id), "modelName": "cluener", "params": {}},
        headers=_auth_headers(s.users["owner"]),
    )
    assert scoped.status_code == status.HTTP_200_OK
    assert scoped.json()["run"]["novelId"] == str(public_novel.novel_id)
    assert [entry["chapterId"] for entry in scoped.json()["autolabels"]] == [str(public_chapter.chapter_id)]

    viewer_novel = s.novels["ov"]
    viewer_content = s.contents["owner_viewer_v1"]
    run_count_before_viewer = test_db.query(AutoLabelRun).count()
    viewer_resp = client.post(
        "/auto-labels",
        json={
            "novelId": str(viewer_novel.novel_id),
            "chapterIds": [str(viewer_content.chapter_id)],
            "modelName": "cluener",
            "params": {},
        },
        headers=_auth_headers(s.users["other"]),
    )
    assert viewer_resp.status_code == status.HTTP_404_NOT_FOUND
    assert test_db.query(AutoLabelRun).count() == run_count_before_viewer

    editor_novel = s.novels["oe"]
    editor_content = s.contents["owner_editor_v1"]
    editor_resp = client.post(
        "/auto-labels",
        json={
            "novelId": str(editor_novel.novel_id),
            "chapterIds": [str(editor_content.chapter_id)],
            "modelName": "cluener",
            "params": {},
        },
        headers=_auth_headers(s.users["other"]),
    )
    assert editor_resp.status_code == status.HTTP_200_OK
    assert [entry["chapterId"] for entry in editor_resp.json()["autolabels"]] == [str(editor_content.chapter_id)]


def test_pause_resume_and_cancel_autolabel_run_endpoints(
    client: TestClient,
    ner_router_deps: tuple[_RecordingRunDispatcher, list[tuple[str, str]], dict[str, int]],
    test_db: Session,
    xianxia_scenario: DatabaseScenario,
) -> None:
    dispatcher, control_calls, control_status = ner_router_deps
    novel = xianxia_scenario.novels["novel"]
    headers = _auth_headers(xianxia_scenario.users["owner"])

    # 1. Pause & resume an unsent (pending) run without calling ner-api.
    created = client.post(
        "/auto-labels",
        json={"novelId": str(novel.novel_id), "modelName": "do_nothing", "params": {}},
        headers=headers,
    )
    assert created.status_code == status.HTTP_200_OK
    run_id = uuid.UUID(created.json()["run"]["runId"])
    dispatcher.submitted.clear()

    paused = client.post(f"/auto-label-runs/{run_id}/pause", headers=headers)
    assert paused.status_code == status.HTTP_200_OK
    assert paused.json()["status"] == "paused"
    assert control_calls == []
    assert client.post(f"/auto-label-runs/{run_id}/pause", headers=headers).status_code == status.HTTP_409_CONFLICT

    resumed = client.post(f"/auto-label-runs/{run_id}/resume", headers=headers)
    assert resumed.status_code == status.HTTP_200_OK
    assert resumed.json()["status"] == "active"
    assert dispatcher.submitted == [run_id]
    assert control_calls == []

    # 2. Cancel an unsent unclaimed run resolves locally without enqueueing submit.
    dispatcher.submitted.clear()
    cancelled = client.post(f"/auto-label-runs/{run_id}/cancel", headers=headers)
    assert cancelled.status_code == status.HTTP_200_OK
    assert cancelled.json()["status"] == "cancelled"
    assert dispatcher.submitted == []
    test_db.expire_all()
    cancelled_row = test_db.get(AutoLabelRun, run_id)
    assert cancelled_row is not None and cancelled_row.ner_sync_status == NerSyncStatus.DONE
    items = test_db.query(AutoLabel).filter(AutoLabel.run_id == run_id).all()
    assert all(item.auto_label_status == AutoLabelProgress.FAILED for item in items)

    # 3. Pause, resume, and cancel a running run with a ner_batch_id.
    created2 = client.post(
        "/auto-labels",
        json={"novelId": str(novel.novel_id), "modelName": "do_nothing", "params": {}},
        headers=headers,
    )
    run2_id = uuid.UUID(created2.json()["run"]["runId"])
    batch_id = uuid.uuid4()
    run2 = test_db.get(AutoLabelRun, run2_id)
    assert run2 is not None
    run2.ner_batch_id = batch_id
    run2.ner_sync_status = NerSyncStatus.RUNNING
    test_db.commit()

    # If ner-api is down during pause -> 503 and DB stays active.
    control_status["code"] = 503
    failed_pause = client.post(f"/auto-label-runs/{run2_id}/pause", headers=headers)
    assert failed_pause.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    test_db.expire_all()
    refreshed2 = test_db.get(AutoLabelRun, run2_id)
    assert refreshed2 is not None and refreshed2.status == AutoLabelRunStatus.ACTIVE

    control_status["code"] = 200
    control_calls.clear()
    dispatcher.synced.clear()

    ok_pause = client.post(f"/auto-label-runs/{run2_id}/pause", headers=headers)
    assert ok_pause.status_code == status.HTTP_200_OK
    assert ok_pause.json()["status"] == "paused"
    assert control_calls == [("POST", f"/batches/{batch_id}/pause")]

    ok_resume = client.post(f"/auto-label-runs/{run2_id}/resume", headers=headers)
    assert ok_resume.status_code == status.HTTP_200_OK
    assert ok_resume.json()["status"] == "active"
    assert control_calls[-1] == ("POST", f"/batches/{batch_id}/resume")
    assert dispatcher.synced == [(run2_id, None)]

    # Cancel still succeeds locally even if ner-api is unreachable.
    control_status["code"] = 503
    ok_cancel = client.post(f"/auto-label-runs/{run2_id}/cancel", headers=headers)
    assert ok_cancel.status_code == status.HTTP_200_OK
    assert ok_cancel.json()["status"] == "cancelled"
    test_db.expire_all()
    cancelled_row2 = test_db.get(AutoLabelRun, run2_id)
    assert cancelled_row2 is not None and cancelled_row2.ner_sync_status == NerSyncStatus.DONE
    assert client.post(f"/auto-label-runs/{run2_id}/resume", headers=headers).status_code == status.HTTP_409_CONFLICT
