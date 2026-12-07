import json
import logging
import time
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from src.memory.agent.tasks.tasks import CompletedMemoryTask

logger = logging.getLogger(__name__)

_SKIP_REASONS = {
    "translate_terms": "No terms need translation",
    "summarize_conventions": "No terms to summarize",
}


def _debug_payload(completed_task: CompletedMemoryTask) -> dict[str, object]:
    result = completed_task.result
    assert result is not None
    usage = result.usage
    return {
        "memoryJobId": str(completed_task.memory_job_id),
        "memoryGroupId": str(completed_task.memory_group_id),
        "chapterId": str(completed_task.chapter_id),
        "chapterNum": completed_task.chapter_num,
        "stageNum": completed_task.stage_num,
        "stageName": completed_task.stage_name,
        "runId": result.run_id,
        "output": result.output.model_dump(mode="json") if isinstance(result.output, BaseModel) else result.output,
        "usage": {
            "requests": usage.requests,
            "toolCalls": usage.tool_calls,
            "inputTokens": usage.input_tokens,
            "outputTokens": usage.output_tokens,
            "cacheWriteTokens": usage.cache_write_tokens,
            "cacheReadTokens": usage.cache_read_tokens,
            "totalTokens": usage.total_tokens,
            "costUsd": str(usage.cost) if usage.cost is not None else None,
            "details": usage.details,
        },
    }


def log_agent_result(completed_task: CompletedMemoryTask, *, elapsed_seconds: float | None = None) -> None:
    elapsed_part = f" elapsed={elapsed_seconds:.1f}s" if elapsed_seconds is not None else ""
    result = completed_task.result
    if result is None:
        reason = _SKIP_REASONS.get(completed_task.stage_name, "No work needed")
        logger.info(
            "Memory task skipped job_id=%s ch=%s stage=%s:%s%s reason=%s",
            completed_task.memory_job_id,
            completed_task.chapter_num,
            completed_task.stage_num,
            completed_task.stage_name,
            elapsed_part,
            reason,
        )
        return

    usage = result.usage
    cache_pct = (100.0 * usage.cache_read_tokens / usage.input_tokens) if usage.input_tokens else 0.0
    cost_label = f"${usage.cost:.4f}" if usage.cost is not None else "n/a"
    logger.info(
        "Memory task completed job_id=%s ch=%s stage=%s:%s%s reqs=%s tools=%s in=%s cached=%s(%.0f%%) out=%s cost=%s",
        completed_task.memory_job_id,
        completed_task.chapter_num,
        completed_task.stage_num,
        completed_task.stage_name,
        elapsed_part,
        usage.requests,
        usage.tool_calls,
        usage.input_tokens,
        usage.cache_read_tokens,
        cache_pct,
        usage.output_tokens,
        cost_label,
    )
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug(
            "Memory task result job_id=%s ch=%s stage=%s:%s %s",
            completed_task.memory_job_id,
            completed_task.chapter_num,
            completed_task.stage_num,
            completed_task.stage_name,
            json.dumps(_debug_payload(completed_task), ensure_ascii=False, separators=(",", ":")),
        )


class MemoryJobLogger:
    def __init__(self, memory_job_id: UUID | str) -> None:
        self._memory_job_id = memory_job_id
        self._started_at = time.monotonic()
        self._task_started_at = self._started_at
        self._completed = 0
        self._skipped = 0
        self._input_tokens = 0
        self._cached_tokens = 0
        self._output_tokens = 0
        self._cost: Decimal | None = None

    def record(self, completed_task: CompletedMemoryTask) -> None:
        now = time.monotonic()
        elapsed = now - self._task_started_at
        self._task_started_at = now
        log_agent_result(completed_task, elapsed_seconds=elapsed)
        if completed_task.result is None:
            self._skipped += 1
            return
        self._completed += 1
        usage = completed_task.result.usage
        self._input_tokens += usage.input_tokens
        self._cached_tokens += usage.cache_read_tokens
        self._output_tokens += usage.output_tokens
        if usage.cost is not None:
            self._cost = (self._cost or Decimal(0)) + usage.cost

    def finish(self) -> None:
        if self._completed == 0 and self._skipped == 0:
            return
        cost_label = f"${self._cost:.4f}" if self._cost is not None else "n/a"
        logger.info(
            "Memory job finished job_id=%s completed=%s skipped=%s elapsed=%.1fs in=%s cached=%s out=%s cost=%s",
            self._memory_job_id,
            self._completed,
            self._skipped,
            time.monotonic() - self._started_at,
            self._input_tokens,
            self._cached_tokens,
            self._output_tokens,
            cost_label,
        )
