"""Related-category readers let curators find prior claims despite ambiguous classification.

The agent relies on combined filtering/counts before pagination to avoid missing
an existing relationship or occurrence and writing duplicate state.
"""

import pytest
from pydantic_ai import RunContext

from src.memory.agent.dependencies import MemAgentDeps
from src.memory.agent.toolsets.glossary.gender_advanced_events import gender_event_memories
from src.memory.agent.toolsets.glossary.relations import RelationReadCategory, relation_memories
from src.memory.plugins.glossary import access
from src.memory.types import Creator, MemoryType
from tests.fixtures.memory import MemoryAgentHarness


@pytest.fixture
async def related_context(memory_agent_harness: MemoryAgentHarness) -> RunContext[MemAgentDeps]:
    await memory_agent_harness.add_terms("Alpha", "Beta")
    return memory_agent_harness.ctx


@pytest.mark.parametrize(
    "categories",
    [
        ("rank", "membership", "service", "organizational_hierarchy"),
        ("alliance", "commercial_partnership"),
    ],
)
async def test_related_relations_share_filtered_pagination(
    related_context: RunContext[MemAgentDeps],
    categories: tuple[RelationReadCategory, ...],
) -> None:
    ctx = related_context
    for mark in (*categories, "friendship"):
        await access.create_memory(
            ctx.deps.db,
            ctx.deps.mem_access_context,
            Creator.AGENT,
            MemoryType.RELATION,
            ["Alpha", "Beta"],
            f"Alpha and Beta have a formal {mark} relationship.",
            mark=mark,
        )
    await access.create_memory(
        ctx.deps.db,
        ctx.deps.mem_access_context,
        Creator.AGENT,
        MemoryType.RELATION,
        ["Alpha", "Beta"],
        "An unrelated matching-category claim.",
        mark=categories[0],
    )
    await ctx.deps.db.flush()

    combined = await relation_memories(ctx, "Alpha", categories[0], term_search="FORMAL")
    assert combined.count == len(categories)
    assert {row.memory.mark for row in combined.rows} == set(categories)
    for category in categories:
        assert await relation_memories(ctx, "Alpha", category, term_search="FORMAL") == combined
    pages = [
        await relation_memories(ctx, "Alpha", category, skip=index, limit=1, term_search="FORMAL")
        for index, category in enumerate(categories)
    ]
    assert all(page.count == len(categories) for page in pages)
    assert [row for page in pages for row in page.rows] == combined.rows
    friendship = await relation_memories(ctx, "Alpha", "friendship")
    assert friendship.count == 1
    assert friendship.rows[0].memory.mark == "friendship"


async def test_body_swap_and_possession_share_pagination_without_other_events(
    related_context: RunContext[MemAgentDeps],
) -> None:
    ctx = related_context
    for kind in ("body_swap", "possession", "reveal", "transformation"):
        await access.create_memory(
            ctx.deps.db,
            ctx.deps.mem_access_context,
            Creator.AGENT,
            MemoryType.EVENT,
            ["Alpha"],
            f"Alpha experienced {kind}.",
            mark=f"gender.event.{kind}",
        )
    await ctx.deps.db.flush()

    combined = await gender_event_memories(ctx, "Alpha", "body_swap")
    assert combined == await gender_event_memories(ctx, "Alpha", "possession")
    assert combined.count == 2
    assert {row.memory.mark for row in combined.rows} == {"gender.event.body_swap", "gender.event.possession"}
    first = await gender_event_memories(ctx, "Alpha", "possession", limit=1)
    second = await gender_event_memories(ctx, "Alpha", "body_swap", skip=1, limit=1)
    assert first.count == second.count == 2
    assert first.rows + second.rows == combined.rows
    reveal = await gender_event_memories(ctx, "Alpha", "reveal")
    assert reveal.count == 1
    assert reveal.rows[0].memory.mark == "gender.event.reveal"
