from datetime import datetime, timedelta
from uuid import UUID

from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.auth.models import User
from src.auth.utils import create_user_access_token
from src.main import app
from src.memory.agent.types import MODEL_NAMES
from src.memory.exceptions import MemoryAgentEnqueueFailedException
from src.memory.models import MemoryGroup
from test_support.memory import RecordingMemoryAgentDispatcher
from test_support.test_data.scenarios import DatabaseScenario


def _auth_headers(user: User) -> dict[str, str]:
    token = create_user_access_token(user, timedelta(minutes=30))
    return {"Authorization": f"Bearer {token}"}


def _create_group(db: Session, scenario: DatabaseScenario, novel_key: str) -> MemoryGroup:
    group = MemoryGroup(
        memory_group_name=f"{novel_key} memory",
        novel_id=scenario.novels[novel_key].novel_id,
        memory_language="zh",
    )
    db.add(group)
    db.commit()
    return group


def _create_job(client: TestClient, user: User, memory_group_id: UUID):
    return client.post(
        "/memory-agent/jobs",
        headers=_auth_headers(user),
        json={
            "memoryGroupId": str(memory_group_id),
            "startChapterNum": None,
            "endChapterNum": None,
            "config": {
                "recordMemories": True,
                "recordModel": "deepseek:deepseek-v4-flash-low",
                "trackSummaries": False,
                "trackTerms": False,
                "trackDefinitions": False,
                "trackArtifacts": False,
                "trackRelations": False,
                "trackAliases": False,
                "trackEvents": False,
                "trackGender": False,
                "trackGenderPerceptions": False,
                "trackGenderTransformations": False,
                "trackCharacterAttributes": False,
                "trackAppearance": False,
                "trackCultivation": False,
                "trackImpersonation": False,
                "summarizeConventions": False,
                "translateTerms": False,
            },
        },
    )


def test_memory_agent_router_exposes_job_form_spec(
    client: TestClient,
    novel_permission_scenario: DatabaseScenario,
) -> None:
    assert client.get("/memory-agent/jobs/form-spec").status_code == status.HTTP_401_UNAUTHORIZED

    response = client.get(
        "/memory-agent/jobs/form-spec",
        headers=_auth_headers(novel_permission_scenario.users["owner"]),
    )

    assert response.status_code == status.HTTP_200_OK
    form_spec = response.json()
    defaults = form_spec["defaults"]
    assert defaults["recordMemories"] is True
    assert defaults["recordModel"] == "deepseek:deepseek-v4-flash-low"
    assert defaults["summarizeConventions"] is True
    assert defaults["conventionsModel"] == "deepseek:deepseek-v4-flash-low"
    assert defaults["translateTerms"] is True
    assert defaults["translationModel"] == "deepseek:deepseek-v4-flash-low"
    assert defaults["includeConventions"] is True

    record_node = form_spec["nodes"][0]
    assert record_node["id"] == "recordMemories"
    model_select = record_node["children"][0]
    assert [option["value"] for option in model_select["options"]] == list(MODEL_NAMES)
    presets_node = record_node["children"][1]
    assert [preset["id"] for preset in presets_node["presets"]] == [
        "standard",
        "cultivation",
        "gender-bend",
        "full",
    ]


