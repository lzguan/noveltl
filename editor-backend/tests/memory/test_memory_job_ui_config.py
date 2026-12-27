import pytest
from pydantic import ValidationError

from src.config_forms.spec import PresetsNode, ToggleNode
from src.memory.agent.config import (
    RecordMemoriesStageConfig,
    SummarizeConventionsStageConfig,
    TranslateTermsStageConfig,
)
from src.memory.agent.types import TOOLSET_NAMES
from src.memory.agent.ui_config import (
    DEFAULT_MEMORY_MODEL,
    MemoryJobUIConfig,
    build_memory_job_form_spec,
    compile_memory_job_ui_config,
)


def test_default_memory_job_ui_config_compiles_all_three_stages_with_low_thinking() -> None:
    spec = build_memory_job_form_spec()
    config = MemoryJobUIConfig.model_validate(spec.defaults)
    compiled = compile_memory_job_ui_config(config)

    assert len(compiled.stages) == 3
    record, conventions, translate = compiled.stages
    assert isinstance(record, RecordMemoriesStageConfig)
    assert isinstance(conventions, SummarizeConventionsStageConfig)
    assert isinstance(translate, TranslateTermsStageConfig)

    assert record.model_name == DEFAULT_MEMORY_MODEL
    assert conventions.model_name == DEFAULT_MEMORY_MODEL
    assert translate.model_name == DEFAULT_MEMORY_MODEL
    assert translate.include_conventions is True

    assert set(record.toolsets) == {
        "continuity_summary",
        "glossary_terms",
        "glossary_definitions_read",
        "glossary_definitions_write",
        "glossary_relations_read",
        "glossary_relations_write",
        "glossary_aliases_write",
        "glossary_events_read",
        "glossary_events_write",
        "glossary_character_read",
        "glossary_character_write",
        "glossary_gender_advanced_facts_write",
    }


def test_every_preset_in_form_spec_compiles_to_valid_toolsets() -> None:
    spec = build_memory_job_form_spec()
    record_node = spec.nodes[0]
    assert isinstance(record_node, ToggleNode)
    presets_node = record_node.children[1]
    assert isinstance(presets_node, PresetsNode)

    compiled_by_preset: dict[str, set[str]] = {}
    for preset in presets_node.presets:
        merged = {**spec.defaults, **preset.values}
        compiled = compile_memory_job_ui_config(MemoryJobUIConfig.model_validate(merged))
        record = compiled.stages[0]
        assert isinstance(record, RecordMemoriesStageConfig)
        compiled_by_preset[preset.id] = set(record.toolsets)

    assert compiled_by_preset["full"] == set(TOOLSET_NAMES)
    assert {"glossary_cultivation_write", "glossary_artifacts"} <= compiled_by_preset["cultivation"]
    assert {
        "glossary_gender_advanced_relations_write",
        "glossary_gender_advanced_events_read",
        "glossary_gender_advanced_events_write",
        "glossary_gender_transformation",
        "glossary_impersonation_write",
    } <= compiled_by_preset["gender-bend"]


def test_compiler_ignores_child_toggles_when_parent_is_disabled() -> None:
    config = MemoryJobUIConfig(
        track_definitions=False,
        track_artifacts=True,
        track_gender=False,
        track_gender_perceptions=True,
        track_gender_events=True,
        summarize_conventions=False,
        translate_terms=False,
    )
    compiled = compile_memory_job_ui_config(config)
    [record] = compiled.stages
    assert isinstance(record, RecordMemoriesStageConfig)
    assert "glossary_artifacts" not in record.toolsets
    assert "glossary_definitions_read" not in record.toolsets
    assert "glossary_gender_advanced_facts_write" not in record.toolsets
    assert "glossary_gender_advanced_relations_write" not in record.toolsets
    assert "glossary_gender_advanced_events_write" not in record.toolsets
    assert "glossary_gender_transformation" not in record.toolsets


def test_gender_events_compile_independently_of_gender_perceptions() -> None:
    config = MemoryJobUIConfig(
        track_gender=True,
        track_gender_perceptions=False,
        track_gender_events=True,
        gender_events_keep_first=2,
        gender_events_keep_rolling=5,
        summarize_conventions=False,
        translate_terms=False,
    )
    compiled = compile_memory_job_ui_config(config)
    [record] = compiled.stages
    assert isinstance(record, RecordMemoriesStageConfig)
    assert record.toolsets["glossary_gender_advanced_events_write"] == {
        "keepFirst": 2,
        "keepRolling": 5,
    }
    assert "glossary_gender_advanced_events_read" in record.toolsets
    assert "glossary_gender_advanced_relations_write" not in record.toolsets
    assert "glossary_gender_transformation" not in record.toolsets


def test_requires_at_least_one_stage() -> None:
    with pytest.raises(ValidationError, match="Select at least one stage"):
        MemoryJobUIConfig(
            record_memories=False,
            summarize_conventions=False,
            translate_terms=False,
        )
