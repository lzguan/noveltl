import math
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, model_validator

from src.schemas import Model

type FormScalar = str | int | float | bool | None
type FormValue = FormScalar | list[str]


class FormModel(Model):
    model_config = ConfigDict(extra="forbid")


class FieldCondition(FormModel):
    field_id: str
    equals: FormScalar


class FormPreset(FormModel):
    id: str
    label: str
    description: str
    values: dict[str, FormValue] = Field(min_length=1)


class PresetsNode(FormModel):
    kind: Literal["presets"] = "presets"
    label: str = "Preset"
    presets: list[FormPreset] = Field(min_length=1)


class SectionNode(FormModel):
    kind: Literal["section"] = "section"
    title: str
    collapsible: bool = False
    default_open: bool = True
    children: list[FormNode] = Field(default_factory=list)


class ToggleNode(FormModel):
    kind: Literal["toggle"] = "toggle"
    id: str
    label: str
    description: str | None = None
    disabled_when: FieldCondition | None = None
    children: list[FormNode] = Field(default_factory=list)


class ChecklistOption(FormModel):
    value: str
    label: str
    description: str | None = None
    children: list[FormNode] = Field(default_factory=list)


class ChecklistNode(FormModel):
    kind: Literal["checklist"] = "checklist"
    id: str
    label: str | None = None
    options: list[ChecklistOption] = Field(min_length=1)


class SelectOption(FormModel):
    value: str
    label: str


class SelectNode(FormModel):
    kind: Literal["select"] = "select"
    id: str
    label: str
    options: list[SelectOption] = Field(min_length=1)


class NumberNode(FormModel):
    kind: Literal["number"] = "number"
    id: str
    label: str
    description: str | None = None
    placeholder: str | None = None
    integer: bool = False
    nullable: bool = False
    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def validate_bounds(self) -> Self:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"Number field {self.id!r} has min ({self.min}) > max ({self.max})")
        return self


class TextNode(FormModel):
    kind: Literal["text"] = "text"
    id: str
    label: str
    multiline: bool = False


type InputNode = ToggleNode | ChecklistNode | SelectNode | NumberNode | TextNode
type FormNode = Annotated[
    PresetsNode | SectionNode | ToggleNode | ChecklistNode | SelectNode | NumberNode | TextNode,
    Field(discriminator="kind"),
]


def _validate_value_for_node(node: InputNode, value: FormValue, context: str) -> None:
    match node:
        case ToggleNode():
            if not isinstance(value, bool):
                raise ValueError(f"{context} for toggle {node.id!r} must be a boolean")
        case TextNode():
            if not isinstance(value, str):
                raise ValueError(f"{context} for text field {node.id!r} must be a string")
        case SelectNode():
            allowed = {opt.value for opt in node.options}
            if not isinstance(value, str) or value not in allowed:
                raise ValueError(f"{context} for select {node.id!r} must be one of {sorted(allowed)}")
        case ChecklistNode():
            allowed = {opt.value for opt in node.options}
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError(f"{context} for checklist {node.id!r} must be a list of strings")
            unknown = [item for item in value if item not in allowed]
            if unknown:
                raise ValueError(f"{context} for checklist {node.id!r} has unknown options {unknown!r}")
            if len(set(value)) != len(value):
                raise ValueError(f"{context} for checklist {node.id!r} contains duplicate options")
        case NumberNode():
            if value is None:
                if not node.nullable:
                    raise ValueError(f"{context} for non-nullable number {node.id!r} cannot be None")
                return
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError(f"{context} for number {node.id!r} must be numeric")
            if not math.isfinite(value):
                raise ValueError(f"{context} for number {node.id!r} must be finite")
            if node.integer and not isinstance(value, int):
                raise ValueError(f"{context} for integer field {node.id!r} must be an integer")
            if node.min is not None and value < node.min:
                raise ValueError(f"{context} for number {node.id!r} ({value}) is below min ({node.min})")
            if node.max is not None and value > node.max:
                raise ValueError(f"{context} for number {node.id!r} ({value}) is above max ({node.max})")


