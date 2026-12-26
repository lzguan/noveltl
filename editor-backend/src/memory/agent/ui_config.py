from functools import cache
from typing import Self

from pydantic import ConfigDict, Field, model_validator

from src.config_forms.spec import (
    FormPreset,
    FormSpec,
    FormValue,
    NumberNode,
    PresetsNode,
    SectionNode,
    SelectNode,
    SelectOption,
    ToggleNode,
)
from src.memory.agent.config import (
    JobParamsV3,
    RecordMemoriesStageConfig,
    StageConfig,
    SummarizeConventionsStageConfig,
    TranslateTermsStageConfig,
)
from src.memory.agent.types import MODEL_METADATA, ModelName, OccurrenceRetentionConfig
from src.schemas import Model

DEFAULT_MEMORY_MODEL: ModelName = "deepseek:deepseek-v4-flash-low"


class MemoryJobUIConfig(Model):
    model_config = ConfigDict(extra="forbid")

    record_memories: bool = True
    record_model: ModelName = DEFAULT_MEMORY_MODEL
    track_summaries: bool = True
    track_terms: bool = True
    track_definitions: bool = True
    track_artifacts: bool = False
    track_relations: bool = True
    track_aliases: bool = True
    track_events: bool = True
    track_gender: bool = True
    track_gender_perceptions: bool = False
    track_gender_transformations: bool = False
    gender_events_keep_first: int = Field(default=1, ge=0, le=20)
    gender_events_keep_rolling: int = Field(default=3, ge=0, le=20)
    track_character_attributes: bool = True
    track_appearance: bool = False
    track_cultivation: bool = False
    track_impersonation: bool = False

    summarize_conventions: bool = True
    conventions_model: ModelName = DEFAULT_MEMORY_MODEL

    translate_terms: bool = True
    translation_model: ModelName = DEFAULT_MEMORY_MODEL
    include_conventions: bool = True

    @model_validator(mode="after")
    def require_stage(self) -> Self:
        if not (self.record_memories or self.summarize_conventions or self.translate_terms):
            raise ValueError("Select at least one stage.")
        return self


_STANDARD_TRACKING: dict[str, FormValue] = {
    "trackSummaries": True,
    "trackTerms": True,
    "trackDefinitions": True,
    "trackArtifacts": False,
    "trackRelations": True,
    "trackAliases": True,
    "trackEvents": True,
    "trackGender": True,
    "trackGenderPerceptions": False,
    "trackGenderTransformations": False,
    "trackCharacterAttributes": True,
    "trackAppearance": False,
    "trackCultivation": False,
    "trackImpersonation": False,
}


def compile_memory_job_ui_config(config: MemoryJobUIConfig) -> JobParamsV3:
    stages: list[StageConfig] = []

    if config.record_memories:
        toolsets: dict[str, dict[str, int]] = {}
        if config.track_summaries:
            toolsets["continuity_summary"] = {}
        if config.track_terms:
            toolsets["glossary_terms"] = {}
        if config.track_definitions:
            toolsets["glossary_definitions_read"] = {}
            toolsets["glossary_definitions_write"] = {}
            if config.track_artifacts:
                toolsets["glossary_artifacts"] = {}
        if config.track_relations:
            toolsets["glossary_relations_write"] = {}
        if config.track_aliases:
            toolsets["glossary_aliases_write"] = {}
        if config.track_relations or config.track_aliases:
            toolsets["glossary_relations_read"] = {}
        if config.track_events:
            toolsets["glossary_events_read"] = {}
            toolsets["glossary_events_write"] = {}

        if config.track_gender:
            toolsets["glossary_gender_advanced_facts_write"] = {}
            if config.track_gender_perceptions:
                toolsets["glossary_gender_advanced_relations_write"] = {}
                if config.track_gender_transformations:
                    retention = OccurrenceRetentionConfig(
                        keep_first=config.gender_events_keep_first,
                        keep_rolling=config.gender_events_keep_rolling,
                    )
                    toolsets["glossary_gender_advanced_events_read"] = {}
                    toolsets["glossary_gender_advanced_events_write"] = retention.model_dump(
                        mode="json",
                        by_alias=True,
                    )
                    toolsets["glossary_gender_transformation"] = {}

        if config.track_character_attributes:
            toolsets["glossary_character_write"] = {}
        if config.track_appearance:
            toolsets["glossary_appearance_write"] = {}
        if config.track_cultivation:
            toolsets["glossary_cultivation_write"] = {}
        if config.track_impersonation:
            toolsets["glossary_impersonation_write"] = {}

        if (
            config.track_gender
            or config.track_character_attributes
            or config.track_appearance
            or config.track_cultivation
            or config.track_impersonation
        ):
            toolsets["glossary_character_read"] = {}

        stages.append(
            RecordMemoriesStageConfig(
                model_name=config.record_model,
                toolsets=toolsets,
            )
        )

    if config.summarize_conventions:
        stages.append(SummarizeConventionsStageConfig(model_name=config.conventions_model))

    if config.translate_terms:
        stages.append(
            TranslateTermsStageConfig(
                model_name=config.translation_model,
                include_conventions=config.include_conventions,
            )
        )

    return JobParamsV3(stages=stages)


