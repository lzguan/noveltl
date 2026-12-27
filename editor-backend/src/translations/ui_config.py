from functools import cache
from typing import get_args

from src.config_forms.spec import (
    ChecklistNode,
    ChecklistOption,
    FieldCondition,
    FormPreset,
    FormSpec,
    NumberNode,
    PresetsNode,
    SectionNode,
    SelectNode,
    SelectOption,
    TextNode,
    ToggleNode,
)
from src.memory.types import ReviewStatus
from src.translations.actions.configs import (
    DEFAULT_MEMORY_FILTER_CATEGORIES,
    FilterMemoriesConfig,
    MemoryFilterCategory,
    PruneMemoriesConfig,
    TranslateConfig,
)
from src.translations.types import ModelName

TRANSLATION_MODEL_NAMES: tuple[ModelName, ...] = get_args(ModelName.__value__)

_ALL_FILTER_CATEGORIES: list[str] = [category.value for category in MemoryFilterCategory]
_DEFAULT_FILTER_CATEGORIES: list[str] = [category.value for category in DEFAULT_MEMORY_FILTER_CATEGORIES]
_DEFAULT_REVIEW_STATUSES: list[str] = [ReviewStatus.PENDING.value, ReviewStatus.APPROVED.value]


def _model_options() -> list[SelectOption]:
    return [SelectOption(value=name, label=name) for name in TRANSLATION_MODEL_NAMES]


@cache
def build_translate_form_spec() -> FormSpec:
    defaults = TranslateConfig().model_dump(mode="json", by_alias=True)
    return FormSpec(
        defaults=defaults,
        nodes=[
            SelectNode(id="model", label="Model", options=_model_options()),
            TextNode(id="targetLanguage", label="Target language"),
            TextNode(id="instructions", label="Instructions", multiline=True),
            SectionNode(
                title="Model settings",
                collapsible=True,
                default_open=False,
                children=[
                    NumberNode(
                        id="temperature",
                        label="Temperature",
                        description="Leave blank to use the provider default.",
                        placeholder="Provider default",
                        nullable=True,
                        min=0,
                    ),
                    NumberNode(
                        id="maxOutputTokens",
                        label="Max output tokens",
                        description="Leave blank to scale automatically to source chapter length.",
                        placeholder="Auto (scaled to chapter)",
                        integer=True,
                        nullable=True,
                        min=1,
                    ),
                    NumberNode(
                        id="presencePenalty",
                        label="Presence penalty",
                        description="Penalize repeated tokens (-2.0 to 2.0). Leave blank for automatic defaults.",
                        placeholder="Auto",
                        nullable=True,
                        min=-2.0,
                        max=2.0,
                    ),
                ],
            ),
        ],
    )


@cache
def build_prune_memories_form_spec() -> FormSpec:
    defaults = PruneMemoriesConfig().model_dump(mode="json", by_alias=True)
    return FormSpec(
        defaults=defaults,
        nodes=[
            SelectNode(id="model", label="Model", options=_model_options()),
            TextNode(id="instructions", label="Instructions", multiline=True),
            SectionNode(
                title="Model settings",
                collapsible=True,
                default_open=False,
                children=[
                    NumberNode(
                        id="temperature",
                        label="Temperature",
                        description="Leave blank to use the provider default.",
                        placeholder="Provider default",
                        nullable=True,
                        min=0,
                    ),
                    NumberNode(
                        id="maxOutputTokens",
                        label="Max output tokens",
                        description="Leave blank to use the provider default.",
                        placeholder="Provider default",
                        integer=True,
                        nullable=True,
                        min=1,
                    ),
                ],
            ),
        ],
    )


