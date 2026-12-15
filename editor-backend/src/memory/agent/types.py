from dataclasses import dataclass
from typing import Annotated, Literal, get_args

from pydantic import ConfigDict, Field, model_validator

from src.schemas import Model

type ModelName = Literal[
    "deepseek:deepseek-v4-flash-none", "deepseek:deepseek-v4-flash-low", "inception:mercury-2.5-low"
]
MODEL_NAMES: tuple[ModelName, ...] = get_args(ModelName.__value__)
type ToolsetName = Literal[
    "continuity_summary",
    "glossary_terms",
    "glossary_definitions_read",
    "glossary_definitions_write",
    "glossary_relations_read",
    "glossary_relations_write",
    "glossary_aliases_write",
    "glossary_impersonation_write",
    "glossary_character_read",
    "glossary_character_write",
    "glossary_appearance_write",
    "glossary_cultivation_write",
    "glossary_gender_advanced_facts_write",
    "glossary_gender_advanced_relations_write",
    "glossary_events_read",
    "glossary_events_write",
    "glossary_gender_advanced_events_read",
    "glossary_gender_advanced_events_write",
    "glossary_gender_transformation",
    "glossary_artifacts",
]

type ToolsetKind = Literal["memory", "guidance"]


@dataclass(frozen=True)
class ModelMetadata:
    name: ModelName
    label: str
    description: str


MODEL_METADATA: tuple[ModelMetadata, ...] = (
    ModelMetadata(
        "deepseek:deepseek-v4-flash-none",
        "DeepSeek V4 Flash (No thinking)",
        "DeepSeek V4 Flash with thinking disabled.",
    ),
    ModelMetadata(
        "deepseek:deepseek-v4-flash-low",
        "DeepSeek V4 Flash (Low thinking)",
        "DeepSeek V4 Flash with low thinking effort.",
    ),
    ModelMetadata(
        "inception:mercury-2.5-low",
        "Mercury 2.5",
        "Mercury 2.5 with low thinking effort.",
    ),
)


class ToolsetConfig(Model):
    """Base configuration for one enabled toolset."""

    model_config = ConfigDict(extra="forbid")


class OccurrenceRetentionConfig(ToolsetConfig):
    """Active-context retention for repeated occurrences per exact subject."""

    keep_first: Annotated[
        int,
        Field(
            ge=0,
            le=20,
            title="Keep first",
            description="Number of earliest occurrences to keep active per exact subject.",
        ),
    ] = 1
    keep_rolling: Annotated[
        int,
        Field(
            ge=0,
            le=20,
            title="Keep rolling",
            description="Size of the newest-occurrence FIFO window per exact subject.",
        ),
    ] = 3


@dataclass(frozen=True)
class ToolsetMetadata:
    name: ToolsetName
    label: str
    description: str
    kind: ToolsetKind
    default_enabled: bool = False
    config_model: type[ToolsetConfig] = ToolsetConfig


@dataclass(frozen=True)
class ToolsetRequires:
    toolset: ToolsetName
    requirement: ToolsetName


@dataclass(frozen=True)
class ToolsetExcludes:
    toolset1: ToolsetName
    toolset2: ToolsetName


type ToolsetRestriction = ToolsetRequires | ToolsetExcludes

# this is user facing, write descriptions with that in mind.
# TODO: we may migrate descriptions to a json file, who knows.
TOOLSET_METADATA: tuple[ToolsetMetadata, ...] = (
    ToolsetMetadata(
        "continuity_summary",
        "Summaries",
        "Summarize recent chapters.",
        "memory",
    ),
    ToolsetMetadata(
        "glossary_terms",
        "Terms and names",
        "Keep track of recurring terms and names.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_definitions_read",
        "Definitions: read",
        "Allow reading term meanings.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_definitions_write",
        "Definitions: write",
        "Keep track of term meanings.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_relations_read",
        "Relationships: read",
        "Allow reading relationships between terms.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_relations_write",
        "Relationships: write",
        "Keep track of relationships between terms.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_aliases_write",
        "Aliases",
        "Keep track of aliases of terms.",
        "memory",
    ),
    ToolsetMetadata(
        "glossary_character_read",
        "Character state: read",
        "Allow reading character state (e.g. gender, appearance, abilities, disguises, impersonations, cultivation, etc.).",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_impersonation_write",
        "Impersonation",
        "Keep track of characters impersonating other characters (e.g. disguises, posing as someone else).",
        "memory",
    ),
    ToolsetMetadata(
        "glossary_character_write",
        "Character attributes",
        "Keep track of character attributes (e.g. age, species, abilities, limitations). This toolset does not keep track of gender.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_appearance_write",
        "Appearance",
        "Keep track of character appearances.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_cultivation_write",
        "Cultivation",
        "Keep track of cultivation levels.",
        "memory",
    ),
    ToolsetMetadata(
        "glossary_gender_advanced_facts_write",
        "Gender",
        "Keep track of character gender(s). Also handles gender bender and other ambiguous situations.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_gender_advanced_relations_write",
        "Gender perceptions",
        "Keep track of characters' perceptions of others' genders.",
        "memory",
    ),
    ToolsetMetadata(
        "glossary_events_read",
        "Events: read",
        "Allow reading recent events.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_events_write",
        "Events: write",
        "Keep track of recent events.",
        "memory",
        default_enabled=True,
    ),
    ToolsetMetadata(
        "glossary_gender_advanced_events_read",
        "Gender events: read",
        "Allow reading events related to gender changes (gender swap, gender bend, etc.).",
        "memory",
    ),
    ToolsetMetadata(
        "glossary_gender_advanced_events_write",
        "Gender events: write",
        "Keep track of gender-related events (gender bend, etc.).",
        "memory",
        config_model=OccurrenceRetentionConfig,
    ),
    ToolsetMetadata(
        "glossary_gender_transformation",
        "Gender transformations",
        "This toolset provides guidance for how to handle gender switches.",
        "guidance",
    ),
    ToolsetMetadata(
        "glossary_artifacts",
        "Items",
        "This toolset provides guidance for how to deal with fantastical items.",
        "guidance",
    ),
)

