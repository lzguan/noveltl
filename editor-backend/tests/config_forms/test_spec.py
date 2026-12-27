import pytest
from pydantic import ValidationError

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


def _sample_spec() -> FormSpec:
    return FormSpec(
        defaults={
            "maxSummaries": 1,
            "onlyMentioned": True,
            "expandAliases": True,
            "categories": ["gender", "relations"],
            "requireAllRelationTerms": True,
            "model": "qwen-flash",
            "instructions": "",
        },
        nodes=[
            PresetsNode(
                presets=[
                    FormPreset(
                        id="balanced",
                        label="Balanced",
                        description="Default balanced settings.",
                        values={
                            "maxSummaries": 1,
                            "onlyMentioned": True,
                            "categories": ["gender", "relations"],
                        },
                    ),
                    FormPreset(
                        id="unlimited",
                        label="Unlimited",
                        description="No summary cap.",
                        values={"maxSummaries": None},
                    ),
                ]
            ),
            SectionNode(
                title="Continuity",
                children=[
                    NumberNode(
                        id="maxSummaries",
                        label="Max summaries",
                        integer=True,
                        nullable=True,
                        min=0,
                        placeholder="No limit",
                    )
                ],
            ),
            SectionNode(
                title="Glossary",
                collapsible=True,
                default_open=False,
                children=[
                    ToggleNode(
                        id="onlyMentioned",
                        label="Only mentioned",
                        children=[ToggleNode(id="expandAliases", label="Include aliased terms")],
                    ),
                    ChecklistNode(
                        id="categories",
                        label="Categories",
                        options=[
                            ChecklistOption(value="gender", label="Gender"),
                            ChecklistOption(
                                value="relations",
                                label="Relations",
                                children=[
                                    ToggleNode(
                                        id="requireAllRelationTerms",
                                        label="Only when all involved terms appear",
                                        disabled_when=FieldCondition(field_id="onlyMentioned", equals=False),
                                    )
                                ],
                            ),
                        ],
                    ),
                ],
            ),
            SelectNode(
                id="model",
                label="Model",
                options=[SelectOption(value="qwen-flash", label="Qwen Flash")],
            ),
            TextNode(id="instructions", label="Instructions", multiline=True),
        ],
    )


def test_valid_form_spec_serializes_to_camel_case_and_generates_json_schema() -> None:
    spec = _sample_spec()
    dumped = spec.model_dump(mode="json", by_alias=True)
    assert dumped["defaults"]["maxSummaries"] == 1
    glossary_section = dumped["nodes"][2]
    assert glossary_section["defaultOpen"] is False
    relation_toggle = glossary_section["children"][1]["options"][1]["children"][0]
    assert relation_toggle["disabledWhen"] == {"fieldId": "onlyMentioned", "equals": False}
    assert FormSpec.model_validate(dumped) == spec

    schema = FormSpec.model_json_schema(by_alias=True)
    assert schema["type"] == "object"
    assert "FormNode" in schema["$defs"] or "ToggleNode" in schema["$defs"]


def test_rejects_duplicate_field_ids_across_nested_children() -> None:
    with pytest.raises(ValidationError, match="Duplicate field id 'dup'"):
        FormSpec(
            defaults={"dup": True},
            nodes=[
                ToggleNode(
                    id="dup",
                    label="Outer",
                    children=[ToggleNode(id="dup", label="Inner")],
                )
            ],
        )


def test_rejects_missing_or_unknown_defaults() -> None:
    with pytest.raises(ValidationError, match="Missing defaults"):
        FormSpec(
            defaults={},
            nodes=[ToggleNode(id="flag", label="Flag")],
        )

    with pytest.raises(ValidationError, match="unknown fields"):
        FormSpec(
            defaults={"flag": True, "ghost": False},
            nodes=[ToggleNode(id="flag", label="Flag")],
        )


@pytest.mark.parametrize(
    ("node", "bad_default", "match"),
    [
        (ToggleNode(id="x", label="X"), "yes", "boolean"),
        (NumberNode(id="x", label="X", integer=True), True, "numeric"),
        (NumberNode(id="x", label="X", integer=True), 1.5, "integer"),
        (NumberNode(id="x", label="X", nullable=False), None, "cannot be None"),
        (NumberNode(id="x", label="X", min=0, max=10), 11, "above max"),
        (NumberNode(id="x", label="X", min=0, max=10), -1, "below min"),
        (SelectNode(id="x", label="X", options=[SelectOption(value="a", label="A")]), "b", "must be one of"),
        (ChecklistNode(id="x", label="X", options=[ChecklistOption(value="a", label="A")]), ["b"], "unknown options"),
        (
            ChecklistNode(id="x", label="X", options=[ChecklistOption(value="a", label="A")]),
            ["a", "a"],
            "duplicate options",
        ),
        (TextNode(id="x", label="X"), 123, "string"),
    ],
)
def test_rejects_mismatched_default_types_and_constraints(node, bad_default, match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        FormSpec(defaults={"x": bad_default}, nodes=[node])


def test_rejects_invalid_preset_references_and_values() -> None:
    with pytest.raises(ValidationError, match="unknown field 'missing'"):
        FormSpec(
            defaults={"flag": True},
            nodes=[
                PresetsNode(
                    presets=[
                        FormPreset(id="p", label="P", description="Desc", values={"missing": True}),
                    ]
                ),
                ToggleNode(id="flag", label="Flag"),
            ],
        )

    with pytest.raises(ValidationError, match="must be a boolean"):
        FormSpec(
            defaults={"flag": True},
            nodes=[
                PresetsNode(
                    presets=[
                        FormPreset(id="p", label="P", description="Desc", values={"flag": 1}),
                    ]
                ),
                ToggleNode(id="flag", label="Flag"),
            ],
        )


def test_rejects_broken_or_self_referencing_disabled_when() -> None:
    with pytest.raises(ValidationError, match="cannot reference itself"):
        FormSpec(
            defaults={"a": True},
            nodes=[
                ToggleNode(
                    id="a",
                    label="A",
                    disabled_when=FieldCondition(field_id="a", equals=False),
                )
            ],
        )

    with pytest.raises(ValidationError, match="unknown field 'missing'"):
        FormSpec(
            defaults={"a": True},
            nodes=[
                ToggleNode(
                    id="a",
                    label="A",
                    disabled_when=FieldCondition(field_id="missing", equals=False),
                )
            ],
        )

    with pytest.raises(ValidationError, match="must be a boolean"):
        FormSpec(
            defaults={"a": True, "b": True},
            nodes=[
                ToggleNode(id="a", label="A"),
                ToggleNode(
                    id="b",
                    label="B",
                    disabled_when=FieldCondition(field_id="a", equals="nope"),
                ),
            ],
        )


def test_rejects_inverted_number_bounds() -> None:
    with pytest.raises(ValidationError, match="min .* > max"):
        NumberNode(id="x", label="X", min=10, max=5)
