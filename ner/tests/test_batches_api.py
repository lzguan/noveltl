import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ner.models import NerBatch, NerItem
from ner.store import ItemResultUpdate, claim_next_pending_slice, commit_item_results


def _to_jsonl(items: list[dict[str, Any]]) -> bytes:
    return ("\n".join(json.dumps(item, ensure_ascii=False) for item in items) + "\n").encode("utf-8")


def _parse_jsonl(body: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in body.splitlines() if line.strip()]


def test_health_and_models_catalog_with_etag_and_auth(make_client: Callable[..., TestClient]) -> None:
    with make_client(api_key="top-secret") as client:
        # /health is unauthenticated and returns no-store.
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"ok": True}
        assert health.headers["cache-control"] == "no-store"

        # /models requires auth when NER_API_KEY is configured.
        assert client.get("/models").status_code == 401
        assert client.get("/models", headers={"Authorization": "Bearer wrong"}).status_code == 401

        headers = {"Authorization": "Bearer top-secret"}
        models_resp = client.get("/models", headers=headers)
        assert models_resp.status_code == 200
        etag = models_resp.headers["etag"]
        assert etag
        assert models_resp.headers["cache-control"] == "no-cache"

        catalog = {entry["name"]: entry for entry in models_resp.json()["models"]}
        assert set(catalog) == {"cluener", "do_nothing"}
        cluener_props = catalog["cluener"]["paramsSchema"]["properties"]
        assert "modelName" not in cluener_props
        assert cluener_props["separators"]["propertyNames"] == {"minLength": 1, "maxLength": 1}
        assert catalog["do_nothing"]["paramsSchema"]["properties"] == {}

        # Conditional request returns 304 Not Modified.
        not_modified = client.get("/models", headers={**headers, "If-None-Match": etag})
        assert not_modified.status_code == 304
        assert not_modified.headers["etag"] == etag


