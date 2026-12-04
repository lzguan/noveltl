# Filters

**Last updated:** 2026-08-24

The filter subsystem builds typed, repeatable data-processing pipelines over
NovelTL data. Its first implemented pipeline starts with the current labels in
a label group, filters or transforms those labels, and groups the resulting
instances for later review.

The implementation is intentionally constrained: persisted descriptions select
from a closed set of typed function nodes and never contain arbitrary Python,
JavaScript, SQL, or other executable code.

## Current status

The backend currently implements:

- flat, tagged workflow schemas and instance values;
- immutable text-span and label references;
- a composable function abstract syntax tree (AST);
- structural type checking and external-resource dependency resolution;
- a Python compiler and execution context;
- label-source, annotation, map, filter, and group runners;
- persistence models for stages, instances, function definitions, groupings,
  and group assignments;
- bounded batch execution with job ownership and failure statuses.

The read and write APIs are exposed through FastAPI. Alembic migrations create
the filter persistence tables and workflow permission-scope associations.
Public operation services create new targets, atomically reserve complete job
member sets as pending, and enqueue the registered Celery runner tasks, which
the `filters-worker` process consumes. See
[workers and task queues](../project-structure.md#workers-and-task-queues) for
how that worker is configured, built, and started.

The frontend is implemented as a Filters tab in the novel editor's right-hand
panel. It currently provides:

- a workflow viewer with workflow search and selection, status display,
  grouping-value filters, multi-field sorting, pagination, and editable
  mutable instance fields;
- navigation from a text or label reference in a result back to its chapter
  and source range in the editor;
- a function library panel for validating serialized function definitions,
  inspecting their computed signatures, and uploading them;
- forms for configuring and enqueueing label-source, annotation, map, filter,
  and group operations.

The frontend uses the generated API client directly and manages each panel's
server and draft state with focused React hooks. It does not use the editor
controller's synchronization protocol; the editor integration supplies only
the active novel and reference-navigation callback.

The read API contract is documented in [endpoints.md](endpoints.md). The
mutation and runner API is specified in
[write-endpoints.md](write-endpoints.md).

## Pipeline model

In the current implementation, a `Workflow` is one materialized pipeline
stage—not the entire user-facing review process.

```mermaid
flowchart LR
    LG[Label group] -->|label source| WA[Workflow A<br/>label references]
    WA -->|filter| WB[Workflow B<br/>retained instances]
    WB -->|map| WC[Workflow C<br/>derived fields]
    WC -->|group| G[Grouping]
    G --> GA[Group assignments]
```

Source, map, and filter runners populate output workflow stages. The annotation
runner adds mutable fields with defaults to an existing workflow and all of its
instances. A group runner does not create another workflow; it attaches a
grouping definition and one derived key per instance to an existing stage.

The current code does not persist parent-stage relationships or a complete
pipeline definition. Callers create workflows, function definitions, and
groupings before invoking the appropriate runner.

## Main concepts

### Schemas and instances

Every workflow stores one flat record schema as JSON. Every `Instance` stores a
tagged record value intended to conform to that schema. Scalar values are
strictly typed, and references retain immutable source identities.

See [data-types.md](data-types.md).

### Function definitions

A function definition stores a composition of built-in AST nodes. Runners
validate the persisted composition before use, and each parsed node computes
its signature from its configuration. Composite nodes bind arguments,
construct or extend records, and combine elementary operations without
evaluating user-supplied source code.

See [functions.md](functions.md).

### Runners and persistence

Runners atomically claim all pending job members using a job ID, validate the
source and output schemas, process instances in bounded batches, and move the
whole job uniformly to complete or failed.
Their retry behavior differs by operation; grouping can resume from missing
assignments, while output-producing runners require an empty target stage.

See [runners.md](runners.md).

### Frontend

The editor mounts `FiltersPanel` beside the autolabel tooling. The panel has
three subpanels:

- **Viewer:** selects a materialized workflow, builds a query frame from
  grouping filters and sort keys, displays paginated instances, and persists
  edits to mutable fields.
- **Functions:** accepts a serialized function AST, asks the backend to
  validate and compute its signature, and can save the definition to the
  shared function library.
- **Runners:** gathers the resources and options required by one of the five
  runner types, creates any required target records, and dispatches the
  operation to the filters worker.

Switching novels resets workflow selection, grouping choices, frame drafts,
and instance results. Runner forms remain mounted while switching operation
tabs so partially entered values are preserved; only the active form loads
remote selector data.

## Implemented example

The integration tests exercise this sequence:

1. Materialize the latest labels from a label group.
2. Read each label's score and retain values below a threshold.
3. Read each retained label's word and extend the instance with it.
4. Rename the derived `word` field to `term`.
5. Group instances by `term`.

This covers the foundation of low-score label cleanup, but sampling, review,
and applying decisions back to NovelTL are future work.

## Code guide

- [`data_types.py`](../../editor-backend/src/filters/data_types.py): schema and value
  models
- [`functions.py`](../../editor-backend/src/filters/functions.py): function AST and
  signatures
- [`dependencies.py`](../../editor-backend/src/filters/dependencies.py): external
  resource dependency resolution
- [`compilers/python.py`](../../editor-backend/src/filters/compilers/python.py):
  Python compiler
- [`context/python.py`](../../editor-backend/src/filters/context/python.py): batched
  NovelTL resource loading
- [`models.py`](../../editor-backend/src/filters/models.py): persistence models
- [`runners/python/`](../../editor-backend/src/filters/runners/python/): current
  runners
- [`editor-backend/tests/filters/`](../../editor-backend/tests/filters/): unit and pipeline
  tests
- [`editor-frontend/src/edit/panels/filters/FiltersPanel.tsx`](../../editor-frontend/src/edit/panels/filters/FiltersPanel.tsx):
  editor integration and frontend subpanel navigation
- [`editor-frontend/src/filters/panels/`](../../editor-frontend/src/filters/panels/): workflow
  viewer, function library, and runner panels
- [`editor-frontend/src/filters/hooks/`](../../editor-frontend/src/filters/hooks/): frontend
  query, form, selection, and asynchronous state
- [`editor-frontend/src/filters/components/`](../../editor-frontend/src/filters/components/):
  filter-specific display and form components
- [API endpoint design](endpoints.md): draft public routes, pagination, and
  permission behavior

## Future design

The original design remains useful as product direction, but it describes
capabilities beyond the current code:

- [Future workflow product](design/workflows.md): sampling, review,
  annotation, staleness handling, application, and shared UI
- [Future type-system extensions](design/data-types.md): recursive records,
  versioned registries, semantic contexts, and editable key paths

Future-facing documents are requirements and design notes, not descriptions of
the current API.
