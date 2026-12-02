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

**Post-implementation frozen G1 measurement - pending Task 4; no result claimed yet:**

- Frozen method: 200 measured samples, 20 warm-ups, nearest-rank p50/p95.
- Quiet measurement window, UTC interval, and host/platform: PENDING.
- Verified corpus/run ID, frozen-method hash, and engine identity/hash: PENDING.
- Stress checkpoint UTF-8 byte count and SHA-256; reference byte-identity result: PENDING.
- Actual `AtomicFileWriter.write_json` writeback p50/p95 and comparison to 15/40 ms budget: PENDING.
- Command and project-relative `profile-report.json` or equivalent evidence path: PENDING.
