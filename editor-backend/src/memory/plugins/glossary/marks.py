from typing import Final, Literal, get_args

ALIAS_MARK: Final = "alias"
ALIAS_SPELLING_MARK: Final = "alias.spelling"
ALIAS_PERSONA_MARK: Final = "alias.persona"
ALIAS_TRANSFORMATION_MARK: Final = "alias.transformation"
ALIAS_MARKS: Final = (
    ALIAS_MARK,
    ALIAS_SPELLING_MARK,
    ALIAS_PERSONA_MARK,
    ALIAS_TRANSFORMATION_MARK,
)

IMPERSONATION_MARK: Final = "impersonation"

GENDER_MARK: Final = "gender"
GENDER_PERCEPTION_MARK: Final = "gender.perception"

type GenderFactAspect = Literal["body", "identity", "presentation", "change_rule"]
GENDER_FACT_ASPECTS: tuple[GenderFactAspect, ...] = get_args(GenderFactAspect.__value__)
GENDER_FACT_MARKS: dict[GenderFactAspect, str] = {
    "body": "gender.body",
    "identity": "gender.identity",
    "presentation": "gender.presentation",
    "change_rule": "gender.change_rule",
}

type GenderEventKind = Literal[
    "transformation",
    "body_swap",
    "possession",
    "reveal",
]
GENDER_EVENT_KINDS: tuple[GenderEventKind, ...] = get_args(GenderEventKind.__value__)
GENDER_EVENT_MARKS: dict[GenderEventKind, str] = {kind: f"gender.event.{kind}" for kind in GENDER_EVENT_KINDS}

CULTIVATION_MARK: Final = "cultivation_level"

APPEARANCE_MARK: Final = "appearance"
type AppearanceField = Literal["hair", "eyes", "markings", "stature_build", "anatomy", "apparent_age", "attire"]
APPEARANCE_MARKS: dict[AppearanceField, str] = {
    field: f"appearance.{field}" for field in get_args(AppearanceField.__value__)
}

type FactCategory = Literal[
    "age_stage",
    "species",
    "ability",
    "limitation",
]
FACT_CATEGORIES: tuple[FactCategory, ...] = get_args(FactCategory.__value__)

type RelationReadCategory = Literal[
    "alias",
    "kinship",
    "friendship",
    "romance",
    "mentorship",
    "rank",
    "membership",
    "service",
    "ownership",
    "alliance",
    "rivalry",
    "organizational_hierarchy",
    "commercial_partnership",
]
type RelationWriteCategory = Literal[
    "kinship",
    "friendship",
    "romance",
    "mentorship",
    "rank",
    "membership",
    "service",
    "ownership",
    "alliance",
    "rivalry",
    "organizational_hierarchy",
    "commercial_partnership",
]
RELATION_READ_CATEGORIES: tuple[RelationReadCategory, ...] = get_args(RelationReadCategory.__value__)
RELATION_WRITE_CATEGORIES: tuple[RelationWriteCategory, ...] = get_args(RelationWriteCategory.__value__)
