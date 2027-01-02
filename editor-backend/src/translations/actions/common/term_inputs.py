from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.memory.models import Memory
from src.memory.plugins.glossary.access import GLOSSARY_PLUGIN_NAME, MAX_ALIAS_EDGES, MAX_ALIAS_TERMS, TERM_NAME_MARKS
from src.memory.plugins.glossary.marks import ALIAS_MARKS
from src.memory.plugins.glossary.models import GlossaryAssociation, GlossaryTerm
from src.memory.plugins.translations.models import TermTranslation
from src.memory.types import MemoryType, ReviewStatus

_TERM_MARKS_TABLE = str.maketrans("", "", TERM_NAME_MARKS)


@dataclass(frozen=True)
class AliasPair:
    first_term: str
    second_term: str
    start_num: int
    end_num: int | None


def _term_mentioned(term_text: str, chapter_text: str) -> bool:
    if not term_text:
        return False
    if term_text in chapter_text:
        return True
    stripped = term_text.translate(_TERM_MARKS_TABLE)
    return bool(stripped) and stripped != term_text and stripped in chapter_text


async def read_term_translation_map(db: AsyncSession, memory_group_id: UUID) -> dict[str, str]:
    statement = (
        select(GlossaryTerm.term, TermTranslation.translation)
        .join(TermTranslation, TermTranslation.term_id == GlossaryTerm.term_id)
        .where(
            GlossaryTerm.memory_group_id == memory_group_id,
            GlossaryTerm.review_status != ReviewStatus.REJECTED,
            TermTranslation.review_status != ReviewStatus.REJECTED,
        )
        .order_by(GlossaryTerm.term)
    )
    return {term: translation for term, translation in await db.execute(statement)}


async def read_alias_pairs(
    db: AsyncSession,
    memory_group_id: UUID,
    *,
    min_chapter_num: int,
    max_chapter_num: int,
) -> list[AliasPair]:
    rows = (
        await db.execute(
            select(
                Memory.memory_id,
                Memory.memory_start_num,
                Memory.memory_end_num,
                GlossaryTerm.term,
                GlossaryTerm.review_status,
            )
            .join(GlossaryAssociation, GlossaryAssociation.memory_id == Memory.memory_id)
            .join(GlossaryTerm, GlossaryTerm.term_id == GlossaryAssociation.term_id)
            .where(
                Memory.memory_group_id == memory_group_id,
                Memory.plugin_name == GLOSSARY_PLUGIN_NAME,
                Memory.memory_type == MemoryType.RELATION,
                Memory.mark.in_(ALIAS_MARKS),
                Memory.memory_review_status != ReviewStatus.REJECTED,
                Memory.memory_start_num <= max_chapter_num,
                or_(Memory.memory_end_num.is_(None), Memory.memory_end_num > min_chapter_num),
                GlossaryTerm.memory_group_id == memory_group_id,
            )
            .order_by(Memory.memory_start_num.desc(), Memory.memory_id, GlossaryTerm.term, GlossaryTerm.term_id)
        )
    ).all()

    bounds_by_memory: dict[UUID, tuple[int, int | None]] = {}
    terms_by_memory: dict[UUID, list[tuple[str, ReviewStatus]]] = {}
    for memory_id, start_num, end_num, term, review_status in rows:
        bounds_by_memory[memory_id] = (start_num, end_num)
        terms_by_memory.setdefault(memory_id, []).append((term, review_status))

    pairs: list[AliasPair] = []
    for memory_id, terms in terms_by_memory.items():
        if len(terms) != 2 or any(status == ReviewStatus.REJECTED for _, status in terms):
            continue
        start_num, end_num = bounds_by_memory[memory_id]
        pairs.append(
            AliasPair(
                first_term=terms[0][0],
                second_term=terms[1][0],
                start_num=start_num,
                end_num=end_num,
            )
        )
    return pairs


def select_chapter_terms(
    translations: Mapping[str, str],
    alias_pairs: Sequence[AliasPair],
    *,
    chapter_num: int,
    chapter_text: str,
    max_alias_terms: int = MAX_ALIAS_TERMS,
    max_alias_edges: int = MAX_ALIAS_EDGES,
) -> dict[str, str]:
    selected_terms = {term for term in translations if _term_mentioned(term, chapter_text)}
    if not alias_pairs or not translations:
        return {term: translations[term] for term in sorted(selected_terms)}

    adjacency: dict[str, list[tuple[str, int]]] = {}
    for edge_index, pair in enumerate(alias_pairs):
        if pair.start_num > chapter_num or (pair.end_num is not None and pair.end_num <= chapter_num):
            continue
        adjacency.setdefault(pair.first_term, []).append((pair.second_term, edge_index))
        adjacency.setdefault(pair.second_term, []).append((pair.first_term, edge_index))

    if not adjacency:
        return {term: translations[term] for term in sorted(selected_terms)}

    for neighbors in adjacency.values():
        neighbors.sort(key=lambda item: (item[0], item[1]))

    mentioned_alias_terms = sorted(term for term in adjacency if _term_mentioned(term, chapter_text))
    if not mentioned_alias_terms:
        return {term: translations[term] for term in sorted(selected_terms)}

    expanded_terms: set[str] = set()
    for seed in mentioned_alias_terms:
        if seed in expanded_terms:
            continue
        component_reached: set[str] = {seed}
        used_edges: set[int] = set()
        queue: deque[str] = deque([seed])
        while queue:
            current = queue.popleft()
            for neighbor, edge_index in adjacency.get(current, ()):
                if edge_index in used_edges:
                    continue
                if len(used_edges) >= max_alias_edges:
                    break
                if neighbor not in component_reached and len(component_reached) >= max_alias_terms:
                    continue
                used_edges.add(edge_index)
                if neighbor not in component_reached:
                    component_reached.add(neighbor)
                    queue.append(neighbor)
            if len(used_edges) >= max_alias_edges:
                break
        expanded_terms.update(component_reached)

    selected_terms.update(term for term in expanded_terms if term in translations)
    return {term: translations[term] for term in sorted(selected_terms)}
