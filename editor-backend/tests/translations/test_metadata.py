from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.auth.dependencies import get_current_user
from src.auth.models import User
from src.config_forms.spec import FormSpec
from src.translations.router import router
from src.translations.schemas import (
    DEFAULT_MEMORY_FILTER_CATEGORIES,
    FilterMemoriesConfig,
    FilterMemoriesStageCreate,
    PruneMemoriesConfig,
    TranslateConfig,
    TranslateStageCreate,
    TranslationJobCreate,
)


def test_action_metadata_supports_pipeline_builder() -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: User()
    with TestClient(app) as client:
        response = client.get("/translation-jobs/actions")
    assert response.status_code == 200
    actions = {action["name"]: action for action in response.json()["actions"]}
    configs = {
        "translate": TranslateConfig,
        "filter_memories": FilterMemoriesConfig,
        "prune_memories": PruneMemoriesConfig,
    }
    assert actions.keys() == configs.keys()
    for name, config_cls in configs.items():
        action = actions[name]
        assert action.keys() == {"name", "label", "formSpec"}
        assert action["label"]
        spec = FormSpec.model_validate(action["formSpec"])
        # Defaults from every action's FormSpec must validate cleanly against its runtime config.
        config_cls.model_validate(spec.defaults)
        assert not {"memoryGroupId", "pluginNames", "memoryTypes", "excludeCurrentChapter"} & spec.defaults.keys()

    filter_spec = actions["filter_memories"]["formSpec"]
    filter_defaults = filter_spec["defaults"]
    assert filter_defaults["maxSummaries"] == 1
    assert filter_defaults["categories"] == [category.value for category in DEFAULT_MEMORY_FILTER_CATEGORIES]
    assert filter_defaults["onlyMentionedTerms"] is True
    assert filter_defaults["expandAliases"] is True
    assert filter_defaults["requireAllRelationTerms"] is True
    assert filter_defaults["reviewStatuses"] == ["pending", "approved"]
    assert filter_defaults["eventLookbackChapters"] == 3
    presets = filter_spec["nodes"][0]["presets"]
    assert [preset["id"] for preset in presets] == ["balanced", "lean", "full"]
    customize = filter_spec["nodes"][1]
    assert customize["title"] == "Customize"
    assert customize["collapsible"] is True
    assert customize["defaultOpen"] is False
    for preset in presets:
        FilterMemoriesConfig.model_validate({**filter_defaults, **preset["values"]})

    default_filter_request = TranslationJobCreate.model_validate(
        {
            "novelId": str(uuid4()),
            "config": {"batchSize": 100},
            "inputs": {"memories": {"type": "memories", "memoryGroupId": str(uuid4())}},
            "stages": [{"action": "filter_memories", "config": filter_defaults}],
        }
    )
    assert isinstance(default_filter_request.stages[0], FilterMemoriesStageCreate)
    assert default_filter_request.stages[0].config.max_summaries == 1
    assert default_filter_request.stages[0].config.categories == list(DEFAULT_MEMORY_FILTER_CATEGORIES)
    assert default_filter_request.stages[0].config.event_lookback_chapters == 3

    translate_spec = actions["translate"]["formSpec"]
    assert translate_spec["defaults"]["model"] == "qwen-flash"
    assert translate_spec["defaults"]["targetLanguage"] == "English"
    assert translate_spec["defaults"]["presencePenalty"] is None
    model_settings = translate_spec["nodes"][3]["children"]
    assert model_settings[1]["placeholder"] == "Auto (scaled to chapter)"
    assert model_settings[2]["id"] == "presencePenalty"
    assert model_settings[2]["placeholder"] == "Auto"
    model_node = translate_spec["nodes"][0]
    for option in model_node["options"]:
        request = TranslationJobCreate.model_validate(
            {
                "novelId": str(uuid4()),
                "config": {"batchSize": 100},
                "stages": [{"action": "translate", "config": {**translate_spec["defaults"], "model": option["value"]}}],
            }
        )
        assert isinstance(request.stages[0], TranslateStageCreate)
        assert request.stages[0].config.target_language == "English"


def test_action_metadata_requires_authentication() -> None:
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        assert client.get("/translation-jobs/actions").status_code == 401