def _collect_nodes(
    nodes: list[FormNode],
    fields: dict[str, InputNode],
    preset_nodes: list[PresetsNode],
    conditions: list[tuple[str, FieldCondition]],
) -> None:
    for node in nodes:
        match node:
            case PresetsNode():
                seen_presets: set[str] = set()
                for preset in node.presets:
                    if preset.id in seen_presets:
                        raise ValueError(f"Duplicate preset id {preset.id!r}")
                    seen_presets.add(preset.id)
                preset_nodes.append(node)
            case SectionNode():
                _collect_nodes(node.children, fields, preset_nodes, conditions)
            case ToggleNode():
                if node.id in fields:
                    raise ValueError(f"Duplicate field id {node.id!r}")
                fields[node.id] = node
                if node.disabled_when is not None:
                    conditions.append((node.id, node.disabled_when))
                _collect_nodes(node.children, fields, preset_nodes, conditions)
            case ChecklistNode():
                if node.id in fields:
                    raise ValueError(f"Duplicate field id {node.id!r}")
                seen_opts: set[str] = set()
                for option in node.options:
                    if option.value in seen_opts:
                        raise ValueError(f"Duplicate option {option.value!r} in checklist {node.id!r}")
                    seen_opts.add(option.value)
                    _collect_nodes(option.children, fields, preset_nodes, conditions)
                fields[node.id] = node
            case SelectNode():
                if node.id in fields:
                    raise ValueError(f"Duplicate field id {node.id!r}")
                seen_opts = set()
                for option in node.options:
                    if option.value in seen_opts:
                        raise ValueError(f"Duplicate option {option.value!r} in select {node.id!r}")
                    seen_opts.add(option.value)
                fields[node.id] = node
            case NumberNode() | TextNode():
                if node.id in fields:
                    raise ValueError(f"Duplicate field id {node.id!r}")
                fields[node.id] = node


class FormSpec(FormModel):
    defaults: dict[str, FormValue]
    nodes: list[FormNode]

    @model_validator(mode="after")
    def validate_integrity(self) -> Self:
        fields: dict[str, InputNode] = {}
        preset_nodes: list[PresetsNode] = []
        conditions: list[tuple[str, FieldCondition]] = []
        _collect_nodes(self.nodes, fields, preset_nodes, conditions)

        missing_defaults = set(fields) - set(self.defaults)
        if missing_defaults:
            raise ValueError(f"Missing defaults for fields: {sorted(missing_defaults)}")
        unknown_defaults = set(self.defaults) - set(fields)
        if unknown_defaults:
            raise ValueError(f"Defaults reference unknown fields: {sorted(unknown_defaults)}")
        for field_id, value in self.defaults.items():
            _validate_value_for_node(fields[field_id], value, "Default value")

        for preset_node in preset_nodes:
            for preset in preset_node.presets:
                for field_id, value in preset.values.items():
                    if field_id not in fields:
                        raise ValueError(f"Preset {preset.id!r} references unknown field {field_id!r}")
                    _validate_value_for_node(fields[field_id], value, f"Preset {preset.id!r}")

        for owner_id, condition in conditions:
            if condition.field_id == owner_id:
                raise ValueError(f"Field {owner_id!r} cannot reference itself in disabled_when")
            target = fields.get(condition.field_id)
            if target is None:
                raise ValueError(f"Field {owner_id!r} disabled_when references unknown field {condition.field_id!r}")
            if isinstance(target, ChecklistNode):
                raise ValueError(
                    f"Field {owner_id!r} disabled_when cannot compare checklist {condition.field_id!r} to a scalar"
                )
            _validate_value_for_node(target, condition.equals, f"Field {owner_id!r} disabled_when")

        return self
