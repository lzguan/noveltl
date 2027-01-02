from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from uuid import UUID

from sqlalchemy import select

from src.files.dependencies import get_async_object_store
from src.memory.models import MemoryGroup
from src.memory.plugins.glossary.access import GLOSSARY_PLUGIN_NAME, TERM_NAME_MARKS
from src.memory.plugins.glossary.marks import (
    ALIAS_MARKS,
    APPEARANCE_MARK,
    CULTIVATION_MARK,
    FACT_CATEGORIES,
    GENDER_MARK,
    IMPERSONATION_MARK,
    RELATION_WRITE_CATEGORIES,
)
from src.memory.plugins.glossary.models import GlossaryAssociation, GlossaryTerm
from src.memory.schemas import Memory
from src.memory.types import MemoryType, ReviewStatus
from src.translations.actions.actions import (
    ActionStepSpec,
    ActionTaskContext,
    FinalStepSpec,
    RetryPlan,
    TaskUpdate,
    register_steps,
)
from src.translations.actions.common.files import store_lines
from src.translations.actions.common.inputs import (
    group_by_chapter,
    resolve_inputs,
    select_streams,
    stage_types,
)
from src.translations.actions.common.outputs import output_records
from src.translations.actions.common.task_updates import apply_task_update
from src.translations.actions.configs import FilterMemoriesConfig, MemoryFilterCategory
from src.translations.actions.execution.taskiq_actions import TaskiqActionCallbacks
from src.translations.actions.registry import ACTION_CALLBACKS
from src.translations.broker import broker, schedule_source
from src.translations.jsonl import encode_translation_record
from src.translations.models import TranslationJob, TranslationJobChapter, TranslationStage, TranslationTask
from src.translations.records import ChapterRecord, MemoriesRecord
from src.translations.task_names import FILTER_MEMORIES_FILTER
from src.translations.types import TranslationTaskStatus as State

_LEASE_SECONDS = 300

_ALIAS_AND_IMPERSONATION_MARKS = frozenset((*ALIAS_MARKS, IMPERSONATION_MARK))
_RELATION_MARKS = frozenset(RELATION_WRITE_CATEGORIES)
_CHARACTER_FACT_MARKS = frozenset(FACT_CATEGORIES)
_TERM_MARKS_TABLE = str.maketrans("", "", TERM_NAME_MARKS)


def classify_memory_category(memory: Memory) -> MemoryFilterCategory:
    mark = memory.mark
    if mark is None:
        return (
            MemoryFilterCategory.DEFINITIONS
            if memory.memory_type == MemoryType.DEFINITION
            else MemoryFilterCategory.UNMARKED
        )
    if mark == GENDER_MARK or mark.startswith(f"{GENDER_MARK}."):
        return MemoryFilterCategory.GENDER
    if mark in _ALIAS_AND_IMPERSONATION_MARKS:
        return MemoryFilterCategory.ALIASES
    if mark in _RELATION_MARKS:
        return MemoryFilterCategory.RELATIONS
    if mark == CULTIVATION_MARK:
        return MemoryFilterCategory.CULTIVATION
    if mark == APPEARANCE_MARK or mark.startswith(f"{APPEARANCE_MARK}."):
        return MemoryFilterCategory.APPEARANCE
    if mark in _CHARACTER_FACT_MARKS:
        return MemoryFilterCategory.CHARACTER_FACTS
    return (
        MemoryFilterCategory.DEFINITIONS
        if memory.memory_type == MemoryType.DEFINITION
        else MemoryFilterCategory.UNMARKED
    )


def _term_mentioned(term_text: str, chapter_text: str) -> bool:
    if not term_text:
        return False
    if term_text in chapter_text:
        return True
    stripped = term_text.translate(_TERM_MARKS_TABLE)
    return bool(stripped) and stripped != term_text and stripped in chapter_text


