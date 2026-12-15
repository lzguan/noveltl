"""Shared reads must not let specialized character writers mutate other domains."""

import pytest
from pydantic_ai import FunctionToolset, ModelRetry
from pydantic_ai.capabilities import AbstractCapability, Toolset

from src.memory.agent.agents.recording import resolve_capabilities
from src.memory.agent.dependencies import MemAgentDeps
from src.memory.agent.toolsets.glossary.appearance import (
    expire_appearance_memory,
    new_appearance_memory,
    supersede_appearance_memory,
)
from src.memory.agent.toolsets.glossary.character_state import character_state_memories
from src.memory.agent.toolsets.glossary.cultivation import (
    expire_cultivation_memory,
    new_cultivation_memory,
    supersede_cultivation_memory,
)
from src.memory.agent.toolsets.glossary.facts import expire_fact_memory, new_fact_memory
from src.memory.agent.types import ParsedToolsets
from src.memory.models import Memory
from tests.fixtures.memory import MemoryAgentHarness


def _toolset(capability: AbstractCapability[MemAgentDeps]) -> FunctionToolset[MemAgentDeps]:
    assert isinstance(capability, Toolset)
    assert isinstance(capability.toolset, FunctionToolset)
    return capability.toolset


async def test_character_writers_share_reads_but_preserve_mutation_ownership(
    memory_agent_harness: MemoryAgentHarness,
) -> None:
    await memory_agent_harness.add_terms("Alpha")
    ctx = memory_agent_harness.ctx
    deps = memory_agent_harness.deps
    hair = await new_appearance_memory(ctx, "Alpha", "hair", "Alpha has black hair.")
    attire = await new_appearance_memory(ctx, "Alpha", "attire", "Alpha wears a recurring red uniform.")
    cultivation = await new_cultivation_memory(ctx, "Alpha", "Alpha's spiritual cultivation is stage one.")
    ability = await new_fact_memory(ctx, "Alpha can teleport.", ["Alpha"], "ability")
    state = await character_state_memories(ctx, "Alpha")
    assert state.count == 4
    assert {row.memory.mark for row in state.rows} == {
        "appearance.hair",
        "appearance.attire",
        "cultivation_level",
        "ability",
    }

    memory_agent_harness.advance_to(2)
    with pytest.raises(ModelRetry):
        await expire_fact_memory(ctx, hair)
    with pytest.raises(ModelRetry):
        await expire_appearance_memory(ctx, cultivation)
    with pytest.raises(ModelRetry):
        await expire_cultivation_memory(ctx, attire)
    with pytest.raises(ModelRetry):
        await supersede_appearance_memory(ctx, ability, "Alpha", "hair", "Wrong domain.")
    with pytest.raises(ModelRetry):
        await supersede_cultivation_memory(ctx, attire, "Alpha", "Wrong domain.")
    replacement = await supersede_appearance_memory(ctx, hair, "Alpha", "hair", "Alpha's hair is now white.")
    new_level = await supersede_cultivation_memory(
        ctx, cultivation, "Alpha", "Alpha's spiritual cultivation is stage two."
    )
    await expire_appearance_memory(ctx, attire)
    remaining = await character_state_memories(ctx, "Alpha")
    assert {row.memory.memory_id for row in remaining.rows} == {replacement, new_level, ability}
    ended = await memory_agent_harness.db.get(Memory, deps.memory_handles.get_uuid(hair))
    assert ended is not None
    assert ended.memory_end_num == 2


@pytest.mark.parametrize(
    "writer,expected",
    [
        ("glossary_character_write", "new_fact_memory"),
        ("glossary_appearance_write", "new_appearance_memory"),
        ("glossary_cultivation_write", "new_cultivation_memory"),
        ("glossary_gender_advanced_facts_write", "new_gender_fact_memory"),
        ("glossary_gender_advanced_relations_write", "new_gender_perception_memory"),
    ],
)
def test_character_writers_are_independently_selectable(writer: str, expected: str) -> None:
    capabilities = resolve_capabilities(ParsedToolsets.model_validate({"glossary_character_read": {}, writer: {}}))
    names = [name for capability in capabilities for name in _toolset(capability).tools]
    assert names.count("character_state_memories") == 1
    assert "gender_perception_memories" in names
    assert [name for name in names if name.startswith("new_")] == [expected]