def test_memory_agent_router_exposes_authenticated_job_progress_and_dispatch(
    client: TestClient,
    test_db: Session,
    novel_permission_scenario: DatabaseScenario,
    recording_memory_agent_dispatcher: RecordingMemoryAgentDispatcher,
) -> None:
    group = _create_group(test_db, novel_permission_scenario, "oe")
    editor = novel_permission_scenario.users["other"]
    headers = _auth_headers(editor)

    response = _create_job(client, editor, group.memory_group_id)

    assert response.status_code == status.HTTP_201_CREATED
    job = response.json()
    memory_job_id = UUID(job["memoryJobId"])
    assert job["memoryGroupId"] == str(group.memory_group_id)
    # Stored as written (V1); responses use the latest version.
    assert job["jobParams"] == {
        "version": 3,
        "stages": [{"stageName": "record_memories", "modelName": "deepseek:deepseek-v4-flash-low", "toolsets": {}}],
    }
    assert client.get(f"/memory-agent/jobs/{memory_job_id}").status_code == status.HTTP_401_UNAUTHORIZED

    jobs_response = client.get(
        "/memory-agent/jobs",
        params={"memoryGroupId": str(group.memory_group_id)},
        headers=headers,
    )
    assert jobs_response.status_code == status.HTTP_200_OK
    assert [item["memoryJobId"] for item in jobs_response.json()] == [str(memory_job_id)]

    summaries_response = client.get(
        "/memory-agent/job-summaries",
        params={"memoryGroupId": str(group.memory_group_id)},
        headers=headers,
    )
    assert summaries_response.status_code == status.HTTP_200_OK
    summaries = summaries_response.json()
    datetime.fromisoformat(summaries["serverTime"])
    assert summaries["summaries"] == [
        {
            "job": job,
            "taskCounts": {
                "pending": 1,
                "processing": 0,
                "completed": 0,
                "failed": 0,
            },
            "isClaimed": False,
        }
    ]
    summary_response = client.get(
        f"/memory-agent/job-summaries/{memory_job_id}",
        headers=headers,
    )
    assert summary_response.status_code == status.HTTP_200_OK
    summary = summary_response.json()
    datetime.fromisoformat(summary["serverTime"])
    assert summary["summary"] == summaries["summaries"][0]

    tasks_response = client.get(f"/memory-agent/jobs/{memory_job_id}/tasks", headers=headers)
    assert tasks_response.status_code == status.HTTP_200_OK
    task_page = tasks_response.json()
    assert task_page["count"] == 1
    assert task_page["rows"][0]["taskStatus"] == "pending"
    chapter_id = UUID(task_page["rows"][0]["chapterId"])

    assert (
        client.post(f"/memory-agent/jobs/{memory_job_id}/start", headers=headers).status_code
        == status.HTTP_202_ACCEPTED
    )
    assert (
        client.post(
            f"/memory-agent/jobs/{memory_job_id}/tasks/{chapter_id}/start",
            headers=headers,
        ).status_code
        == status.HTTP_202_ACCEPTED
    )
    assert recording_memory_agent_dispatcher.jobs == [memory_job_id]
    assert recording_memory_agent_dispatcher.tasks == [(memory_job_id, chapter_id, 0)]


def test_memory_agent_openapi_keeps_toolset_names_and_configs_opaque() -> None:
    openapi = app.openapi()
    schemas = openapi["components"]["schemas"]

    assert "ParsedToolsets" not in schemas
    assert "ToolsetName" not in schemas
    assert "MemoryJobUIConfig" in schemas
    assert "FormSpec" in schemas


def test_memory_agent_router_maps_access_state_and_publication_failures(
    client: TestClient,
    test_db: Session,
    novel_permission_scenario: DatabaseScenario,
    recording_memory_agent_dispatcher: RecordingMemoryAgentDispatcher,
) -> None:
    group = _create_group(test_db, novel_permission_scenario, "ov")
    owner = novel_permission_scenario.users["owner"]
    viewer = novel_permission_scenario.users["other"]

    assert _create_job(client, viewer, group.memory_group_id).status_code == status.HTTP_404_NOT_FOUND
    created = _create_job(client, owner, group.memory_group_id)
    assert created.status_code == status.HTTP_201_CREATED
    memory_job_id = UUID(created.json()["memoryJobId"])
    task_page = client.get(
        f"/memory-agent/jobs/{memory_job_id}/tasks",
        headers=_auth_headers(owner),
    ).json()
    chapter_id = UUID(task_page["rows"][0]["chapterId"])

    retry_response = client.post(
        f"/memory-agent/jobs/{memory_job_id}/tasks/{chapter_id}/retry",
        headers=_auth_headers(owner),
    )
    assert retry_response.status_code == status.HTTP_409_CONFLICT

    recording_memory_agent_dispatcher.enqueue_error = MemoryAgentEnqueueFailedException("broker unavailable")
    start_response = client.post(
        f"/memory-agent/jobs/{memory_job_id}/start",
        headers=_auth_headers(owner),
    )
    assert start_response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert start_response.json() == {"detail": "broker unavailable"}