async def test_create_batch_copy_idempotency_and_rollback(
    make_client: Callable[..., TestClient],
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    with make_client(api_key="") as client:
        payload = _to_jsonl(
            [
                {"id": "ch-1", "modelName": "cluener", "params": {"chunkSize": 128}, "text": "林安来到青石城。"},
                {"id": "ch-2", "modelName": "do_nothing", "text": "第二章"},
            ]
        )
        resp = client.post(
            "/batches",
            content=payload,
            headers={"Content-Type": "application/x-ndjson", "Idempotency-Key": "run-123"},
        )
        assert resp.status_code == 202
        body = resp.json()
        assert body["status"] == "queued"
        assert body["total"] == 2
        batch_id = body["batchId"]

        # Same Idempotency-Key returns the same batch without duplicating rows.
        dup = client.post(
            "/batches",
            content=payload,
            headers={"Content-Type": "application/x-ndjson", "Idempotency-Key": "run-123"},
        )
        assert dup.status_code == 202
        assert dup.json()["batchId"] == batch_id

        # Invalid line rolls back cleanly (zero partial batches/items).
        bad_payload = _to_jsonl(
            [
                {"id": "ok-1", "modelName": "cluener", "text": "ok"},
                {"id": "bad-2", "modelName": "cluener", "params": {"unknownField": 1}, "text": "bad"},
            ]
        )
        bad = client.post("/batches", content=bad_payload, headers={"Content-Type": "application/x-ndjson"})
        assert bad.status_code == 422

        # Duplicate item_id within a batch rolls back cleanly.
        dup_item_payload = _to_jsonl(
            [
                {"id": "same-id", "modelName": "do_nothing", "text": "a"},
                {"id": "same-id", "modelName": "do_nothing", "text": "b"},
            ]
        )
        dup_item = client.post("/batches", content=dup_item_payload, headers={"Content-Type": "application/x-ndjson"})
        assert dup_item.status_code == 422

        # Empty body rejected.
        empty = client.post("/batches", content=b"\n  \n", headers={"Content-Type": "application/x-ndjson"})
        assert empty.status_code == 422

    async with async_session_factory() as db:
        batch_count = (await db.execute(select(func.count()).select_from(NerBatch))).scalar_one()
        item_count = (await db.execute(select(func.count()).select_from(NerItem))).scalar_one()
        assert batch_count == 1
        assert item_count == 2


async def test_pause_resume_cancel_delete_and_contiguous_results_stream(
    make_client: Callable[..., TestClient],
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    with make_client(api_key="") as client:
        # Mix models: seq=1 is cluener, seq=2 is do_nothing, seq=3 is cluener.
        resp = client.post(
            "/batches",
            content=_to_jsonl(
                [
                    {"id": "row-1", "modelName": "cluener", "text": "林安"},
                    {"id": "row-2", "modelName": "do_nothing", "text": "无操作"},
                    {"id": "row-3", "modelName": "cluener", "text": "青石城"},
                ]
            ),
            headers={"Content-Type": "application/x-ndjson"},
        )
        assert resp.status_code == 202
        batch_id = uuid.UUID(resp.json()["batchId"])

        # Pause and resume.
        paused = client.post(f"/batches/{batch_id}/pause")
        assert paused.status_code == 200
        assert paused.json()["status"] == "paused"

        resumed = client.post(f"/batches/{batch_id}/resume")
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "queued"

        # Claim seq=1 and seq=3 (cluener), leave them running -> DELETE must return 409.
        async with async_session_factory() as db:
            claimed = await claim_next_pending_slice(db, claim_size=10)
            assert claimed is not None
            model_name, items = claimed
            assert model_name == "cluener"
            assert [item.seq for item in items] == [1, 3]

        assert client.delete(f"/batches/{batch_id}").status_code == 409
        status_running = client.get(f"/batches/{batch_id}").json()
        assert status_running["status"] == "running"
        assert status_running["running"] == 2
        assert status_running["pending"] == 1

        # Complete ONLY seq=3 first (out of order while seq=1 is running & seq=2 is pending).
        async with async_session_factory() as db:
            await commit_item_results(
                db,
                [
                    ItemResultUpdate(
                        batch_id=batch_id,
                        seq=3,
                        status="done",
                        labels=[{"word": "青石城", "start": 0, "end": 3, "score": 0.9, "entityGroup": "address"}],
                        warnings=[],
                        error=None,
                    )
                ],
            )

        # Contiguous prefix stops before unfinished seq=1 -> empty stream (no skip!).
        early_results = client.get(f"/batches/{batch_id}/results?afterSeq=0")
        assert early_results.status_code == 200
        assert _parse_jsonl(early_results.text) == []

        # Complete seq=1 -> only seq=1 streams (stops before pending seq=2).
        async with async_session_factory() as db:
            await commit_item_results(
                db,
                [
                    ItemResultUpdate(
                        batch_id=batch_id,
                        seq=1,
                        status="done",
                        labels=[{"word": "林安", "start": 0, "end": 2, "score": 0.95, "entityGroup": "name"}],
                        warnings=["minor warning"],
                        error=None,
                    )
                ],
            )

        first_stream = _parse_jsonl(client.get(f"/batches/{batch_id}/results?afterSeq=0").text)
        assert len(first_stream) == 1
        assert first_stream[0]["seq"] == 1
        assert first_stream[0]["id"] == "row-1"
        assert first_stream[0]["status"] == "done"
        assert first_stream[0]["warnings"] == ["minor warning"]

        # Cancel batch while seq=2 is still pending -> seq=2 derived as cancelled; pause/resume now 409.
        cancelled = client.post(f"/batches/{batch_id}/cancel")
        assert cancelled.status_code == 200
        cancel_body = cancelled.json()
        assert cancel_body["status"] == "cancelled"
        assert cancel_body["pending"] == 0
        assert cancel_body["cancelled"] == 1
        assert cancel_body["done"] == 2

        assert client.post(f"/batches/{batch_id}/pause").status_code == 409
        assert client.post(f"/batches/{batch_id}/resume").status_code == 409

        # Resuming stream from afterSeq=1 now yields seq=2 (cancelled) and seq=3 (done)!
        rest_stream = _parse_jsonl(client.get(f"/batches/{batch_id}/results?afterSeq=1").text)
        assert [(row["seq"], row["id"], row["status"]) for row in rest_stream] == [
            (2, "row-2", "cancelled"),
            (3, "row-3", "done"),
        ]

        # Now no items are running -> DELETE succeeds and cascades.
        assert client.delete(f"/batches/{batch_id}").status_code == 204
        assert client.get(f"/batches/{batch_id}").status_code == 404
        assert client.delete(f"/batches/{batch_id}").status_code == 404


async def test_iter_request_lines_handles_split_multibyte_utf8_and_rejects_truncated_eof() -> None:
    from ner.main import _iter_request_lines

    class _FakeRequest:
        def __init__(self, chunks: list[bytes]) -> None:
            self._chunks = chunks

        async def stream(self):
            for chunk in self._chunks:
                yield chunk

    # Split 3-byte Chinese UTF-8 characters into 1-byte chunks across line boundaries.
    raw = '{"id":"1","text":"林安走进城门"}\n{"id":"2","text":"青云宗"}\n'.encode()
    one_byte_chunks = [bytes([b]) for b in raw]
    lines = [line async for line in _iter_request_lines(_FakeRequest(one_byte_chunks), chunk_timeout=5.0)]  # type: ignore[arg-type]
    assert lines == ['{"id":"1","text":"林安走进城门"}', '{"id":"2","text":"青云宗"}']

    # Truncated UTF-8 sequence at EOF must still raise UnicodeDecodeError.
    truncated = [b'{"text":"', "林".encode()[:2]]
    with pytest.raises(UnicodeDecodeError):
        _ = [line async for line in _iter_request_lines(_FakeRequest(truncated), chunk_timeout=5.0)]  # type: ignore[arg-type]
