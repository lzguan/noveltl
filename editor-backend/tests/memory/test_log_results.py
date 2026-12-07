import json
import logging
import uuid
from decimal import Decimal

import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from src.memory.agent.dispatch.log_results import MemoryJobLogger, log_agent_result
from src.memory.agent.tasks.tasks import CompletedMemoryTask


async def _make_agent_result(text: str = "Recorded 2 terms."):
    async def respond(_messages, _info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[TextPart(text)],
            usage=RequestUsage(
                input_tokens=1000,
                cache_read_tokens=800,
                output_tokens=200,
                details={"reasoning_tokens": 50},
            ),
        )

    agent = Agent(FunctionModel(respond))
    result = await agent.run("Chapter text that must not leak into logs.")
    result.usage.cost = Decimal("0.0025")
    return result


async def test_log_agent_result_info_is_compact_and_skips_messages(caplog: pytest.LogCaptureFixture) -> None:
    result = await _make_agent_result()
    task = CompletedMemoryTask(
        memory_job_id=uuid.uuid4(),
        memory_group_id=uuid.uuid4(),
        chapter_id=uuid.uuid4(),
        chapter_content_id=uuid.uuid4(),
        chapter_num=7,
        result=result,
        workspace_id=uuid.uuid4(),
        stage_num=0,
        stage_name="record_memories",
        elapsed_seconds=12.34,
    )

    with caplog.at_level(logging.INFO, logger="src.memory.agent.dispatch.log_results"):
        log_agent_result(task)

    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "Memory task completed" in message
    assert "ch=7" in message
    assert "stage=0:record_memories" in message
    assert "elapsed=12.3s" in message
    assert "in=1000" in message
    assert "cached=800(80%)" in message
    assert "out=200" in message
    assert "cost=$0.0025" in message
    assert "Chapter text that must not leak" not in message


async def test_log_agent_result_debug_includes_output_and_usage_only(caplog: pytest.LogCaptureFixture) -> None:
    result = await _make_agent_result("Updated glossary.")
    task = CompletedMemoryTask(
        memory_job_id=uuid.uuid4(),
        memory_group_id=uuid.uuid4(),
        chapter_id=uuid.uuid4(),
        chapter_content_id=uuid.uuid4(),
        chapter_num=3,
        result=result,
        workspace_id=uuid.uuid4(),
        stage_num=0,
        stage_name="record_memories",
        elapsed_seconds=4.5,
    )

    with caplog.at_level(logging.DEBUG, logger="src.memory.agent.dispatch.log_results"):
        log_agent_result(task)

    assert [record.levelno for record in caplog.records] == [logging.INFO, logging.DEBUG]
    debug_msg = caplog.records[1].getMessage()
    payload = json.loads(debug_msg.split(" ", 6)[-1])
    assert payload["output"] == "Updated glossary."
    assert payload["usage"]["details"] == {"reasoning_tokens": 50}
    assert "messages" not in payload
    assert "Chapter text that must not leak" not in debug_msg


def test_log_agent_result_skipped_logs_reason(caplog: pytest.LogCaptureFixture) -> None:
    task = CompletedMemoryTask(
        memory_job_id=uuid.uuid4(),
        memory_group_id=uuid.uuid4(),
        chapter_id=uuid.uuid4(),
        chapter_content_id=uuid.uuid4(),
        chapter_num=5,
        result=None,
        workspace_id=uuid.uuid4(),
        stage_num=2,
        stage_name="translate_terms",
        elapsed_seconds=0.2,
    )

    with caplog.at_level(logging.INFO, logger="src.memory.agent.dispatch.log_results"):
        log_agent_result(task)

    assert len(caplog.records) == 1
    message = caplog.records[0].getMessage()
    assert "Memory task skipped" in message
    assert "ch=5" in message
    assert "No terms need translation" in message


async def test_memory_job_logger_accumulates_totals(caplog: pytest.LogCaptureFixture) -> None:
    job_id = uuid.uuid4()
    group_id = uuid.uuid4()
    result = await _make_agent_result()
    job_log = MemoryJobLogger(job_id)

    with caplog.at_level(logging.INFO, logger="src.memory.agent.dispatch.log_results"):
        job_log.record(
            CompletedMemoryTask(
                memory_job_id=job_id,
                memory_group_id=group_id,
                chapter_id=uuid.uuid4(),
                chapter_content_id=uuid.uuid4(),
                chapter_num=1,
                result=result,
                workspace_id=uuid.uuid4(),
                stage_num=0,
                stage_name="record_memories",
                elapsed_seconds=5.0,
            )
        )
        job_log.record(
            CompletedMemoryTask(
                memory_job_id=job_id,
                memory_group_id=group_id,
                chapter_id=uuid.uuid4(),
                chapter_content_id=uuid.uuid4(),
                chapter_num=1,
                result=None,
                workspace_id=uuid.uuid4(),
                stage_num=1,
                stage_name="translate_terms",
                elapsed_seconds=0.1,
            )
        )
        job_log.finish()

    summary = caplog.records[-1].getMessage()
    assert "Memory job finished" in summary
    assert "completed=1 skipped=1" in summary
    assert "in=1000 cached=800 out=200" in summary
    assert "cost=$0.0025" in summary