def filter_chapter_memories(
    memories: Sequence[Memory],
    *,
    chapter_text: str,
    chapter_num: int | None,
    config: FilterMemoriesConfig,
    term_names_by_id: Mapping[UUID, str] = {},
    term_ids_by_memory_id: Mapping[UUID, frozenset[UUID]] = {},
) -> list[Memory]:
    if config.review_statuses is not None:
        allowed_statuses = frozenset(config.review_statuses)
        candidates = [memory for memory in memories if memory.memory_review_status in allowed_statuses]
    else:
        candidates = list(memories)

    kept_summary_ids: set[UUID] | None = None
    if config.max_summaries is not None:
        summaries = [memory for memory in candidates if memory.memory_type == MemoryType.SUMMARY]
        summaries.sort(key=lambda memory: (-memory.memory_start_num, str(memory.memory_id)))
        kept_summary_ids = {memory.memory_id for memory in summaries[: config.max_summaries]}

    active_term_ids: set[UUID] = set()
    if config.only_mentioned_terms:
        candidate_term_ids: set[UUID] = set()
        for memory in candidates:
            if memory.plugin_name == GLOSSARY_PLUGIN_NAME:
                candidate_term_ids.update(term_ids_by_memory_id.get(memory.memory_id, frozenset()))
        mentioned_term_ids = {
            term_id
            for term_id in candidate_term_ids
            if _term_mentioned(term_names_by_id.get(term_id, ""), chapter_text)
        }
        active_term_ids = set(mentioned_term_ids)
        if config.expand_aliases and mentioned_term_ids:
            for memory in candidates:
                if memory.plugin_name == GLOSSARY_PLUGIN_NAME and memory.mark in ALIAS_MARKS:
                    linked = term_ids_by_memory_id.get(memory.memory_id, frozenset())
                    if linked & mentioned_term_ids:
                        active_term_ids.update(linked)

    allowed_categories = None if config.categories is None else frozenset(config.categories)

    kept: list[Memory] = []
    for memory in candidates:
        if memory.memory_type == MemoryType.SUMMARY:
            if kept_summary_ids is None or memory.memory_id in kept_summary_ids:
                kept.append(memory)
            continue

        if allowed_categories is not None and classify_memory_category(memory) not in allowed_categories:
            continue

        if (
            config.event_lookback_chapters is not None
            and memory.memory_type == MemoryType.EVENT
            and chapter_num is not None
            and chapter_num - memory.memory_start_num > config.event_lookback_chapters
        ):
            continue

        if config.only_mentioned_terms and memory.plugin_name == GLOSSARY_PLUGIN_NAME:
            linked = term_ids_by_memory_id.get(memory.memory_id, frozenset())
            if not linked:
                continue
            if (
                config.require_all_relation_terms
                and memory.memory_type == MemoryType.RELATION
                and memory.mark not in _ALIAS_AND_IMPERSONATION_MARKS
            ):
                if not (linked <= active_term_ids):
                    continue
            elif not (linked & active_term_ids):
                continue

        kept.append(memory)

    return kept


async def _load_chapter_nums(context: ActionTaskContext, stage: TranslationStage) -> dict[UUID, int]:
    rows = (
        await context.db.execute(
            select(TranslationJobChapter.chapter_id, TranslationJobChapter.chapter_num).where(
                TranslationJobChapter.job_id == stage.job_id,
                TranslationJobChapter.batch_id == context.task.batch_id,
            )
        )
    ).all()
    await context.db.commit()
    return {chapter_id: chapter_num for chapter_id, chapter_num in rows}


async def _load_glossary_term_links(
    context: ActionTaskContext,
    stage: TranslationStage,
    candidate_memory_ids: Collection[UUID],
) -> tuple[dict[UUID, str], dict[UUID, frozenset[UUID]]]:
    if not candidate_memory_ids:
        return {}, {}
    rows = (
        await context.db.execute(
            select(
                GlossaryAssociation.memory_id,
                GlossaryTerm.term_id,
                GlossaryTerm.term,
                GlossaryTerm.review_status,
            )
            .join(GlossaryTerm, GlossaryTerm.term_id == GlossaryAssociation.term_id)
            .join(MemoryGroup, MemoryGroup.memory_group_id == GlossaryTerm.memory_group_id)
            .join(TranslationJob, TranslationJob.novel_id == MemoryGroup.novel_id)
            .where(
                TranslationJob.job_id == stage.job_id,
                GlossaryAssociation.memory_id.in_(candidate_memory_ids),
            )
        )
    ).all()
    await context.db.commit()
    term_names_by_id: dict[UUID, str] = {}
    mutable_links: dict[UUID, set[UUID]] = {}
    for memory_id, term_id, term, review_status in rows:
        mutable_links.setdefault(memory_id, set()).add(term_id)
        if review_status != ReviewStatus.REJECTED:
            term_names_by_id[term_id] = term
    return term_names_by_id, {memory_id: frozenset(term_ids) for memory_id, term_ids in mutable_links.items()}


