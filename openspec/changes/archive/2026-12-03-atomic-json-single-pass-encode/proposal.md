# Proposal

## Why

`AtomicFileWriter.write_json` streams large payloads through `json.dump`'s pure-Python encoder, which the approved FR-13 stress profile measured at 24.7 ms p50 for a 1.33 MB checkpoint; total checkpoint writeback measured 26.4 ms p50 against the ratified 15 ms p50 budget. The same kwargs passed to one-shot `json.dumps` plus the existing trailing newline produced byte-identical output and reduced measured writeback, so the persistence boundary can remove avoidable encoding overhead without changing its stored contract.

## What Changes

- MUST serialize the post-transform payload once with the merged JSON kwargs and append the existing newline, then write that text through the existing UTF-8 temporary-file, flush, fsync, and atomic-replace path.
- MUST preserve persisted bytes for identical data and kwargs, the `safe_write_json` signature, locking, backup, transformer, and post-replacement commit-callback behavior.
- MUST keep encoding failures on the existing `False` result path while leaving no temporary file and not touching the destination; serialize after transformation and before backup or temporary-file creation.
- MUST verify byte identity against a reference produced with `json.dump` for 1-PC character/party data, a 4-PC party fixture, and the 10,000-item stress checkpoint shape. Verify 1-PC and 4-PC persistence and party regressions, then record the post-implementation stress result under the frozen G1 method.
- SHOULD use the existing frozen G1 stress-profile harness in a quiet measurement window and record p50/p95 and the profile evidence path.

## Scope and Non-Goals

- In scope: the JSON encoding step inside `AtomicFileWriter.write_json` and focused regression/performance evidence for its existing persistence boundary.
- Out of scope: changing atomic replacement, fsync policy, backup/locking semantics, transformer or callback ordering, public APIs, party-state models, or unrelated serializers. No party-size gates are added or changed.

## Capabilities

### New Capabilities

- `atomic-json-file-persistence`: specifies byte-preserving, atomic JSON persistence behavior and encoding-failure outcomes for the shared file writer.

### Modified Capabilities

None.

## Impact

- Runtime implementation target: `utils/file_operations.py`, `AtomicFileWriter.write_json`; `safe_write_json` remains a caller with no signature change.
- Verification targets: a focused writer test, existing file-operation and party persistence/regression tests, and `scripts/firelight_g1_stress_profile.py` or an equivalent focused profiler.
- Compatibility: shared persistence remains compatible for 1-PC and multi-PC parties; the 1-PC regression floor and 4-PC primary fixture are both covered.