TOOLSET_RESTRICTIONS: tuple[ToolsetRestriction, ...] = (
    ToolsetRequires("glossary_definitions_write", "glossary_definitions_read"),
    ToolsetRequires("glossary_relations_write", "glossary_relations_read"),
    ToolsetRequires("glossary_aliases_write", "glossary_relations_read"),
    ToolsetRequires("glossary_impersonation_write", "glossary_character_read"),
    ToolsetRequires("glossary_character_write", "glossary_character_read"),
    ToolsetRequires("glossary_appearance_write", "glossary_character_read"),
    ToolsetRequires("glossary_cultivation_write", "glossary_character_read"),
    ToolsetRequires("glossary_gender_advanced_facts_write", "glossary_character_read"),
    ToolsetRequires("glossary_gender_advanced_relations_write", "glossary_character_read"),
    ToolsetRequires("glossary_events_write", "glossary_events_read"),
    ToolsetRequires("glossary_gender_advanced_events_write", "glossary_gender_advanced_events_read"),
    ToolsetRequires("glossary_gender_transformation", "glossary_character_read"),
    ToolsetRequires("glossary_gender_transformation", "glossary_gender_advanced_facts_write"),
    ToolsetRequires("glossary_gender_transformation", "glossary_gender_advanced_relations_write"),
    ToolsetRequires("glossary_artifacts", "glossary_definitions_read"),
    ToolsetRequires("glossary_artifacts", "glossary_definitions_write"),
)

TOOLSET_NAMES: tuple[ToolsetName, ...] = tuple(metadata.name for metadata in TOOLSET_METADATA)
TOOLSET_METADATA_BY_NAME: dict[str, ToolsetMetadata] = {metadata.name: metadata for metadata in TOOLSET_METADATA}

if tuple(metadata.name for metadata in MODEL_METADATA) != MODEL_NAMES:
    raise RuntimeError("Memory-agent model metadata does not match ModelName")


class ParsedToolsets(Model):
    """Selected memory-agent toolsets and their validated configurations."""

    model_config = ConfigDict(alias_generator=None, extra="forbid")

    continuity_summary: ToolsetConfig | None = None
    glossary_terms: ToolsetConfig | None = None
    glossary_definitions_read: ToolsetConfig | None = None
    glossary_definitions_write: ToolsetConfig | None = None
    glossary_relations_read: ToolsetConfig | None = None
    glossary_relations_write: ToolsetConfig | None = None
    glossary_aliases_write: ToolsetConfig | None = None
    glossary_impersonation_write: ToolsetConfig | None = None
    glossary_character_read: ToolsetConfig | None = None
    glossary_character_write: ToolsetConfig | None = None
    glossary_appearance_write: ToolsetConfig | None = None
    glossary_cultivation_write: ToolsetConfig | None = None
    glossary_gender_advanced_facts_write: ToolsetConfig | None = None
    glossary_gender_advanced_relations_write: ToolsetConfig | None = None
    glossary_events_read: ToolsetConfig | None = None
    glossary_events_write: ToolsetConfig | None = None
    glossary_gender_advanced_events_read: ToolsetConfig | None = None
    glossary_gender_advanced_events_write: OccurrenceRetentionConfig | None = None
    glossary_gender_transformation: ToolsetConfig | None = None
    glossary_artifacts: ToolsetConfig | None = None

    def selected_names(self) -> tuple[ToolsetName, ...]:
        """Return enabled toolsets in canonical registry order."""
        return tuple(name for name in TOOLSET_NAMES if getattr(self, name) is not None)

    @model_validator(mode="after")
    def validate_restrictions(self) -> ParsedToolsets:
        selected = set(self.selected_names())
        for restriction in TOOLSET_RESTRICTIONS:
            match restriction:
                case ToolsetRequires(toolset=name, requirement=requirement):
                    if name in selected and requirement not in selected:
                        raise ValueError(f"Toolset {name} requires: {requirement}")
                case ToolsetExcludes(toolset1=toolset1, toolset2=toolset2):
                    if toolset1 in selected and toolset2 in selected:
                        raise ValueError(f"Toolsets {toolset1} and {toolset2} cannot be selected together")
        return self


if set(ParsedToolsets.model_fields) != set(TOOLSET_NAMES):
    raise RuntimeError("ParsedToolsets fields do not match registered toolset names")

for metadata in TOOLSET_METADATA:
    field_annotation = ParsedToolsets.model_fields[metadata.name].annotation
    if metadata.config_model not in get_args(field_annotation):
        raise RuntimeError(f"Config model for {metadata.name} does not match ParsedToolsets")
