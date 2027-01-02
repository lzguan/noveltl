"""Shared prompt formatting for translation actions."""

import json
from collections.abc import Mapping, Sequence
from typing import Literal

from src.memory.schemas import Memory
from src.translations.records import ConventionContent

type MemoryPromptField = Literal["content", "type", "mark", "plugin", "start_chapter", "end_chapter", "review_status"]


def format_memories(
    memories: list[Memory],
    *,
    fields: tuple[MemoryPromptField, ...] = ("content", "type", "mark"),
) -> str:
    """Format prompt context with zero-based indices into the original list.

    Preserve order and include every entry so returned indices can be resolved
    against the saved candidates. Indices are always included; metadata fields
    are opt-in. Database identifiers stay out of the prompt.
    """
    records: list[dict[str, object]] = []
    for index, memory in enumerate(memories):
        available: dict[MemoryPromptField, object] = {
            "plugin": memory.plugin_name,
            "type": memory.memory_type,
            "mark": memory.mark,
            "content": memory.memory_content,
            "start_chapter": memory.memory_start_num,
            "end_chapter": memory.memory_end_num,
            "review_status": memory.memory_review_status,
        }
        records.append({"index": index, **{field: available[field] for field in fields}})
    return json.dumps(
        records,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def format_memories_for_translation(memories: list[Memory]) -> str:
    if not memories:
        return "(none)"
    lines: list[str] = []
    for memory in memories:
        tag = f"{memory.memory_type}/{memory.mark}" if memory.mark else str(memory.memory_type)
        lines.append(f"- [{tag}] {memory.memory_content}")
    return "\n".join(lines)


def format_terms_for_translation(terms: Mapping[str, str]) -> str:
    if not terms:
        return "(none)"
    return "\n".join(f"{source} -> {target}" for source, target in sorted(terms.items()))


def format_conventions_for_translation(conventions: Sequence[ConventionContent]) -> str:
    if not conventions:
        return "(none)"
    return "\n".join(
        f"- [{convention.category.value}] {convention.title}: {convention.rule}" for convention in conventions
    )