def test_stage_controls_retry_only_naming_and_preserve_permissions(
    client: TestClient,
    test_db: Session,
    novel_permission_scenario: DatabaseScenario,
    recording_memory_agent_dispatcher: RecordingMemoryAgentDispatcher,
) -> None:
    from sqlalchemy import update

    from src.memory.models import MemoryChapterTask
    from src.memory.types import JobStatus

    group = _create_group(test_db, novel_permission_scenario, "ov")
    owner = novel_permission_scenario.users["owner"]
    viewer = novel_permission_scenario.users["other"]
    response = client.post(
        "/memory-agent/jobs",
        headers=_auth_headers(owner),
        json={
            "memoryGroupId": str(group.memory_group_id),
            "config": {
                "recordMemories": True,
                "recordModel": "deepseek:deepseek-v4-flash-low",
                "trackSummaries": False,
                "trackTerms": False,
                "trackDefinitions": False,
                "trackRelations": False,
                "trackAliases": False,
                "trackEvents": False,
                "trackGender": False,
                "trackCharacterAttributes": False,
                "summarizeConventions": False,
                "translateTerms": True,
                "translationModel": "deepseek:deepseek-v4-flash-low",
                "includeConventions": False,
            },
        },
    )
    assert response.status_code == 201
    job_id = UUID(response.json()["memoryJobId"])
    tasks = client.get(f"/memory-agent/jobs/{job_id}/tasks", headers=_auth_headers(owner)).json()
    assert [row["stageNum"] for row in tasks["rows"]] == [0, 1]
    assert all("stageName" not in row for row in tasks["rows"])
    chapter_id = UUID(tasks["rows"][0]["chapterId"])
    url = f"/memory-agent/jobs/{job_id}/tasks/{chapter_id}"
    assert client.post(url + "/start", params={"stageNum": 1}, headers=_auth_headers(owner)).status_code == 409
    test_db.execute(
        update(MemoryChapterTask)
        .where(
            MemoryChapterTask.memory_job_id == job_id,
            MemoryChapterTask.stage_num == 0,
        )
        .values(task_status=JobStatus.COMPLETED)
    )
    test_db.execute(
        update(MemoryChapterTask)
        .where(
            MemoryChapterTask.memory_job_id == job_id,
            MemoryChapterTask.stage_num == 1,
        )
        .values(task_status=JobStatus.FAILED)
    )
    test_db.commit()
    assert client.post(url + "/retry", params={"stageNum": 1}, headers=_auth_headers(viewer)).status_code == 404
    retried = client.post(url + "/retry", params={"stageNum": 1}, headers=_auth_headers(owner))
    assert retried.status_code == 202
    assert retried.json()["stageNum"] == 1 and retried.json()["taskStatus"] == "pending"
    assert recording_memory_agent_dispatcher.tasks == [(job_id, chapter_id, 1)]
    recording = client.get(url, params={"stageNum": 0}, headers=_auth_headers(owner)).json()
    assert recording["taskStatus"] == "completed"


