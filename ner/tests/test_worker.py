import json
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ner.inference.interfaces import InferenceInput, InferenceOutput, NERModel, Tokenizer
from ner.inference.registry import DoNothingModel
from ner.models import NerBatch, NerItem
from ner.params import CluenerParams, ModelName
from ner.schemas import NerLabel
from ner.worker import NerWorker


class _DummyTokenizer(Tokenizer):
    def tokenize(self, text: str) -> list[str]:
        return list(text)

    def tokenize_words(self, text: str) -> list[tuple[str, int]]:
        return [(ch, 1) for ch in text]


class _FakeCluenerModel(NERModel[CluenerParams]):
    def __init__(self) -> None:
        self.model_name = "cluener"
        self.is_deterministic = True
        self._tokenizer = _DummyTokenizer()
        self.batch_calls: list[list[tuple[str, int]]] = []

    def predict(self, text: str, params: CluenerParams) -> InferenceOutput:
        return self.predict_batch([InferenceInput(text=text, params=params)])[0]

    def predict_batch(
        self,
        items: Sequence[InferenceInput[CluenerParams]],
        *,
        batch_size: int = 8,
    ) -> list[InferenceOutput]:
        del batch_size
        self.batch_calls.append([(item.text, item.params.chunk_size) for item in items])
        outputs: list[InferenceOutput] = []
        for item in items:
            if item.text == "FAIL_ME":
                outputs.append(InferenceOutput(error="simulated per-item failure"))
            else:
                end = min(2, len(item.text))
                labels = (
                    [NerLabel(word=item.text[:end], start=0, end=end, score=0.95, entity_group="name")]
                    if end > 0
                    else []
                )
                outputs.append(InferenceOutput(labels=labels))
        return outputs

    def get_tokenizer(self) -> Tokenizer:
        return self._tokenizer

    def normalize(self, text: str) -> str:
        return text.lower()


def _to_jsonl(items: list[dict[str, Any]]) -> bytes:
    return ("\n".join(json.dumps(item, ensure_ascii=False) for item in items) + "\n").encode("utf-8")


async def test_worker_claims_across_batches_skips_paused_and_isolates_failures(
    make_client: Callable[..., TestClient],
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    fake_cluener = _FakeCluenerModel()

    def resolver(name: ModelName) -> NERModel[Any]:
        return DoNothingModel() if name == "do_nothing" else fake_cluener

    with make_client(api_key="") as client:
        b1 = uuid.UUID(
            client.post(
                "/batches",
                content=_to_jsonl(
                    [
                        {"id": "b1-1", "modelName": "cluener", "params": {"chunkSize": 100}, "text": "林安"},
                        {"id": "b1-2", "modelName": "cluener", "params": {"chunkSize": 200}, "text": "FAIL_ME"},
                    ]
                ),
            ).json()["batchId"]
        )
        b2 = uuid.UUID(
            client.post(
                "/batches",
                content=_to_jsonl(
                    [
                        {"id": "b2-1", "modelName": "cluener", "params": {"chunkSize": 300}, "text": "青石城"},
                    ]
                ),
            ).json()["batchId"]
        )
        b_paused = uuid.UUID(
            client.post(
                "/batches",
                content=_to_jsonl(
                    [
                        {"id": "bp-1", "modelName": "cluener", "text": "暂停"},
                    ]
                ),
            ).json()["batchId"]
        )
        assert client.post(f"/batches/{b_paused}/pause").status_code == 200

        worker = NerWorker(async_session_factory, model_resolver=resolver, claim_size=10, batch_size=8)
        processed = await worker.run_once()
        assert processed == 3
        # One single cross-batch, cross-params forward pass covering b1 + b2, skipping b_paused.
        assert len(fake_cluener.batch_calls) == 1
        assert sorted(fake_cluener.batch_calls[0]) == [("FAIL_ME", 200), ("林安", 100), ("青石城", 300)]

        # Nothing else active to claim until b_paused is resumed.
        assert await worker.run_once() == 0

        b1_status = client.get(f"/batches/{b1}").json()
        assert b1_status["status"] == "completed"
        assert b1_status["done"] == 1
        assert b1_status["failed"] == 1

        b2_status = client.get(f"/batches/{b2}").json()
        assert b2_status["status"] == "completed"
        assert b2_status["done"] == 1

        assert client.get(f"/batches/{b_paused}").json()["status"] == "paused"

        # Resume b_paused -> worker processes it on next run_once.
        assert client.post(f"/batches/{b_paused}/resume").status_code == 200
        assert await worker.run_once() == 1
        assert client.get(f"/batches/{b_paused}").json()["status"] == "completed"


async def test_worker_startup_recovery_and_ttl_cleanup(
    make_client: Callable[..., TestClient],
    async_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    worker = NerWorker(
        async_session_factory,
        model_resolver=lambda _: DoNothingModel(),
        ttl_seconds=3600,
    )

    with make_client(api_key="") as client:
        old_batch_id = uuid.UUID(
            client.post(
                "/batches",
                content=_to_jsonl([{"id": "old-1", "modelName": "do_nothing", "text": "old"}]),
            ).json()["batchId"]
        )
        active_batch_id = uuid.UUID(
            client.post(
                "/batches",
                content=_to_jsonl([{"id": "act-1", "modelName": "do_nothing", "text": "active"}]),
            ).json()["batchId"]
        )

        # Simulate old_batch already completed 2 hours ago, and active_batch interrupted mid-run.
        assert await worker.run_once() == 2
        old_ts = datetime.now(UTC) - timedelta(hours=2)
        async with async_session_factory() as db:
            await db.execute(update(NerItem).where(NerItem.batch_id == old_batch_id).values(updated_at=old_ts))
            await db.execute(update(NerBatch).where(NerBatch.batch_id == old_batch_id).values(updated_at=old_ts))
            await db.execute(update(NerItem).where(NerItem.batch_id == active_batch_id).values(status="running"))
            await db.commit()

        # Startup recovery resets running -> pending (preserving completed old_batch).
        recovered = await worker.recover_on_startup()
        assert recovered == 1

        # TTL cleanup deletes expired old_batch and keeps active_batch.
        deleted = await worker.maybe_cleanup(force=True)
        assert deleted == 1

        async with async_session_factory() as db:
            remaining = (await db.scalars(select(NerBatch.batch_id))).all()
            assert remaining == [active_batch_id]

        # Recovered active_batch now completes cleanly.
        assert await worker.run_once() == 1
        assert client.get(f"/batches/{active_batch_id}").json()["status"] == "completed"
