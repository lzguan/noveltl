import inspect
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx2
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import QueuePool

from src.autolabels.constants import AutoLabelProgress, AutoLabelRunStatus, NerSyncStatus
from src.autolabels.models import AutoLabel, AutoLabelRun
from src.autolabels.ner.client import NerClient
from src.autolabels.ner.dispatch import _submit_autolabel_run, _sync_autolabel_run
from src.autolabels.ner.processing import (
    INITIAL_SYNC_DELAY,
    SYNC_ERROR_RETRY_DELAY,
    SYNC_POLL_DELAY,
    claim_autolabel_run,
    submit_autolabel_run,
    sync_autolabel_run,
)
from src.autolabels.ner.sweeper import sweep_autolabel_runs
from src.autolabels.ner.tasks import submit_autolabel_run_task, sync_autolabel_run_task
from src.novels.models import Chapter, ChapterContent
from test_support.test_data.scenarios import DatabaseScenario


@dataclass
class _RecordingRunDispatcher:
    submitted: list[uuid.UUID] = field(default_factory=list)
    synced: list[tuple[uuid.UUID, timedelta | None]] = field(default_factory=list)

    async def aenqueue_submit(self, run_id: uuid.UUID) -> None:
        self.submitted.append(run_id)

    async def aenqueue_sync(self, run_id: uuid.UUID, *, delay: timedelta | None = None) -> None:
        self.synced.append((run_id, delay))


async def _seed_pending_run(
    db: AsyncSession,
    scenario: DatabaseScenario,
    *,
    chapter_count: int = 2,
    model_name: str = "cluener",
) -> tuple[AutoLabelRun, list[AutoLabel]]:
    novel = scenario.novels["novel"]
    user = scenario.users["owner"]
    contents: list[ChapterContent] = [next(iter(scenario.contents.values()))]

    for num in range(2, chapter_count + 1):
        chapter = Chapter(chapter_num=num, chapter_title=f"Ch {num}", chapter_is_public=True, novel_id=novel.novel_id)
        db.add(chapter)
        await db.flush()
        content = ChapterContent(
            chapter_id=chapter.chapter_id,
            chapter_content_text=f"Chapter {num} body text",
            chapter_content_version=1,
        )
        db.add(content)
        await db.flush()
        contents.append(content)

    run = AutoLabelRun(
        novel_id=novel.novel_id,
        triggered_by=user.user_id,
        model_name=model_name,
        model_params={"chunkSize": 300} if model_name == "cluener" else {},
        ner_sync_status=NerSyncStatus.PENDING,
    )
    db.add(run)
    await db.flush()

    items: list[AutoLabel] = []
    for content in contents:
        item = AutoLabel(
            auto_label_status=AutoLabelProgress.PENDING,
            auto_label_message="Waiting to submit to NER service.",
            chapter_content_id=content.chapter_content_id,
            run_id=run.run_id,
        )
        db.add(item)
        items.append(item)
    await db.commit()
    return run, items


def test_ner_dispatch_kickers_match_tasks() -> None:
    assert _submit_autolabel_run.task_name == submit_autolabel_run_task.task_name
    assert _sync_autolabel_run.task_name == sync_autolabel_run_task.task_name
    assert list(inspect.signature(submit_autolabel_run_task.original_func).parameters) == ["run_id"]
    assert list(inspect.signature(sync_autolabel_run_task.original_func).parameters) == ["run_id"]