def test_memory_tasks_status_filter_and_retry_failed_endpoint(
    client: TestClient,
    test_db: Session,
    novel_permission_scenario: DatabaseScenario,
    recording_memory_agent_dispatcher: RecordingMemoryAgentDispatcher,
) -> None:
    import uuid

    from sqlalchemy import func, update

    from src.memory.models import MemoryChapterTask, MemoryJob
    from src.memory.types import JobStatus
    from src.novels.models import Chapter

    group = _create_group(test_db, novel_permission_scenario, "ov")
    owner = novel_permission_scenario.users["owner"]
    viewer = novel_permission_scenario.users["other"]
    first = novel_permission_scenario.chapters["owner_viewer"]
    second = Chapter(chapter_num=first.chapter_num + 1, chapter_title="Second", novel_id=first.novel_id)
    third = Chapter(chapter_num=first.chapter_num + 2, chapter_title="Third", novel_id=first.novel_id)
    test_db.add_all([second, third])
    test_db.commit()

    created = _create_job(client, owner, group.memory_group_id)
    assert created.status_code == status.HTTP_201_CREATED
    job_id = UUID(created.json()["memoryJobId"])

    # No failed tasks yet -> 409.
    no_failed = client.post(f"/memory-agent/jobs/{job_id}/retry-failed", headers=_auth_headers(owner))
    assert no_failed.status_code == status.HTTP_409_CONFLICT

    test_db.execute(
        update(MemoryChapterTask)
        .where(MemoryChapterTask.memory_job_id == job_id, MemoryChapterTask.chapter_id == first.chapter_id)
        .values(task_status=JobStatus.COMPLETED)
    )
    test_db.execute(
        update(MemoryChapterTask)
        .where(
            MemoryChapterTask.memory_job_id == job_id,
            MemoryChapterTask.chapter_id.in_((second.chapter_id, third.chapter_id)),
        )
        .values(task_status=JobStatus.FAILED)
    )
    test_db.commit()

    # Status filter returns only matching tasks and matching count.
    failed_page = client.get(
        f"/memory-agent/jobs/{job_id}/tasks",
        params={"status": "failed"},
        headers=_auth_headers(viewer),
    )
    assert failed_page.status_code == status.HTTP_200_OK
    assert failed_page.json()["count"] == 2
    assert [row["chapterId"] for row in failed_page.json()["rows"]] == [
        str(second.chapter_id),
        str(third.chapter_id),
    ]
    completed_page = client.get(
        f"/memory-agent/jobs/{job_id}/tasks",
        params={"status": "completed"},
        headers=_auth_headers(viewer),
    )
    assert completed_page.status_code == status.HTTP_200_OK
    assert completed_page.json()["count"] == 1
    assert [row["chapterId"] for row in completed_page.json()["rows"]] == [str(first.chapter_id)]

    # Viewer lacks edit permission -> 404.
    assert (
        client.post(f"/memory-agent/jobs/{job_id}/retry-failed", headers=_auth_headers(viewer)).status_code
        == status.HTTP_404_NOT_FOUND
    )

    # Actively claimed job -> 409.
    test_db.execute(
        update(MemoryJob)
        .where(MemoryJob.memory_job_id == job_id)
        .values(claim_token=uuid.uuid4(), claim_expires_at=func.now() + timedelta(minutes=5))
    )
    test_db.commit()
    claimed_resp = client.post(f"/memory-agent/jobs/{job_id}/retry-failed", headers=_auth_headers(owner))
    assert claimed_resp.status_code == status.HTTP_409_CONFLICT

    # Expired claim + enqueue failure -> 503 and tasks stay failed.
    test_db.execute(
        update(MemoryJob)
        .where(MemoryJob.memory_job_id == job_id)
        .values(claim_expires_at=func.now() - timedelta(seconds=5))
    )
    test_db.commit()
    recording_memory_agent_dispatcher.enqueue_error = MemoryAgentEnqueueFailedException("broker unavailable")
    failed_enqueue = client.post(f"/memory-agent/jobs/{job_id}/retry-failed", headers=_auth_headers(owner))
    assert failed_enqueue.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    still_failed = client.get(
        f"/memory-agent/jobs/{job_id}/tasks",
        params={"status": "failed"},
        headers=_auth_headers(owner),
    ).json()
    assert still_failed["count"] == 2

    # Successful retry-failed -> 202, resets all failed tasks to pending, enqueues job.
    recording_memory_agent_dispatcher.enqueue_error = None
    retried = client.post(f"/memory-agent/jobs/{job_id}/retry-failed", headers=_auth_headers(owner))
    assert retried.status_code == status.HTTP_202_ACCEPTED
    assert retried.json()["memoryJobId"] == str(job_id)
    assert recording_memory_agent_dispatcher.jobs == [job_id]

    pending_page = client.get(
        f"/memory-agent/jobs/{job_id}/tasks",
        params={"status": "pending"},
        headers=_auth_headers(owner),
    ).json()
    assert pending_page["count"] == 2
    assert [row["chapterId"] for row in pending_page["rows"]] == [
        str(second.chapter_id),
        str(third.chapter_id),
    ]
    assert (
        client.get(
            f"/memory-agent/jobs/{job_id}/tasks",
            params={"status": "completed"},
            headers=_auth_headers(owner),
        ).json()["count"]
        == 1
    )
