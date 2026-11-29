import json
from pathlib import Path
from typing import Any

import yaml

from ner.main import app
from ner.schemas import NerBatchItemInput, NerItemResult


def _inject_ndjson_schemas(openapi_schema: dict[str, Any]) -> None:
    schemas = openapi_schema.setdefault("components", {}).setdefault("schemas", {})
    for model_cls in (NerBatchItemInput, NerItemResult):
        raw = model_cls.model_json_schema(by_alias=True, ref_template="#/components/schemas/{model}")
        defs = raw.pop("$defs", {})
        for def_name, def_schema in defs.items():
            schemas.setdefault(def_name, def_schema)
        schemas[model_cls.__name__] = raw

    batches_post = openapi_schema.get("paths", {}).get("/batches", {}).get("post")
    if isinstance(batches_post, dict):
        batches_post["requestBody"] = {
            "required": True,
            "content": {
                "application/x-ndjson": {
                    "schema": {"$ref": "#/components/schemas/NerBatchItemInput"},
                }
            },
        }

    results_get = openapi_schema.get("paths", {}).get("/batches/{batchId}/results", {}).get("get")
    if isinstance(results_get, dict):
        results_get.setdefault("responses", {})["200"] = {
            "description": "NDJSON stream of terminal item results ordered by seq.",
            "content": {
                "application/x-ndjson": {
                    "schema": {"$ref": "#/components/schemas/NerItemResult"},
                }
            },
        }


def main() -> None:
    openapi_schema = app.openapi()
    _inject_ndjson_schemas(openapi_schema)
    root = Path(__file__).parent.parent

    with (root / "openapi.json").open("w", encoding="utf-8") as f:
        json.dump(openapi_schema, f, indent=2)
        f.write("\n")

    with (root / "openapi.yaml").open("w", encoding="utf-8") as f:
        yaml.safe_dump(openapi_schema, f, sort_keys=False)

    print("OpenAPI JSON and YAML schemas generated successfully.")


if __name__ == "__main__":
    main()
