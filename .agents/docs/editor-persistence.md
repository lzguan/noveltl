# Editor persistence and request recovery

Code checked 2027-01-02. This note covers the persistence boundary; detailed
rendering and text-model documentation remains in the existing human docs.

## Entry points

| Responsibility | Source |
| --- | --- |
| User events and manager composition | [controller.ts](../../editor-frontend/src/edit/controller/controller.ts) |
| Optimistic chapter state and request construction | [chapterDataManager.ts](../../editor-frontend/src/edit/controller/chapterDataManager.ts) |
| Provisional/server IDs and reservations | [idRepository.ts](../../editor-frontend/src/edit/controller/idRepository.ts) |
| Sending, polling, retry scheduling | [requestmanager.ts](../../editor-frontend/src/edit/controller/requestmanager.ts) |
| Request contracts and recovery helpers | [requestTypes.ts](../../editor-frontend/src/edit/controller/types/requestTypes.ts) |
| Version creation and label porting | [novels/service.py](../../editor-backend/src/novels/service.py) |
| Bulk chapter upload & `.txt` splitting | [novels/imports.py](../../editor-backend/src/novels/imports.py), [chapterUploadFile.ts](../../editor-frontend/src/projects/components/chapterUploadFile.ts), [ChapterUploadFileField.tsx](../../editor-frontend/src/projects/components/ChapterUploadFileField.tsx) |
| Label operation streams | [labels/service.py](../../editor-backend/src/labels/service.py) |
| Request result caching | [decorators.py](../../editor-backend/src/requests/decorators.py), [cache.py](../../editor-backend/src/requests/cache.py) |

## Revision identity matters

Text edits call `modify_chapter_content` with both a chapter ID and the content
revision the client edited. The service requires that content ID to be current;
stale revisions (including concurrent `IntegrityError` / `UniqueViolation` on
`version + 1`) are rejected with `ChapterContentOutdatedException` (409) rather
than applied to whichever text is latest. Successful edits insert a new
`ChapterContent` revision, not an in-place update. On the frontend,
[useSaveStatus.ts](../../editor-frontend/src/edit/hooks/useSaveStatus.ts)
attaches a `window` `beforeunload` listener while any open chapter is in
`"saving"` or `"error"` state.

Text operations also transform labels. The service ports **all** label-data
groups on the old revision, including groups the caller cannot view and groups
with zero labels. Its response returns the new content ID/version and a map of
old to new label-data IDs. New label rows get new IDs. Treat this response as a
change of identities when updating client reservations and subsequent requests.
By contrast, bulk chapter upload (`POST /chapters/upload`, `upload_v1` with
`onConflict: "error" | "skip" | "replace"`) rejects intra-payload duplicate
`chapter_num`s, skips existing numbers in `"skip"` mode, and in `"replace"` mode
keeps `chapter_id` stable while appending a new `ChapterContent` revision
(`max_version + 1`) via binary `COPY` **without** porting character-offset
labels from the replaced revision. Raw `.txt` uploads (`UTF-8` / `UTF-16` BOM /
`GB18030` fallback) are split and previewed client-side before converting to V1
JSON upload payloads.

Label-only streams operate against a label-data ID's content revision. They
apply their operations in one transaction and roll back on failure. Keep range,
overlap, permission, and concurrent-update errors distinct from transport errors.
The SQL permission modifiers in [novels](../../editor-backend/src/novels/permissions.py)
and [labels](../../editor-backend/src/labels/permissions.py) are authoritative; hiding a
control in the UI does not implement access control. `editing/service.py` filters
its `LabelGroup` queries via `exists(...)` against `Chapter` so editing a chapter
only returns and auto-creates label data for groups belonging to that chapter's
`novel_id`.

## A timeout is an unknown result

Some editor mutations accept `requestKey` and use `ttl_cache`/`attl_cache`.
The decorator atomically reserves a pending cache entry with Redis `SET NX`,
then stores success or failure. Reusing a reserved key returns a cache-conflict
409; it does not automatically replay the cached response. With no key the
function runs without this cache. These are expiring request-result entries,
not durable job records or an exactly-once transaction system.