async def test_submit_and_scheduled_sync_completes_run_and_deletes_batch(
    async_test_db: AsyncSession,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    xianxia_scenario: DatabaseScenario,
) -> None:
    run, _ = await _seed_pending_run(async_test_db, xianxia_scenario, chapter_count=2)
    run_id = run.run_id
    dispatcher = _RecordingRunDispatcher()

    batch_id = uuid.uuid4()
    submitted_items: list[dict[str, object]] = []
    deleted_batches: list[uuid.UUID] = []
    results_calls: list[int] = []

    async def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST" and request.url.path == "/batches":
            assert request.headers.get("idempotency-key") == f"{run_id}:1"
            raw = (await request.aread()).decode("utf-8")
            for line in raw.splitlines():
                submitted_items.append(json.loads(line))
            return httpx2.Response(
                202,
                json={"batchId": str(batch_id), "status": "queued", "total": len(submitted_items)},
            )
        if request.method == "GET" and request.url.path == f"/batches/{batch_id}/results":
            after_seq = int(request.url.params["afterSeq"])
            results_calls.append(after_seq)
            lines: list[str] = []
            if after_seq == 0:
                first_id = str(submitted_items[0]["id"])
                first_text = str(submitted_items[0]["text"])
                lines.append(
                    json.dumps(
                        {
                            "seq": 1,
                            "id": first_id,
                            "status": "done",
                            "labels": [
                                {
                                    "word": first_text[:2],
                                    "start": 0,
                                    "end": 2,
                                    "score": 0.9,
                                    "entityGroup": "name",
                                }
                            ],
                            "warnings": ["trimmed one span"],
                            "error": None,
                        }
                    )
                )
            else:
                for idx, item in enumerate(submitted_items[after_seq:], start=after_seq + 1):
                    lines.append(
                        json.dumps(
                            {
                                "seq": idx,
                                "id": str(item["id"]),
                                "status": "failed" if idx == len(submitted_items) else "done",
                                "labels": [],
                                "warnings": [],
                                "error": "boom" if idx == len(submitted_items) else None,
                            }
                        )
                    )
            return httpx2.Response(
                200,
                content=("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"),
                headers={"Content-Type": "application/x-ndjson"},
            )
        if request.method == "DELETE" and request.url.path == f"/batches/{batch_id}":
            deleted_batches.append(batch_id)
            return httpx2.Response(204)
        return httpx2.Response(500)

    ner_client = NerClient(base_url="http://ner-api.test", transport=httpx2.MockTransport(handler))

    # 1. Submit streams items, releases claim, and schedules initial delayed sync.
    assert (
        await submit_autolabel_run(testing_async_session_local, ner_client, dispatcher, run_id)
        == NerSyncStatus.RUNNING
    )
    assert dispatcher.synced == [(run_id, INITIAL_SYNC_DELAY)]

    # 2. First sync ingests item 1, releases claim, and schedules next poll.
    assert (
        await sync_autolabel_run(testing_async_session_local, ner_client, dispatcher, run_id) == NerSyncStatus.RUNNING
    )
    assert dispatcher.synced == [(run_id, INITIAL_SYNC_DELAY), (run_id, SYNC_POLL_DELAY)]

    # 3. Second sync ingests item 2, marks run done, releases claim, and deletes batch.
    assert await sync_autolabel_run(testing_async_session_local, ner_client, dispatcher, run_id) == NerSyncStatus.DONE
    assert results_calls == [0, 1]
    assert deleted_batches == [batch_id]

    async_test_db.expire_all()
    stored = (await async_test_db.execute(select(AutoLabelRun).where(AutoLabelRun.run_id == run_id))).scalar_one()
    assert stored.ner_batch_id == batch_id
    assert stored.ner_last_seq == len(submitted_items)
    assert stored.ner_sync_status == NerSyncStatus.DONE
    assert stored.status == AutoLabelRunStatus.COMPLETE
    assert stored.claim_token is None and stored.claim_expires_at is None

    first_al = (
        await async_test_db.execute(
            select(AutoLabel).where(AutoLabel.auto_label_id == uuid.UUID(str(submitted_items[0]["id"])))
        )
    ).scalar_one()
    assert first_al.auto_label_status == AutoLabelProgress.DONE
    assert first_al.auto_label_message == "trimmed one span"
    assert first_al.auto_label_data is not None and len(first_al.auto_label_data) == 1
    assert first_al.auto_label_data[0]["label_entity_group"] == "name"

    last_al = (
        await async_test_db.execute(
            select(AutoLabel).where(AutoLabel.auto_label_id == uuid.UUID(str(submitted_items[-1]["id"])))
        )
    ).scalar_one()
    assert last_al.auto_label_status == AutoLabelProgress.FAILED
    assert last_al.auto_label_message == "boom"


