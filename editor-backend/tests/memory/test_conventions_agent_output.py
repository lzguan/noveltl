import pytest
from pydantic import ValidationError
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from src.memory.agent.capabilities.conventions import ConventionsOutput, write_conventions_output
from src.memory.agent.dependencies import MemAgentDeps
from src.memory.plugins.conventions.access import create_convention, read_conventions
from src.memory.plugins.conventions.models import TranslationConvention
from src.memory.plugins.conventions.types import ConventionCategory
from src.memory.types import Creator, ReviewStatus
from tests.fixtures.memory import MemoryAgentHarness


async def _seed_conventions(harness: MemoryAgentHarness) -> dict[str, str]:
    """Ranks and Places are agent drafts, Codenames is approved and user-written; handles keyed by title."""
    db = harness.db
    group_id = harness.group_id
    for title, creator in [("Ranks", Creator.AGENT), ("Codenames", Creator.USER), ("Places", Creator.AGENT)]:
        row = await create_convention(
            db,
            group_id,
            category=ConventionCategory.NAMING,
            title=title,
            rule=f"{title} rule",
            rationale=None,
            creator_type=creator,
        )
        if title == "Codenames":
            row.review_status = ReviewStatus.APPROVED
    await db.commit()
    # Hand out handles as the context builder will.
    return {
        row.title: harness.deps.convention_handles.new(row.convention_id)
        for row in await read_conventions(db, group_id)
    }


async def _stored(harness: MemoryAgentHarness) -> dict[str, tuple[str, Creator, ReviewStatus]]:
    harness.db.expire_all()
    return {
        row.title: (row.rule, row.creator_type, row.review_status)
        for row in await read_conventions(harness.db, harness.group_id)
    }


UNCHANGED = {
    "Ranks": ("Ranks rule", Creator.AGENT, ReviewStatus.PENDING),
    "Codenames": ("Codenames rule", Creator.USER, ReviewStatus.APPROVED),
    "Places": ("Places rule", Creator.AGENT, ReviewStatus.PENDING),
}


def test_output_rejects_a_handle_used_twice_and_blank_text() -> None:
    with pytest.raises(ValidationError, match="at most once"):
        ConventionsOutput.model_validate(
            {"revise": [{"handle": "c1", "category": "naming", "title": "T", "rule": "R"}], "withdraw": ["c1"]}
        )
    with pytest.raises(ValidationError):
        ConventionsOutput.model_validate({"create": [{"category": "naming", "title": "  ", "rule": "R"}]})
    draft = ConventionsOutput.model_validate(
        {"create": [{"category": "naming", "title": " Ranks ", "rule": " Use -rank. "}]}
    ).create[0]
    assert (draft.title, draft.rule, draft.rationale) == ("Ranks", "Use -rank.", None)


async def test_writes_creates_revisions_and_withdrawals_of_agent_drafts(
    memory_agent_harness: MemoryAgentHarness,
) -> None:
    h = await _seed_conventions(memory_agent_harness)
    deps = memory_agent_harness.deps
    output = ConventionsOutput.model_validate(
        {
            "create": [
                {"category": "naming", "title": "Seed ladder", "rule": "Egg/Pupa/Seed-rank."},
                {"category": "style", "title": "Status panels", "rule": "Keep 【…】 as [ … ]."},
            ],
            "revise": [
                {"handle": h["Ranks"], "category": "style", "title": "Ranks", "rule": "Use -rank for every grade."}
            ],
            "withdraw": [h["Places"]],
        }
    )

    assert await write_conventions_output(memory_agent_harness.ctx, output) is output

    assert await _stored(memory_agent_harness) == {
        "Ranks": ("Use -rank for every grade.", Creator.AGENT, ReviewStatus.PENDING),
        "Codenames": UNCHANGED["Codenames"],
        "Seed ladder": ("Egg/Pupa/Seed-rank.", Creator.AGENT, ReviewStatus.PENDING),
        "Status panels": ("Keep 【…】 as [ … ].", Creator.AGENT, ReviewStatus.PENDING),
    }
    categories = {
        row.title: row.category
        for row in await read_conventions(memory_agent_harness.db, memory_agent_harness.group_id)
    }
    assert categories["Status panels"] == categories["Ranks"] == ConventionCategory.STYLE
    recorded_on = {
        row.title: row.recorded_on
        for row in await read_conventions(memory_agent_harness.db, memory_agent_harness.group_id)
    }
    chapter_content_id = deps.mem_access_context.chapter_content_id
    assert recorded_on == {
        "Ranks": chapter_content_id,
        "Codenames": None,
        "Seed ladder": chapter_content_id,
        "Status panels": chapter_content_id,
    }


