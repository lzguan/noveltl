import pytest
from pydantic import ValidationError
from pydantic_ai import ModelRetry
from sqlalchemy import select

from src.memory.agent.toolsets.glossary.terms import add_term, normalize_agent_term_name
from src.memory.plugins.glossary.models import GlossaryTerm
from src.memory.plugins.glossary.schemas import CreateGlossaryTerm, UpdateGlossaryTerm
from src.memory.plugins.glossary.types import TermKind
from tests.fixtures.memory import MemoryAgentHarness


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  白玫 ", "白玫"),
        ("【次元化身】", "次元化身"),
        ("「 次元化身 」", "次元化身"),
        ("“《魔法国度》”", "魔法国度"),
        # Marks inside the name are part of how the source writes it.
        ("‘花园’防卫战", "‘花园’防卫战"),
        ("【次元化身】天赋", "【次元化身】天赋"),
        # Mismatched or unpaired marks are left alone.
        ("【次元化身」", "【次元化身」"),
        ("【", "【"),
    ],
)
def test_agent_term_names_lose_only_whitespace_and_enclosing_marks(raw: str, expected: str) -> None:
    assert normalize_agent_term_name(raw) == expected


def test_user_term_names_are_only_trimmed() -> None:
    assert CreateGlossaryTerm(term="  【次元化身】 ").term == "【次元化身】"
    assert UpdateGlossaryTerm(term=" 白玫\n").term == "白玫"
    with pytest.raises(ValidationError):
        CreateGlossaryTerm(term="   ")


async def test_agent_adds_the_normalized_term_and_rejects_names_that_normalize_to_nothing(
    memory_agent_harness: MemoryAgentHarness,
) -> None:
    ctx = memory_agent_harness.ctx

    assert await add_term(ctx, "【次元化身】", TermKind.TECHNIQUE) == "Term 次元化身 added successfully."
    with pytest.raises(ModelRetry, match="already exists"):
        await add_term(ctx, " 次元化身 ", TermKind.TECHNIQUE)
    with pytest.raises(ModelRetry, match="empty"):
        await add_term(ctx, "“ ”", TermKind.OTHER)

    stored = await memory_agent_harness.db.scalars(
        select(GlossaryTerm.term).where(GlossaryTerm.memory_group_id == memory_agent_harness.group_id)
    )
    assert list(stored) == ["次元化身"]