async def test_live_claim_blocks_duplicate_delivery_and_expired_claim_is_reclaimed(
    async_test_db: AsyncSession,
    xianxia_scenario: DatabaseScenario,
) -> None:
    run, _ = await _seed_pending_run(async_test_db, xianxia_scenario, chapter_count=1, model_name="do_nothing")
    run_id = run.run_id

    first = await claim_autolabel_run(
        async_test_db,
        run_id,
        expected_status=NerSyncStatus.PENDING,
        lease_duration=timedelta(minutes=2),
    )
    assert first is not None

    # Live lease prevents a second worker from claiming or submitting.
    assert await claim_autolabel_run(async_test_db, run_id, expected_status=NerSyncStatus.PENDING) is None

    # Expire the lease and verify another worker can reclaim it.
    stored = (await async_test_db.execute(select(AutoLabelRun).where(AutoLabelRun.run_id == run_id))).scalar_one()
    stored.claim_expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=5)
    await async_test_db.commit()

    reclaimed = await claim_autolabel_run(async_test_db, run_id, expected_status=NerSyncStatus.PENDING)
    assert reclaimed is not None
    assert reclaimed.claim_token != first.claim_token


async def test_transient_outage_releases_claim_and_404_marks_failed(
    async_test_db: AsyncSession,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    xianxia_scenario: DatabaseScenario,
) -> None:
    run, _ = await _seed_pending_run(async_test_db, xianxia_scenario, chapter_count=1, model_name="do_nothing")
    run_id = run.run_id
    dispatcher = _RecordingRunDispatcher()
    batch_id = uuid.uuid4()
    mode = "offline_submit"

    async def handler(request: httpx2.Request) -> httpx2.Response:
        if mode == "offline_submit":
            raise httpx2.ConnectError("home box asleep")
        if request.method == "POST" and request.url.path == "/batches":
            raw = (await request.aread()).decode("utf-8")
            total = len([line for line in raw.splitlines() if line.strip()])
            return httpx2.Response(202, json={"batchId": str(batch_id), "status": "queued", "total": total})
        if request.method == "GET" and request.url.path == f"/batches/{batch_id}/results":
            if mode == "offline_sync":
                raise httpx2.ConnectError("tailscale down")
            return httpx2.Response(404, json={"detail": "Batch not found"})
        return httpx2.Response(500)

    ner_client = NerClient(base_url="http://ner-api.test", transport=httpx2.MockTransport(handler))

    # Transient submit failure keeps run pending and releases claim for sweeper retry.
    assert (
        await submit_autolabel_run(testing_async_session_local, ner_client, dispatcher, run_id)
        == NerSyncStatus.PENDING
    )
    async_test_db.expire_all()
    stored = (await async_test_db.execute(select(AutoLabelRun).where(AutoLabelRun.run_id == run_id))).scalar_one()
    assert stored.ner_sync_status == NerSyncStatus.PENDING
    assert stored.ner_batch_id is None
    assert stored.claim_token is None

    # Once reachable, submit succeeds; transient sync outage releases claim and schedules retry delay.
    mode = "offline_sync"
    assert (
        await submit_autolabel_run(testing_async_session_local, ner_client, dispatcher, run_id)
        == NerSyncStatus.RUNNING
    )
    assert (
        await sync_autolabel_run(testing_async_session_local, ner_client, dispatcher, run_id) == NerSyncStatus.RUNNING
    )
    assert dispatcher.synced[-1] == (run_id, SYNC_ERROR_RETRY_DELAY)
    async_test_db.expire_all()
    stored = (await async_test_db.execute(select(AutoLabelRun).where(AutoLabelRun.run_id == run_id))).scalar_one()
    assert stored.ner_sync_status == NerSyncStatus.RUNNING
    assert stored.claim_token is None

    # Explicit 404 (TTL expired / DB wiped) marks remaining items and run failed.
    mode = "expired"
    assert await sync_autolabel_run(testing_async_session_local, ner_client, dispatcher, run_id) == NerSyncStatus.FAILED
    async_test_db.expire_all()
    stored = (await async_test_db.execute(select(AutoLabelRun).where(AutoLabelRun.run_id == run_id))).scalar_one()
    assert stored.ner_sync_status == NerSyncStatus.FAILED
    assert stored.status == AutoLabelRunStatus.FAILED
    assert stored.claim_token is None
    rows = (await async_test_db.execute(select(AutoLabel).where(AutoLabel.run_id == run_id))).scalars().all()
    assert all(row.auto_label_status == AutoLabelProgress.FAILED for row in rows)