@pytest.mark.parametrize(
    ("bad_target", "message"),
    [("c9", "Unknown convention handles: c9"), ("Codenames", "are approved, rejected, or user-written")],
)
async def test_an_unknown_or_locked_handle_rolls_back_the_whole_attempt(
    memory_agent_harness: MemoryAgentHarness, bad_target: str, message: str
) -> None:
    h = await _seed_conventions(memory_agent_harness)
    output = ConventionsOutput.model_validate(
        {
            "create": [{"category": "naming", "title": "Seed ladder", "rule": "Egg/Pupa/Seed-rank."}],
            "revise": [{"handle": h["Ranks"], "category": "naming", "title": "Ranks", "rule": "Changed."}],
            "withdraw": [h.get(bad_target, bad_target)],
        }
    )

    with pytest.raises(ModelRetry, match=message):
        await write_conventions_output(memory_agent_harness.ctx, output)

    assert await _stored(memory_agent_harness) == UNCHANGED


async def test_a_draft_approved_after_the_context_was_built_is_locked(
    memory_agent_harness: MemoryAgentHarness,
) -> None:
    h = await _seed_conventions(memory_agent_harness)
    ranks = await memory_agent_harness.db.get(
        TranslationConvention, memory_agent_harness.deps.convention_handles.get_uuid(h["Ranks"])
    )
    assert ranks is not None
    ranks.review_status = ReviewStatus.APPROVED
    await memory_agent_harness.db.commit()

    with pytest.raises(ModelRetry, match=f"{h['Ranks']} are approved"):
        await write_conventions_output(memory_agent_harness.ctx, ConventionsOutput(withdraw=[h["Ranks"]]))


async def test_agent_retries_after_a_rejected_attempt_and_only_the_retry_is_saved(
    memory_agent_harness: MemoryAgentHarness,
) -> None:
    """FunctionModel stands in for inference; validation, retries, and writes are real."""
    h = await _seed_conventions(memory_agent_harness)
    deps = memory_agent_harness.deps
    calls = 0

    def respond(messages, info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        output = {
            "create": [{"category": "naming", "title": "Seed ladder", "rule": "Egg/Pupa/Seed-rank."}],
            "withdraw": [h["Codenames"]] if calls == 1 else [h["Places"]],
        }
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, output)])

    agent = Agent(FunctionModel(respond), deps_type=MemAgentDeps, output_type=ConventionsOutput)
    agent.output_validator(write_conventions_output)

    result = await agent.run("Summarize conventions.", deps=deps)

    assert calls == 2
    feedback = [
        str(part.content)
        for message in result.all_messages()
        for part in message.parts
        if isinstance(part, ToolReturnPart)
    ]
    assert len(feedback) == 2 and "Nothing from this attempt was saved" in feedback[0]
    # The first attempt's create was rolled back, so the convention exists once.
    assert await _stored(memory_agent_harness) == {
        "Ranks": UNCHANGED["Ranks"],
        "Codenames": UNCHANGED["Codenames"],
        "Seed ladder": ("Egg/Pupa/Seed-rank.", Creator.AGENT, ReviewStatus.PENDING),
    }
