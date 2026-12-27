"""Action metadata and advisory type checks for the translation pipeline builder."""

from collections.abc import Callable

from src.config_forms.spec import FormSpec
from src.translations.actions.configs import (
    FilterMemoriesConfig,
    LoadInputsConfig,
    PruneMemoriesConfig,
    TranslateConfig,
)
from src.translations.pipeline_schemas import (
    TranslationActionCheck,
    TranslationInputPort,
    TranslationLaneEnd,
    TranslationOutputPort,
    TranslationPipelineCheck,
    TranslationStageCheck,
)
from src.translations.schemas import (
    MAX_STAGES,
    TranslationActionMetadata,
    TranslationActionsRead,
    TranslationJobDraft,
)
from src.translations.types import trace_pipeline, trace_stage
from src.translations.ui_config import (
    build_filter_memories_form_spec,
    build_prune_memories_form_spec,
    build_translate_form_spec,
)

_ACTIONS: dict[
    str,
    tuple[
        str,
        type[FilterMemoriesConfig] | type[PruneMemoriesConfig] | type[TranslateConfig],
        Callable[[], FormSpec],
    ],
] = {
    "translate": ("Translate", TranslateConfig, build_translate_form_spec),
    "filter_memories": ("Filter memories", FilterMemoriesConfig, build_filter_memories_form_spec),
    "prune_memories": ("Prune memories", PruneMemoriesConfig, build_prune_memories_form_spec),
}


def read_action_metadata() -> TranslationActionsRead:
    return TranslationActionsRead(
        actions=[
            TranslationActionMetadata(
                name=name,
                label=label,
                form_spec=build_spec(),
            )
            for name, (label, _, build_spec) in _ACTIONS.items()
        ]
    )


def check_pipeline(draft: TranslationJobDraft) -> TranslationPipelineCheck:
    # An action fits if some configuration of it type-checks; each config class's SIGNATURE is its
    # least demanding one. The loader is stage 0, and an action this module does not know has no signature.
    actions = ["load_inputs", *(stage.action for stage in draft.stages)]
    signatures = [LoadInputsConfig(inputs=draft.inputs).signature()]
    signatures += [_ACTIONS[action][1].SIGNATURE if action in _ACTIONS else None for action in actions[1:]]
    stages = trace_pipeline(signatures)
    producers = stages[-1].producers
    full = f"a job can have at most {MAX_STAGES} stages" if len(draft.stages) >= MAX_STAGES else None
    return TranslationPipelineCheck(
        stages=[
            TranslationStageCheck(
                action=action,
                inputs=[TranslationInputPort.model_validate(port, from_attributes=True) for port in stage.inputs],
                outputs=[
                    TranslationOutputPort(stream=stream, type=stream_type)
                    for stream, stream_type in stage.outputs.items()
                ],
                warning=stage.warning,
            )
            for action, stage in zip(actions, stages, strict=True)
        ],
        ends=[
            TranslationLaneEnd(stream=stream, type=stream_type, source=source)
            for stream, (source, stream_type) in producers.items()
        ],
        addable=[
            TranslationActionCheck(
                action=action, warning=full or trace_stage(producers, config.SIGNATURE, len(stages)).warning
            )
            for action, (_, config, _) in _ACTIONS.items()
        ],
    )