async def test_sweep_autolabel_runs_dispatches_stale_and_expired_only(
    async_test_db: AsyncSession,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    xianxia_scenario: DatabaseScenario,
) -> None:
    novel = xianxia_scenario.novels["novel"]
    user = xianxia_scenario.users["owner"]
    now = datetime.now(UTC).replace(tzinfo=None)

    stale_pending = AutoLabelRun(
        novel_id=novel.novel_id,
        triggered_by=user.user_id,
        model_name="do_nothing",
        model_params={},
        ner_sync_status=NerSyncStatus.PENDING,
    )
    fresh_pending = AutoLabelRun(
        novel_id=novel.novel_id,
        triggered_by=user.user_id,
        model_name="do_nothing",
        model_params={},
        ner_sync_status=NerSyncStatus.PENDING,
    )
    stale_running = AutoLabelRun(
        novel_id=novel.novel_id,
        triggered_by=user.user_id,
        model_name="do_nothing",
        model_params={},
        ner_batch_id=uuid.uuid4(),
        ner_sync_status=NerSyncStatus.RUNNING,
    )
    fresh_running = AutoLabelRun(
        novel_id=novel.novel_id,
        triggered_by=user.user_id,
        model_name="do_nothing",
        model_params={},
        ner_batch_id=uuid.uuid4(),
        ner_sync_status=NerSyncStatus.RUNNING,
    )
    live_claimed_running = AutoLabelRun(
        novel_id=novel.novel_id,
        triggered_by=user.user_id,
        model_name="do_nothing",
        model_params={},
        ner_batch_id=uuid.uuid4(),
        ner_sync_status=NerSyncStatus.RUNNING,
        claim_token=uuid.uuid4(),
        claim_expires_at=now + timedelta(minutes=2),
    )
    expired_claimed_running = AutoLabelRun(
        novel_id=novel.novel_id,
        triggered_by=user.user_id,
        model_name="do_nothing",
        model_params={},
        ner_batch_id=uuid.uuid4(),
        ner_sync_status=NerSyncStatus.RUNNING,
        claim_token=uuid.uuid4(),
        claim_expires_at=now - timedelta(seconds=10),
    )
    done = AutoLabelRun(
        novel_id=novel.novel_id,
        triggered_by=user.user_id,
        model_name="do_nothing",
        model_params={},
        ner_sync_status=NerSyncStatus.DONE,
    )
    async_test_db.add_all(
        [
            stale_pending,
            fresh_pending,
            stale_running,
            fresh_running,
            live_claimed_running,
            expired_claimed_running,
            done,
        ]
    )
    await async_test_db.flush()
    stale_pending.updated_at = now - timedelta(minutes=5)
    stale_running.updated_at = now - timedelta(minutes=5)
    live_claimed_running.updated_at = now - timedelta(minutes=5)
    await async_test_db.commit()

    dispatcher = _RecordingRunDispatcher()
    result = await sweep_autolabel_runs(
        testing_async_session_local,
        dispatcher,
        pending_grace=timedelta(seconds=30),
        running_grace=timedelta(seconds=60),
    )

    assert result.submitted == (stale_pending.run_id,)
    assert set(result.synced) == {stale_running.run_id, expired_claimed_running.run_id}
    assert result.failed == ()
    assert dispatcher.submitted == [stale_pending.run_id]
    assert {run_id for run_id, delay in dispatcher.synced} == {stale_running.run_id, expired_claimed_running.run_id}
    assert all(delay is None for _, delay in dispatcher.synced)


