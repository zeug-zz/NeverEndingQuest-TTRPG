# Design

## Context

See `proposal.md` for motivation and `specs/atomic-json-file-persistence/spec.md` for the behavior contract. `AtomicFileWriter.write_json` acquires the optional lock, applies the optional transformer while locked, creates a requested backup, merges JSON defaults (`indent=2`, `ensure_ascii=False`) with caller options, writes UTF-8 text to `<filepath>.tmp`, appends a newline, flushes, attempts `fsync`, and atomically replaces the destination. The optional commit callback runs after replacement and before lock release. `safe_write_json` supplies the canonical party-tracker transformer and callback without changing the convenience-writer API.

## Goals / Non-Goals

**Goals:**

- Encode the transformed payload once while the existing lock is held.
- Preserve successful output bytes, backup and atomic-write sequencing after encoding, and post-replacement callback semantics.
- Fail before destination backup or temporary-file creation when JSON encoding fails.
- Verify byte identity for the 1-PC, 4-PC, and stress checkpoint shapes, then measure the actual writer under the frozen G1 method.

**Non-Goals:**

- Change the public `safe_write_json` signature, JSON defaults, canonical party-state rules, or any persisted schema.
- Change lock acquisition, backup policy, flush/fsync behavior, replacement retries, transformer behavior, or callback order.
- Add party-size gates or change the 1-PC/multi-PC shared state model.

## Decisions

1. **Serialize the transformed payload before filesystem mutation.** Keep path validation and lock acquisition as-is, apply `data_transformer` under the lock, build the same effective `dump_kwargs`, and compute `json.dumps(data, **dump_kwargs) + "\n"` once before backup creation and temporary-file opening. This uses the transformed value and ensures an encoding exception reaches the existing failure handler before backup, temp-file, or destination writes. The existing `finally` still releases an acquired lock. Add the required `# TABLETOP MODE:` marker beside the host serialization edit.
   - **Alternative considered:** Continue streaming with `json.dump`; it preserves output but retains the measured Python `iterencode` cost and misses the ratified writeback p50 budget.
   - **Alternative considered:** Serialize after opening the temp file or creating a backup; rejected because an encoding failure would cause avoidable filesystem mutation and could require destination restoration.

2. **Keep the successful write path after serialization unchanged.** After a text has been produced, preserve backup creation, directory handling, opening `<filepath>.tmp` in UTF-8 text mode, writing the complete text, flush, best-effort `fsync`, close, `_atomic_replace`, and callback invocation after replacement. Keep the existing lock scope and all `safe_write_json` arguments/signature unchanged. This retains atomic publication while moving only encoding ahead of file creation.
   - **Alternative considered:** Replace the writer with direct byte writes or alter the convenience API; not needed to obtain the measured encoder benefit and would broaden the change.

3. **Compare persisted bytes with an independent streaming reference.** The focused test SHALL create UTF-8 reference bytes using `json.dump` with the same effective options plus a trailing newline, then compare SHA-256 and bytes with the writer output for a 1-PC character/party fixture, a 4-PC party fixture, and the 10,000-item stress checkpoint shape. The failure case SHALL seed an existing destination, attempt to write a non-serializable value, and assert `False`, unchanged destination bytes, no `<filepath>.tmp`, and no commit callback. Use project-relative test scratch under `tmp/`.

4. **Measure under the frozen G1 method, without changing the budget.** Run the verified stress corpus and local verified engine in a quiet measurement window. The measurement method is 200 measured samples after 20 warm-ups with nearest-rank p50/p95. Use `scripts/firelight_g1_stress_profile.py` if it measures the changed `AtomicFileWriter.write_json` path; otherwise use an equivalent focused profiler over that real writer and the same 10,000-item checkpoint. Record the actual command, corpus and engine identities, platform, checkpoint byte count and hash, p50/p95, quiet-window note, budget comparison, and project-relative report path. Do not relax the existing 15/40 ms p50/p95 writeback budget.

## Risks / Trade-offs

- [Trade-off] One-shot serialization materializes the complete JSON text in memory instead of streaming encoder chunks. The authorized stress profile covers a roughly 1.33 MB checkpoint; record the actual checkpoint size and hash with the measurement so the measured footprint is explicit.
- [Risk] A test that compares only parsed JSON could miss whitespace, escaping, key-order, or newline drift. -> Compare exact UTF-8 bytes and SHA-256 against the `json.dump` reference for all three required shapes.

## Migration Plan

No data migration or caller migration is needed. Successful persisted bytes remain identical. If focused compatibility or performance verification fails, revert the serialization edit and retain the existing atomic writer behavior; do not change budgets or state formats to accommodate a miss.

## FR-13 Stress Measurement Evidence

The following figures are the FR-13 ruling-provided profile evidence, not a measurement performed in this planning worktree: for a 1.33 MB checkpoint, `json.dump` serialization measured 24.7 ms p50 and checkpoint writeback measured 26.4 ms p50 against the ratified 15 ms p50 budget. The byte-identical one-shot `json.dumps` candidate measured 7.47 ms p50 and 9.41 ms p95 with the same flush, fsync, and atomic replacement.

**Post-implementation frozen G1 measurement:**

- Frozen method: 200 measured samples after 20 warm-ups, nearest-rank p50/p95; method SHA-256 `59effbdf347e17ab...`.
- Quiet window: 2026-12-02T11:15:59Z to 2026-12-02T11:16:18Z (2026-12-03 00:15:58-00:16:18 NZDT). Load average started at 2.08/1.77/2.02 and ended at 2.09/1.80/2.02; 1-minute peak was 2.29. The quiet-window rule (1-minute < 3, 5-minute < 5 sustained for 10 minutes) passed across 11 consecutive samples.
- Host/platform: darwin/arm64, Python 3.13.18. Verified corpus copy/run ID: `g1-corpus-01`. Engine: `firelight-apply-darwin-arm64`, darwin/arm64, SHA-256 `4525fa99e9eab247...`.
- Stress checkpoint: 1,330,835 response-payload bytes; no checkpoint hash is claimed. The new tests prove byte identity by SHA-256 equality against the `json.dump` reference for the 1-PC, 4-PC, and 10,000-item shapes.
- Actual `AtomicFileWriter.write_json` `writeback_document` p50/p95: party-1 0.845/1.204 ms, party-4 0.899/1.120 ms, stress-10000 7.808/16.603 ms. Stress writeback is WITHIN_BUDGET against 15/40 ms. Stress total is 64.242/78.322 ms, within 100/250 ms. Stress `process_call` remains 53.891/62.261 ms against 50/150 ms; this unchanged engine-side floor remains a G1 miss under the FR-13 ruling. All stages for party-1 and party-4 are within budget.
- Measurement command: `PYTHONPATH=. .venv/bin/python tmp/wb_measure_driver.py`; this frozen-method run uses the verified corpus copy and the existing `_measure_verified_corpus` harness path, whose `_write_json` invokes the actual `AtomicFileWriter.write_json`. The profiler's sub-stage reconciliation assumes `json.dump` internals and is not valid for the new writer, so the official measurement code path was used.
- Equivalent evidence report: `tmp/wb-measure-report.json` (local, gitignored).