@cache
def build_filter_memories_form_spec() -> FormSpec:
    defaults = FilterMemoriesConfig().model_dump(mode="json", by_alias=True)
    if defaults["categories"] is None:
        defaults["categories"] = list(_ALL_FILTER_CATEGORIES)
    if defaults["reviewStatuses"] is None:
        defaults["reviewStatuses"] = list(_DEFAULT_REVIEW_STATUSES)

    return FormSpec(
        defaults=defaults,
        nodes=[
            PresetsNode(
                presets=[
                    FormPreset(
                        id="balanced",
                        label="Balanced",
                        description=(
                            "1 summary, 3 chapters of events, core categories for mentioned terms, "
                            "and relations only when all terms appear."
                        ),
                        values={
                            "maxSummaries": 1,
                            "eventLookbackChapters": 3,
                            "onlyMentionedTerms": True,
                            "expandAliases": True,
                            "requireAllRelationTerms": True,
                            "categories": list(_DEFAULT_FILTER_CATEGORIES),
                            "reviewStatuses": list(_DEFAULT_REVIEW_STATUSES),
                        },
                    ),
                    FormPreset(
                        id="lean",
                        label="Lean",
                        description=(
                            "1 summary, 1 chapter of events, and only gender, aliases, "
                            "and relations between mentioned terms."
                        ),
                        values={
                            "maxSummaries": 1,
                            "eventLookbackChapters": 1,
                            "onlyMentionedTerms": True,
                            "expandAliases": True,
                            "requireAllRelationTerms": True,
                            "categories": [
                                MemoryFilterCategory.GENDER.value,
                                MemoryFilterCategory.ALIASES.value,
                                MemoryFilterCategory.RELATIONS.value,
                            ],
                            "reviewStatuses": list(_DEFAULT_REVIEW_STATUSES),
                        },
                    ),
                    FormPreset(
                        id="full",
                        label="Full",
                        description=(
                            "3 summaries, 5 chapters of events, all categories, and all relations for mentioned terms."
                        ),
                        values={
                            "maxSummaries": 3,
                            "eventLookbackChapters": 5,
                            "onlyMentionedTerms": True,
                            "expandAliases": True,
                            "requireAllRelationTerms": False,
                            "categories": list(_ALL_FILTER_CATEGORIES),
                            "reviewStatuses": list(_DEFAULT_REVIEW_STATUSES),
                        },
                    ),
                ]
            ),
            SectionNode(
                title="Customize",
                collapsible=True,
                default_open=False,
                children=[
                    SectionNode(
                        title="Continuity",
                        children=[
                            NumberNode(
                                id="maxSummaries",
                                label="Max summaries",
                                description="Keep latest N chapter summaries (0 = off, blank = all).",
                                placeholder="No limit",
                                integer=True,
                                nullable=True,
                                min=0,
                            ),
                            NumberNode(
                                id="eventLookbackChapters",
                                label="Event lookback chapters",
                                description="Include story events from the last N chapters (blank = all).",
                                placeholder="No limit",
                                integer=True,
                                nullable=True,
                                min=1,
                            ),
                        ],
                    ),
                    SectionNode(
                        title="Glossary",
                        children=[
                            ToggleNode(
                                id="onlyMentionedTerms",
                                label="Only include glossary terms mentioned in the chapter",
                                children=[
                                    ToggleNode(
                                        id="expandAliases",
                                        label="Include aliased terms",
                                        description=(
                                            "If a nickname or alias appears in the chapter, also include "
                                            "memories for its main term."
                                        ),
                                    )
                                ],
                            ),
                            ChecklistNode(
                                id="categories",
                                label="Categories",
                                options=[
                                    ChecklistOption(
                                        value=MemoryFilterCategory.GENDER.value,
                                        label="Gender",
                                        description="Pronouns, gender facts, and presentation.",
                                    ),
                                    ChecklistOption(
                                        value=MemoryFilterCategory.ALIASES.value,
                                        label="Aliases & impersonation",
                                        description="Alternate names, titles, and disguises.",
                                    ),
                                    ChecklistOption(
                                        value=MemoryFilterCategory.RELATIONS.value,
                                        label="Relations",
                                        description="Kinship, mentorship, rivalry, and faction ties.",
                                        children=[
                                            ToggleNode(
                                                id="requireAllRelationTerms",
                                                label="Only when all involved terms appear",
                                                description=(
                                                    "Skip a relation unless every character or term in it "
                                                    "appears in the chapter."
                                                ),
                                                disabled_when=FieldCondition(
                                                    field_id="onlyMentionedTerms",
                                                    equals=False,
                                                ),
                                            )
                                        ],
                                    ),
                                    ChecklistOption(
                                        value=MemoryFilterCategory.CULTIVATION.value,
                                        label="Cultivation",
                                        description="Power realms and ranks.",
                                    ),
                                    ChecklistOption(
                                        value=MemoryFilterCategory.UNMARKED.value,
                                        label="Unmarked",
                                        description="General notes without a specific category.",
                                    ),
                                    ChecklistOption(
                                        value=MemoryFilterCategory.DEFINITIONS.value,
                                        label="Definitions",
                                        description="Descriptions and explanations of terms.",
                                    ),
                                    ChecklistOption(
                                        value=MemoryFilterCategory.APPEARANCE.value,
                                        label="Appearance",
                                        description="Hair, eyes, attire, and physical build.",
                                    ),
                                    ChecklistOption(
                                        value=MemoryFilterCategory.CHARACTER_FACTS.value,
                                        label="Character facts",
                                        description="Age, species, abilities, and limitations.",
                                    ),
                                ],
                            ),
                        ],
                    ),
                    SectionNode(
                        title="Review status",
                        children=[
                            ChecklistNode(
                                id="reviewStatuses",
                                options=[
                                    ChecklistOption(value=ReviewStatus.PENDING.value, label="Pending"),
                                    ChecklistOption(value=ReviewStatus.APPROVED.value, label="Approved"),
                                    ChecklistOption(value=ReviewStatus.REJECTED.value, label="Rejected"),
                                ],
                            )
                        ],
                    ),
                ],
            ),
        ],
    )
