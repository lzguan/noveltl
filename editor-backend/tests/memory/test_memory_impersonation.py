"""Directional impersonation context stays separate from identity aliases."""

import pytest
from pydantic_ai import ModelRetry
from sqlalchemy import select

from src.memory.agent.toolsets.glossary.aliases import (
    expire_alias_memory,
    supersede_alias_memory,
)
from src.memory.agent.toolsets.glossary.character_state import character_state_memories
from src.memory.agent.toolsets.glossary.impersonation import (
    expire_impersonation_memory,
    new_impersonation_memory,
    supersede_impersonation_memory,
)
from src.memory.agent.toolsets.glossary.relations import (
    expire_relation_memory,
    supersede_relation_memory,
)
from src.memory.models import Memory
from src.memory.plugins.glossary.models import GlossaryAssociation, GlossaryTerm
from src.memory.types import MemoryType
from tests.fixtures.memory import MemoryAgentHarness


@pytest.fixture
async def impersonation_harness(memory_agent_harness: MemoryAgentHarness) -> MemoryAgentHarness:
    await memory_agent_harness.add_terms("Alpha", "Beta", "Gamma", "Delta", "Epsilon")
    return memory_agent_harness


async def test_character_state_keeps_impersonations_separate_and_pages_alias_context(
    impersonation_harness: MemoryAgentHarness,
) -> None:
    ctx = impersonation_harness.ctx
    alias = await impersonation_harness.add_memory(
        ["Alpha", "Beta"], "Alpha is Beta's persona.", MemoryType.RELATION, "alias.persona"
    )
    beta_fact = await impersonation_harness.add_memory(
        ["Beta"], "Beta has black hair.", MemoryType.FACT, "appearance.hair"
    )
    gamma_fact = await impersonation_harness.add_memory(
        ["Gamma"], "Gamma has silver hair.", MemoryType.FACT, "appearance.hair"
    )
    first = await new_impersonation_memory(ctx, "Beta", "Gamma", "He uses Gamma's name.")
    second = await new_impersonation_memory(ctx, "Beta", "Delta", "The ruse is ongoing.")
    third = await new_impersonation_memory(ctx, "Beta", "Epsilon", "This cover remains active.")
    await ctx.deps.db.flush()

    state = await character_state_memories(ctx, "Alpha", limit=1, impersonation_skip=0)
    assert state.count == 1
    assert [row.memory.memory_id for row in state.rows] == [beta_fact]
    assert state.aliases_truncated is False
    assert [row.memory.memory_id for row in state.aliases] == [alias]
    assert state.impersonations.count == 3
    assert len(state.impersonations.rows) == 1

    next_page = await character_state_memories(ctx, "Alpha", limit=1, impersonation_skip=1)
    final_page = await character_state_memories(ctx, "Alpha", limit=1, impersonation_skip=2)
    assert {
        row.memory.memory_id
        for row in state.impersonations.rows + next_page.impersonations.rows + final_page.impersonations.rows
    } == {
        first,
        second,
        third,
    }

    gamma = await character_state_memories(ctx, "Gamma")
    assert [row.memory.memory_id for row in gamma.rows] == [gamma_fact]
    assert [row.memory.memory_id for row in gamma.impersonations.rows] == [first]
    first_row = gamma.impersonations.rows[0]
    assert {term.term for term in first_row.terms} == {"Beta", "Gamma"}
    assert first_row.memory.memory_content == "Beta is impersonating Gamma. He uses Gamma's name."


async def test_impersonation_supersession_is_directional_and_isolated_from_generic_lifecycles(
    impersonation_harness: MemoryAgentHarness,
) -> None:
    ctx = impersonation_harness.ctx
    with pytest.raises(ModelRetry):
        await new_impersonation_memory(ctx, "Alpha", "Alpha", "Impossible self impersonation.")

    original_handle = await new_impersonation_memory(ctx, "Alpha", "Beta", "The initial disguise.")
    original_id = ctx.deps.memory_handles.get_uuid(original_handle)
    original = await ctx.deps.db.get(Memory, original_id)
    assert original is not None
    assert original.mark == "impersonation"
    assert original.memory_content == "Alpha is impersonating Beta. The initial disguise."
    assert {
        term
        for term in await ctx.deps.db.scalars(
            select(GlossaryTerm.term)
            .join(GlossaryAssociation, GlossaryAssociation.term_id == GlossaryTerm.term_id)
            .where(GlossaryAssociation.memory_id == original_id)
        )
    } == {"Alpha", "Beta"}

    impersonation_harness.advance_to(2)
    with pytest.raises(ModelRetry):
        await supersede_alias_memory(ctx, original_handle, "Wrong writer.", ["Alpha", "Beta"], "persona")
    with pytest.raises(ModelRetry):
        await expire_alias_memory(ctx, original_handle)
    with pytest.raises(ModelRetry):
        await supersede_relation_memory(ctx, original_handle, "Wrong writer.", "friendship")
    with pytest.raises(ModelRetry):
        await expire_relation_memory(ctx, original_handle)

    successor_handle = await supersede_impersonation_memory(
        ctx, original_handle, "Beta", "Alpha", "The direction has reversed."
    )
    successor_id = ctx.deps.memory_handles.get_uuid(successor_handle)
    successor = await ctx.deps.db.get(Memory, successor_id)
    await ctx.deps.db.refresh(original)
    assert successor is not None
    assert successor.mark == "impersonation"
    assert successor.supersedes_memory_id == original_id
    assert successor.memory_content == "Beta is impersonating Alpha. The direction has reversed."
    assert original.memory_end_num == 2
    assert [row.memory.memory_id for row in (await character_state_memories(ctx, "Alpha")).impersonations.rows] == [
        successor_handle
    ]


async def test_expiring_impersonation_preserves_earlier_history(
    impersonation_harness: MemoryAgentHarness,
) -> None:
    ctx = impersonation_harness.ctx
    handle = await new_impersonation_memory(ctx, "Alpha", "Beta", "The disguise is established.")
    memory_id = ctx.deps.memory_handles.get_uuid(handle)

    impersonation_harness.advance_to(2)
    assert await expire_impersonation_memory(ctx, handle) == f"Memory {handle} expired successfully."
    memory = await ctx.deps.db.get(Memory, memory_id)
    assert memory is not None and memory.memory_end_num == 2
    assert (await character_state_memories(ctx, "Alpha")).impersonations.count == 0

    impersonation_harness.advance_to(1)
    earlier = await character_state_memories(ctx, "Alpha")
    assert [row.memory.memory_id for row in earlier.impersonations.rows] == [handle]