@cache
def build_memory_job_form_spec() -> FormSpec:
    model_options = [SelectOption(value=metadata.name, label=metadata.label) for metadata in MODEL_METADATA]
    defaults = MemoryJobUIConfig().model_dump(mode="json", by_alias=True)

    return FormSpec(
        defaults=defaults,
        nodes=[
            ToggleNode(
                id="recordMemories",
                label="Record memories",
                children=[
                    SelectNode(id="recordModel", label="Model", options=model_options),
                    PresetsNode(
                        label="Tracking preset",
                        presets=[
                            FormPreset(
                                id="standard",
                                label="Standard",
                                description=(
                                    "Summaries, terms, definitions, relations, aliases, events, "
                                    "gender, and character attributes."
                                ),
                                values=_STANDARD_TRACKING,
                            ),
                            FormPreset(
                                id="cultivation",
                                label="Cultivation",
                                description="Standard plus cultivation realms and fantastical items guidance.",
                                values={
                                    **_STANDARD_TRACKING,
                                    "trackCultivation": True,
                                    "trackArtifacts": True,
                                },
                            ),
                            FormPreset(
                                id="gender-bend",
                                label="Gender-bend",
                                description=(
                                    "Standard plus gender perceptions, gender transformations/events, "
                                    "and impersonation."
                                ),
                                values={
                                    **_STANDARD_TRACKING,
                                    "trackGenderPerceptions": True,
                                    "trackGenderTransformations": True,
                                    "trackImpersonation": True,
                                },
                            ),
                            FormPreset(
                                id="full",
                                label="Full",
                                description="Every memory category enabled (including appearance and all guidance).",
                                values={
                                    **_STANDARD_TRACKING,
                                    "trackArtifacts": True,
                                    "trackGenderPerceptions": True,
                                    "trackGenderTransformations": True,
                                    "trackAppearance": True,
                                    "trackCultivation": True,
                                    "trackImpersonation": True,
                                },
                            ),
                        ],
                    ),
                    SectionNode(
                        title="Customize categories",
                        collapsible=True,
                        default_open=False,
                        children=[
                            ToggleNode(
                                id="trackSummaries",
                                label="Continuity summaries",
                                description="Summarize recent chapters for ongoing plot context.",
                            ),
                            ToggleNode(
                                id="trackTerms",
                                label="Terms & names",
                                description="Track recurring characters, places, factions, and terms.",
                            ),
                            ToggleNode(
                                id="trackDefinitions",
                                label="Definitions",
                                description="Track term meanings and descriptions.",
                                children=[
                                    ToggleNode(
                                        id="trackArtifacts",
                                        label="Fantastical items guidance",
                                        description="Extra guidance for magical artifacts and items.",
                                    )
                                ],
                            ),
                            ToggleNode(
                                id="trackRelations",
                                label="Relationships",
                                description="Track kinship, mentorship, rivalry, and faction ties.",
                            ),
                            ToggleNode(
                                id="trackAliases",
                                label="Aliases",
                                description="Track alternate names, titles, and nicknames.",
                            ),
                            ToggleNode(
                                id="trackEvents",
                                label="Events",
                                description="Track recent chapter-level story events.",
                            ),
                            ToggleNode(
                                id="trackGender",
                                label="Gender",
                                description="Track character genders and pronoun usage.",
                                children=[
                                    ToggleNode(
                                        id="trackGenderPerceptions",
                                        label="Gender perceptions",
                                        description="Track how characters perceive other characters' genders.",
                                        children=[
                                            ToggleNode(
                                                id="trackGenderTransformations",
                                                label="Gender transformations & events",
                                                description="Track gender-swap events and transformation guidance.",
                                                children=[
                                                    NumberNode(
                                                        id="genderEventsKeepFirst",
                                                        label="Keep first",
                                                        description=(
                                                            "Number of earliest occurrences to keep active "
                                                            "per exact subject."
                                                        ),
                                                        integer=True,
                                                        min=0,
                                                        max=20,
                                                    ),
                                                    NumberNode(
                                                        id="genderEventsKeepRolling",
                                                        label="Keep rolling",
                                                        description=(
                                                            "Size of the newest-occurrence FIFO window "
                                                            "per exact subject."
                                                        ),
                                                        integer=True,
                                                        min=0,
                                                        max=20,
                                                    ),
                                                ],
                                            )
                                        ],
                                    )
                                ],
                            ),
                            ToggleNode(
                                id="trackCharacterAttributes",
                                label="Character attributes",
                                description="Track age, species, abilities, and limitations.",
                            ),
                            ToggleNode(
                                id="trackAppearance",
                                label="Appearance",
                                description="Track physical descriptions and attire.",
                            ),
                            ToggleNode(
                                id="trackCultivation",
                                label="Cultivation",
                                description="Track cultivation realms and progression.",
                            ),
                            ToggleNode(
                                id="trackImpersonation",
                                label="Impersonation & disguises",
                                description="Track characters disguising themselves as others.",
                            ),
                        ],
                    ),
                ],
            ),
            ToggleNode(
                id="summarizeConventions",
                label="Summarize naming conventions",
                children=[
                    SelectNode(id="conventionsModel", label="Conventions model", options=model_options),
                ],
            ),
            ToggleNode(
                id="translateTerms",
                label="Translate glossary terms",
                children=[
                    SelectNode(id="translationModel", label="Term translation model", options=model_options),
                    ToggleNode(id="includeConventions", label="Follow naming conventions"),
                ],
            ),
        ],
    )