async def test_pause_and_cancel_skip_upload_reconcile_mid_upload_and_stop_polling(
    async_test_db: AsyncSession,
    testing_async_session_local: async_sessionmaker[AsyncSession],
    xianxia_scenario: DatabaseScenario,
) -> None:
    # 1. Paused before submit -> skips upload completely.
    paused_run, _ = await _seed_pending_run(async_test_db, xianxia_scenario, chapter_count=1, model_name="do_nothing")
    paused_run_id = paused_run.run_id
    paused_run.status = AutoLabelRunStatus.PAUSED
    await async_test_db.commit()

    mid_pause_run, _ = await _seed_pending_run(
        async_test_db, xianxia_scenario, chapter_count=1, model_name="do_nothing"
    )
    mid_pause_run_id = mid_pause_run.run_id

    mid_cancel_run, _ = await _seed_pending_run(
        async_test_db, xianxia_scenario, chapter_count=1, model_name="do_nothing"
    )
    mid_cancel_run_id = mid_cancel_run.run_id

    calls: list[tuple[str, str]] = []
    pause_batch_id = uuid.uuid4()
    cancel_batch_id = uuid.uuid4()
    active_mid_upload: dict[str, tuple[uuid.UUID, AutoLabelRunStatus, uuid.UUID]] = {
        "current": (mid_pause_run_id, AutoLabelRunStatus.PAUSED, pause_batch_id)
    }

    def _status_body(target_batch_id: uuid.UUID, state: str) -> dict[str, object]:
        now_iso = datetime.now(UTC).isoformat()
        return {
            "batchId": str(target_batch_id),
            "status": state,
            "pending": 1,
            "running": 0,
            "done": 0,
            "failed": 0,
            "cancelled": 0,
            "total": 1,
            "createdAt": now_iso,
            "updatedAt": now_iso,
        }

    async def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/batches":
            await request.aread()
            target_run_id, next_status, target_batch_id = active_mid_upload["current"]
            run_values: dict[str, object] = {"status": next_status}
            if next_status == AutoLabelRunStatus.CANCELLED:
                run_values["ner_sync_status"] = NerSyncStatus.DONE
            await async_test_db.execute(
                update(AutoLabelRun)
                .where(AutoLabelRun.run_id == target_run_id, AutoLabelRun.claim_token.is_not(None))
                .values(**run_values)
            )
            if next_status == AutoLabelRunStatus.CANCELLED:
                await async_test_db.execute(
                    update(AutoLabel)
                    .where(
                        AutoLabel.run_id == target_run_id,
                        AutoLabel.auto_label_status.in_((AutoLabelProgress.PENDING, AutoLabelProgress.PROCESSING)),
                    )
                    .values(
                        auto_label_status=AutoLabelProgress.FAILED, auto_label_message="Autolabel run was cancelled."
                    )
                )
            await async_test_db.commit()
            return httpx2.Response(202, json={"batchId": str(target_batch_id), "status": "queued", "total": 1})
        if request.method == "POST" and request.url.path == f"/batches/{pause_batch_id}/pause":
            return httpx2.Response(200, json=_status_body(pause_batch_id, "paused"))
        if request.method == "POST" and request.url.path == f"/batches/{cancel_batch_id}/cancel":
            return httpx2.Response(200, json=_status_body(cancel_batch_id, "cancelled"))
        if request.method == "GET" and request.url.path == f"/batches/{pause_batch_id}/results":
            return httpx2.Response(200, content=b"", headers={"Content-Type": "application/x-ndjson"})
        return httpx2.Response(500)

    ner_client = NerClient(base_url="http://ner-api.test", transport=httpx2.MockTransport(handler))
    dispatcher = _RecordingRunDispatcher()

    assert (
        await submit_autolabel_run(testing_async_session_local, ner_client, dispatcher, paused_run_id)
        == NerSyncStatus.PENDING
    )
    assert calls == []
    assert dispatcher.synced == []

    # 2. Paused mid-upload -> finishes creating batch, calls POST /pause, does not schedule sync.
    assert (
        await submit_autolabel_run(testing_async_session_local, ner_client, dispatcher, mid_pause_run_id)
        == NerSyncStatus.RUNNING
    )
    assert calls == [("POST", "/batches"), ("POST", f"/batches/{pause_batch_id}/pause")]
    assert dispatcher.synced == []

    # 3. Cancelled mid-upload -> finishes creating batch, calls POST /cancel, marks items failed, stops polling.
    calls.clear()
    active_mid_upload["current"] = (mid_cancel_run_id, AutoLabelRunStatus.CANCELLED, cancel_batch_id)
    assert (
        await submit_autolabel_run(testing_async_session_local, ner_client, dispatcher, mid_cancel_run_id)
        == NerSyncStatus.DONE
    )
    assert calls == [("POST", "/batches"), ("POST", f"/batches/{cancel_batch_id}/cancel")]
    assert dispatcher.synced == []

    async_test_db.expire_all()
    cancelled_run = (
        await async_test_db.execute(select(AutoLabelRun).where(AutoLabelRun.run_id == mid_cancel_run_id))
    ).scalar_one()
    cancelled_items = (
        (await async_test_db.execute(select(AutoLabel).where(AutoLabel.run_id == mid_cancel_run_id))).scalars().all()
    )
    assert cancelled_run.status == AutoLabelRunStatus.CANCELLED
    assert cancelled_run.ner_batch_id == cancel_batch_id
    assert cancelled_run.ner_sync_status == NerSyncStatus.DONE
    assert [item.auto_label_status for item in cancelled_items] == [AutoLabelProgress.FAILED]

    # 4. Sync while paused does not reschedule another poll, and sweeper ignores paused runs.
    assert (
        await sync_autolabel_run(testing_async_session_local, ner_client, dispatcher, mid_pause_run_id)
        == NerSyncStatus.RUNNING
    )
    assert dispatcher.synced == []

    await async_test_db.execute(
        update(AutoLabelRun)
        .where(AutoLabelRun.run_id.in_([paused_run_id, mid_pause_run_id]))
        .values(updated_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=5))
    )
    await async_test_db.commit()

    sweep = await sweep_autolabel_runs(
        testing_async_session_local,
        dispatcher,
        pending_grace=timedelta(seconds=30),
        running_grace=timedelta(seconds=60),
    )
    assert sweep.submitted == ()
    assert sweep.synced == ()


