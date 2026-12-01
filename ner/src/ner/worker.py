import asyncio
import logging
import signal
from collections.abc import Callable
from time import monotonic
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ner.config import ner_settings
from ner.database import AsyncSessionLocal
from ner.inference.interfaces import InferenceInput, InferenceOutput, NERModel
from ner.inference.registry import get_ner_model
from ner.params import ModelName, validate_model_params
from ner.store import (
    ClaimedItem,
    ItemResultUpdate,
    claim_next_pending_slice,
    cleanup_expired_batches,
    commit_item_results,
    recover_running_items,
)

logger = logging.getLogger(__name__)

ModelResolver = Callable[[ModelName], NERModel[Any]]


class NerWorker:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
        *,
        model_resolver: ModelResolver = get_ner_model,
        claim_size: int | None = None,
        batch_size: int | None = None,
        poll_interval: float | None = None,
        ttl_seconds: int | None = None,
        cleanup_interval: float | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.model_resolver = model_resolver
        self.claim_size = claim_size if claim_size is not None else ner_settings.NER_WORKER_CLAIM_SIZE
        self.batch_size = batch_size if batch_size is not None else ner_settings.NER_INFERENCE_BATCH_SIZE
        self.poll_interval = (
            poll_interval if poll_interval is not None else ner_settings.NER_WORKER_POLL_INTERVAL_SECONDS
        )
        self.ttl_seconds = ttl_seconds if ttl_seconds is not None else ner_settings.NER_JOB_TTL_SECONDS
        self.cleanup_interval = (
            cleanup_interval if cleanup_interval is not None else ner_settings.NER_CLEANUP_INTERVAL_SECONDS
        )
        self._stop_event = asyncio.Event()
        self._last_cleanup = 0.0

    def stop(self) -> None:
        self._stop_event.set()

    async def recover_on_startup(self) -> int:
        async with self.session_factory() as db:
            recovered = await recover_running_items(db)
        if recovered:
            logger.warning("Recovered %s interrupted running NER items back to pending", recovered)
        return recovered

    async def maybe_cleanup(self, *, force: bool = False) -> int:
        now = monotonic()
        if not force and (now - self._last_cleanup) < self.cleanup_interval:
            return 0
        self._last_cleanup = now
        try:
            async with self.session_factory() as db:
                deleted = await cleanup_expired_batches(db, ttl_seconds=self.ttl_seconds)
            if deleted:
                logger.info("Cleaned up %s expired NER batches", deleted)
            return deleted
        except Exception:
            logger.exception("Failed to clean up expired NER batches")
            return 0

    def _run_model_slice(
        self,
        model_name: ModelName,
        claimed: list[ClaimedItem],
    ) -> list[ItemResultUpdate]:
        updates: list[ItemResultUpdate | None] = [None] * len(claimed)
        valid_indices: list[int] = []
        valid_inputs: list[InferenceInput[Any]] = []

        for idx, item in enumerate(claimed):
            try:
                parsed_params = validate_model_params(item.model_name, item.params)
            except Exception as exc:
                updates[idx] = ItemResultUpdate(
                    batch_id=item.batch_id,
                    seq=item.seq,
                    status="failed",
                    labels=None,
                    warnings=None,
                    error=f"Invalid model params: {exc}",
                )
                continue
            valid_indices.append(idx)
            valid_inputs.append(InferenceInput(text=item.text, params=parsed_params))

        if valid_inputs:
            try:
                model = self.model_resolver(model_name)
                outputs: list[InferenceOutput] = model.predict_batch(valid_inputs, batch_size=self.batch_size)
            except Exception as exc:
                logger.exception("NER model inference failed model_name=%s count=%s", model_name, len(valid_inputs))
                for idx in valid_indices:
                    item = claimed[idx]
                    updates[idx] = ItemResultUpdate(
                        batch_id=item.batch_id,
                        seq=item.seq,
                        status="failed",
                        labels=None,
                        warnings=None,
                        error=str(exc) or exc.__class__.__name__,
                    )
            else:
                for idx, output in zip(valid_indices, outputs, strict=True):
                    item = claimed[idx]
                    if output.error is not None:
                        updates[idx] = ItemResultUpdate(
                            batch_id=item.batch_id,
                            seq=item.seq,
                            status="failed",
                            labels=None,
                            warnings=None,
                            error=output.error,
                        )
                    else:
                        updates[idx] = ItemResultUpdate(
                            batch_id=item.batch_id,
                            seq=item.seq,
                            status="done",
                            labels=[lbl.model_dump(by_alias=True, mode="json") for lbl in output.labels],
                            warnings=list(output.warnings),
                            error=None,
                        )

        return [upd for upd in updates if upd is not None]

    async def run_once(self) -> int:
        async with self.session_factory() as db:
            claimed_pair = await claim_next_pending_slice(db, claim_size=self.claim_size)
        if claimed_pair is None:
            return 0

        model_name, claimed = claimed_pair
        batch_count = len({item.batch_id for item in claimed})
        started_at = monotonic()
        logger.info("Claimed %s NER items model=%s batches=%s", len(claimed), model_name, batch_count)
        updates = await asyncio.to_thread(self._run_model_slice, model_name, claimed)
        async with self.session_factory() as db:
            await commit_item_results(db, updates)
        done_count = sum(1 for upd in updates if upd.status == "done")
        failed_count = len(updates) - done_count
        logger.info(
            "Committed %s NER items model=%s done=%s failed=%s elapsed_s=%.2f",
            len(updates),
            model_name,
            done_count,
            failed_count,
            monotonic() - started_at,
        )
        return len(updates)

    async def run_forever(self) -> None:
        await self.recover_on_startup()
        while not self._stop_event.is_set():
            processed = await self.run_once()
            await self.maybe_cleanup()
            if processed == 0:
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval)
                except TimeoutError:
                    continue
        logger.info("Stopping ner-worker")


async def _serve_worker() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    if ner_settings.NER_TORCH_NUM_THREADS is not None:
        import torch

        torch.set_num_threads(ner_settings.NER_TORCH_NUM_THREADS)
    worker = NerWorker()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.stop)
    logger.info(
        "Starting ner-worker claim_size=%s batch_size=%s poll_interval=%s torch_threads=%s",
        worker.claim_size,
        worker.batch_size,
        worker.poll_interval,
        ner_settings.NER_TORCH_NUM_THREADS,
    )
    await worker.run_forever()


def run() -> None:
    asyncio.run(_serve_worker())
