## Why

PR #319 (`5d9e9dec`) removed the separate players-diary rewrite and model-written Story PDF. The `fix/tidy-pages` branch removed the remaining session diary writer and rebuild tools; the specs still require both retired pipelines.

## What Changes

- **BREAKING**: Retire the separate players-diary markdown and bookmark, the draft and confirmed session diary payloads, and their append, rebuild, and remediation workflows.
- Document the running journal as the shared source for the Diary tab and Story PDF. Keep the two Journal tabs, the download control, and the existing PDF renderer and cache. Reusing the shared journal reader is simpler than maintaining a second story or migrating old diary content.
- Record the surviving best-effort lifecycle sync into memory independently of diary generation.
- Scope is spec reconciliation only. Runtime, tests, stored campaign data, and capture tooling are outside this change.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `players-diary-runtime-artifact-and-rebuild`: Retire the separate markdown artifact and its repair tooling.
- `players-diary-append-generation`: Retire bookmarked model-generated appends.
- `journal-diary-dual-checkpoint`: Retire the Start, Save, and Exit diary checkpoints and their state split.
- `journal-diary-chaptered-confirmed-view`: Retire confirmed chapter rebuild, grouping, and row metadata.
- `journal-diary-chapter-summary-generation`: Retire generated chapter summaries, fallbacks, and source bounds.
- `journal-diary-source-hygiene`: Retire checkpoint source selection, sanitization, deduplication, and generation fallback.
- `journal-diary-immersive-recaps`: Retire checkpoint-specific metadata, recaps, and UI behavior.
- `journal-diary-story-foundation`: Retire the confirmed story seed and legacy remediation requirements.
- `journal-diary-tabbed-ui`: Retire the draft/confirmed split and keep the Story PDF action.
- `campaign-journal-story-pdf`: Replace confirmed-entry compilation with the shared journal view and align caching and failure handling.
- `campaign-storyteller-chronicle-generation`: Retire the model-written retelling and its story reconciliation rules.
- `memory-ingestion-idempotency`: Record the retained lifecycle triggers for history ingestion.

## Impact

Journal users still have Quests and Diary tabs and can download `Story_So_Far.pdf`. Consumers of the old diary payload or commands must use the journal-backed views; those views need no conversion of legacy diary data. Both 1-PC and multi-PC parties use the same paths. Reading the Diary and exporting the PDF do not depend on model availability or quota.

`scripts/capture_evidence.py` G10 still requires diary checkpoint evidence and a diary startup model receipt. No new run on this runtime can produce those artifacts. The tool is left unchanged; this change makes no G10 verdict.