async def test_ner_workers_and_sweeper_hold_no_db_connection_during_external_io(
    async_test_db: AsyncSession,
    test_url: str,
    xianxia_scenario: DatabaseScenario,
) -> None:
    run, _ = await _seed_pending_run(async_test_db, xianxia_scenario, chapter_count=2)
    run_id = run.run_id
    batch_id = uuid.uuid4()
    submitted_items: list[dict[str, object]] = []

    engine = create_async_engine(test_url, pool_size=2, max_overflow=0)
    session_factory = async_sessionmaker(engine, autoflush=False, expire_on_commit=False)
    checked_out: list[tuple[str, int]] = []

    def record(event: str) -> None:
        assert isinstance(engine.pool, QueuePool)
        checked_out.append((event, engine.pool.checkedout()))

    class _CheckingDispatcher:
        async def aenqueue_submit(self, run_id: uuid.UUID) -> None:
            record("dispatch_submit")

        async def aenqueue_sync(self, run_id: uuid.UUID, *, delay: timedelta | None = None) -> None:
            record("dispatch_sync")

    async def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST" and request.url.path == "/batches":
            raw = (await request.aread()).decode("utf-8")
            record("http_post_batches")
            for line in raw.splitlines():
                submitted_items.append(json.loads(line))
            return httpx2.Response(
                202,
                json={"batchId": str(batch_id), "status": "queued", "total": len(submitted_items)},
            )
        if request.method == "GET" and request.url.path == f"/batches/{batch_id}/results":
            record("http_get_results")
            after_seq = int(request.url.params["afterSeq"])
            item = submitted_items[after_seq]
            line = json.dumps(
                {
                    "seq": after_seq + 1,
                    "id": str(item["id"]),
                    "status": "done",
                    "labels": [],
                    "warnings": [],
                    "error": None,
                }
            )
            return httpx2.Response(
                200,
                content=(line + "\n").encode("utf-8"),
                headers={"Content-Type": "application/x-ndjson"},
            )
        if request.method == "DELETE" and request.url.path == f"/batches/{batch_id}":
            record("http_delete_batch")
            return httpx2.Response(204)
        return httpx2.Response(500)

    ner_client = NerClient(base_url="http://ner-api.test", transport=httpx2.MockTransport(handler))
    dispatcher = _CheckingDispatcher()

    stale_pending = AutoLabelRun(
        novel_id=xianxia_scenario.novels["novel"].novel_id,
        triggered_by=xianxia_scenario.users["owner"].user_id,
        model_name="do_nothing",
        model_params={},
        ner_sync_status=NerSyncStatus.PENDING,
    )
    async_test_db.add(stale_pending)
    await async_test_db.flush()
    stale_pending.updated_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=5)
    await async_test_db.commit()

    try:
        assert await submit_autolabel_run(session_factory, ner_client, dispatcher, run_id) == NerSyncStatus.RUNNING
        assert await sync_autolabel_run(session_factory, ner_client, dispatcher, run_id) == NerSyncStatus.RUNNING
        assert await sync_autolabel_run(session_factory, ner_client, dispatcher, run_id) == NerSyncStatus.DONE
        await sweep_autolabel_runs(
            session_factory,
            dispatcher,
            pending_grace=timedelta(seconds=30),
            running_grace=timedelta(seconds=60),
        )
    finally:
        await engine.dispose()

    assert checked_out == [
        ("http_post_batches", 0),
        ("dispatch_sync", 0),
        ("http_get_results", 0),
        ("dispatch_sync", 0),
        ("http_get_results", 0),
        ("http_delete_batch", 0),
        ("dispatch_submit", 0),
    ]