The request manager reserves provisional IDs before sending work and holds
those reservations during recovery. On a cached request timeout it polls
`GET /cached/{id}` with the same key before resending a mutation whose outcome
is unknown. A successful pending poll does not consume a retry. Missing cache
entries and cache conflicts regenerate keys for retries; connection errors
retain the current key. Uncached timeouts follow the resend path. Use the actual
`requeueRequest` implementation rather than inferring every transition from the
file's introductory comments.

Polling uses per-request scheduled delays, with a capped backoff. Requests and
queries have transport timeouts, and exhausted retries invoke failure handling
and release reservations. Changing timing must preserve dependency ordering and
the distinction between pending, cache conflict, and a failed mutation.

## Jumping to a text range

`chapterMgr.switchChapter(chapterId, { start, end, desiredCCId? })` opens a
chapter and highlights a range. The highlight applies only when the loaded
content's server ID equals `desiredCCId`; when `desiredCCId` is undefined
(`novelDataManager` `openChapter`), it applies to whatever version loads, so
offsets from an older version can highlight the wrong span. A mismatch raises
`chapterOpened` with `validCCId: false`, which nothing surfaces to the user yet.

Server-side callers should go through `gotoText` in `EditNovelPage`, shared by
Filters and term search, which maps `ccServId` to `desiredCCId`. Because
`desiredCCId` is optional, passing a misnamed field silently skips the version
check.

Proposed, not done (the user prefers not to change the controller for now):
make `desiredCCId` required whenever a highlight is passed, so a missing or
misnamed version fails the type check, and add a `chapterManager` test that a
mismatched version opens without a highlight. Every current position source
(filter results, term search, labels, memories) already carries a content
version. Cached chapter opens also require `isTextSynced()` before accepting a
server highlight, so an unchanged server ID cannot validate unsaved local text.

## Text position units

API and stored positions use Unicode code points; controller state, local events,
the text model, and CodeMirror use UTF-16 code units. Shared conversions live in
[textPositions.ts](../../editor-frontend/src/lib/textPositions.ts), with batched label
conversion in [edit/utils/textPositions.ts](../../editor-frontend/src/edit/utils/textPositions.ts).

- `chapterDataManager` converts eager/reloaded labels on entry. Text and label
  operations capture code-point positions when queued; local mutations/events
  stay UTF-16. Convert text operations before mutating the corresponding text,
  not when an asynchronous request eventually sends or retries.
- Post-save label reconciliation uses the text snapshot captured at flush time,
  and reload conversion uses the text captured at send time after stale-response
  checks. Do not use subsequently edited text to convert a saved batch's labels.
- Search preview slicing converts relative offsets using the preview itself.
  Navigation ranges remain code points through `gotoText`; `editorManager`
  converts them after the referenced chapter loads. Search range ends use the
  term's code-point length. Filter ranges share this navigation path.
- [useAutoLabelPreview.ts](../../editor-frontend/src/autolabels/preview/useAutoLabelPreview.ts)
  converts preview labels against the matching, synced chapter text supplied via
  [useOpenChapterContents.ts](../../editor-frontend/src/edit/hooks/useOpenChapterContents.ts)
  (see [Autolabels UI](autolabels-ui.md)). Raw autolabel results remain in API units.
- `isTextSynced()` compares local text with the last successfully saved snapshot
  and excludes queued/in-flight text work. Failed saves therefore cannot make
  server positions valid for divergent local text.

Existing incorrectly stored labels are not repaired by these conversions.

## Regression entry points

- [Unicode offset E2E cases](../../e2e/tests/editor-unicode-offsets.spec.ts)
  cover insertion persistence, deletion validation, server-label rendering,
  search-preview highlighting after supplementary Unicode characters, and
  rare-CJK navigation into cached and newly loaded chapters. The E2E seed
  reflects existing tables before dropping them so leftover tables from other
  checkouts do not block the reset.
- [Request manager](../../editor-frontend/src/edit/controller/requestmanager.test.ts) and [ID repository](../../editor-frontend/src/edit/controller/idRepository.test.ts).
- [Novel services](../../editor-backend/tests/novels/test_novels_service.py) and [permissions](../../editor-backend/tests/novels/test_novels_permissions.py).
- [Label streams](../../editor-backend/tests/labels/test_label_stream.py).
- [Cache contract](../../editor-backend/tests/requests/test_requests.py) and [real Redis](../../editor-backend/tests/requests/test_redis_cache_integration.py).