@apply_task_update
async def filter_stage(context: ActionTaskContext) -> TaskUpdate:
    stage = await context.db.get(TranslationStage, context.task.stage_id)
    if stage is None or stage.action != "filter_memories":
        raise ValueError("Memory filtering requires a filter_memories stage")
    config = FilterMemoriesConfig.model_validate(stage.config)

    chapter_nums = await _load_chapter_nums(context, stage) if config.event_lookback_chapters is not None else {}
    types = await stage_types(context.db, stage)
    store = get_async_object_store()

    if config.only_mentioned_terms:
        batch_inputs: list[tuple[ChapterRecord, MemoriesRecord]] = []
        records = select_streams(resolve_inputs(context, store, stage, types.before), types.signature.inputs)
        async for inputs in group_by_chapter(records, types.signature.inputs):
            chapter, memories = inputs["chapter"], inputs["memories"]
            if not isinstance(chapter, ChapterRecord) or not isinstance(memories, MemoriesRecord):
                raise ValueError("Memory filtering requires chapter and memories records in their respective streams")
            batch_inputs.append((chapter, memories))
        candidate_memory_ids = {
            memory.memory_id
            for _, memories in batch_inputs
            for memory in memories.payload
            if memory.plugin_name == GLOSSARY_PLUGIN_NAME
        }
        term_names_by_id, term_ids_by_memory_id = await _load_glossary_term_links(context, stage, candidate_memory_ids)

        async def filtered() -> AsyncIterator[MemoriesRecord]:
            for chapter, memories in batch_inputs:
                chapter_text = f"{chapter.title}\n{chapter.payload}" if chapter.title else chapter.payload
                yield MemoriesRecord(
                    chapter_id=memories.chapter_id,
                    stream=memories.stream,
                    payload=filter_chapter_memories(
                        memories.payload,
                        chapter_text=chapter_text,
                        chapter_num=chapter_nums.get(chapter.chapter_id),
                        config=config,
                        term_names_by_id=term_names_by_id,
                        term_ids_by_memory_id=term_ids_by_memory_id,
                    ),
                )
    else:

        async def filtered() -> AsyncIterator[MemoriesRecord]:
            records = select_streams(resolve_inputs(context, store, stage, types.before), types.signature.inputs)
            async for inputs in group_by_chapter(records, types.signature.inputs):
                chapter, memories = inputs["chapter"], inputs["memories"]
                if not isinstance(chapter, ChapterRecord) or not isinstance(memories, MemoriesRecord):
                    raise ValueError(
                        "Memory filtering requires chapter and memories records in their respective streams"
                    )
                chapter_text = f"{chapter.title}\n{chapter.payload}" if chapter.title else chapter.payload
                yield MemoriesRecord(
                    chapter_id=memories.chapter_id,
                    stream=memories.stream,
                    payload=filter_chapter_memories(
                        memories.payload,
                        chapter_text=chapter_text,
                        chapter_num=chapter_nums.get(chapter.chapter_id),
                        config=config,
                    ),
                )

    output = output_records(context, store, stage, filtered(), types)
    output_file_id = await store_lines(context, store, (encode_translation_record(record) async for record in output))
    return TaskUpdate(output_file_id=output_file_id)


def plan_retry(task: TranslationTask) -> RetryPlan:
    if task.status == State.COMPLETE:
        raise ValueError("Cannot retry a completed task")
    return RetryPlan(status=State.READY, clear_output_file=True, clear_next_poll=True)


STEPS: tuple[ActionStepSpec, ...] = (
    FinalStepSpec(
        filter_stage,
        step_name=FILTER_MEMORIES_FILTER,
        expect=State.READY,
        during=State.FINALIZING,
        lease_seconds=_LEASE_SECONDS,
    ),
)

callbacks = TaskiqActionCallbacks(broker, schedule_source, ACTION_CALLBACKS)
register_steps(callbacks, STEPS, retry_planner=plan_retry)
