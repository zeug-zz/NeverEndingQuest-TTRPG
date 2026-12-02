# Tasks

## 1. Single-Pass Writer Implementation

- [x] 1.1 Update `AtomicFileWriter.write_json` to serialize the post-transform payload exactly once with the merged JSON options and trailing newline before backup creation or temp-file opening; retain lock, backup, transformer, flush, fsync, atomic replace, callback order, and the unchanged `safe_write_json` signature. Add the required `# TABLETOP MODE:` marker. Verify with `PYTHONPATH=. .venv/bin/python -m py_compile utils/file_operations.py` and `git diff --check -- utils/file_operations.py`.
  - Evidence: `PYTHONPATH=. .venv/bin/python -m py_compile utils/file_operations.py scripts/test_atomic_json_single_pass_encode.py` and `git diff --check -- utils/file_operations.py` passed.

## 2. Byte-Identity and Failure Tests

- [x] 2.1 Add `scripts/test_atomic_json_single_pass_encode.py` covering a 1-PC character/party fixture, a 4-PC party fixture, and the 10,000-item stress checkpoint shape. For each shape, compare the persisted bytes and SHA-256 with a reference produced by `json.dump` using the same effective options and trailing newline. Add a non-serializable payload case asserting `False`, unchanged existing destination bytes, no `<filepath>.tmp`, and no commit callback. Verify with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_atomic_json_single_pass_encode`.
  - Evidence: `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_atomic_json_single_pass_encode` passed all 5 tests (including six fixture/options byte-and-hash comparisons).

## 3. 1-PC and 4-PC Persistence Regression

- [x] 3.1 Run the existing file-operation, party-merge, active-PC, and player-runtime persistence/party suites. Their 1-PC and 4-PC fixtures MUST continue to pass with the single-pass writer. Verify with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_file_operations_path_safety scripts.test_windows_safe_file_operations scripts.test_update_party_tracker_merge scripts.test_player_active_pc_revision scripts.test_player_runtime_integration` and record the exact test count/result in the implementation handoff.
  - Evidence: The required 5-module command passed all 74 tests with no failures or skips.

## 4. Frozen G1 Stress Measurement

- [x] 4.1 In a quiet measurement window, verify the frozen corpus and checksum-verified local engine, then run the G1 stress profile for its frozen 200 measured samples, 20 warm-ups, and nearest-rank p50/p95. Use the actual `AtomicFileWriter.write_json` result, not the profiler's bypass-write variant; if the existing profiler no longer reports the changed writer accurately, use an equivalent focused profiler over the same stress checkpoint and real writer. Compare against the unchanged 15/40 ms p50/p95 writeback budget; do not relax it. With `G1_RUN_DIR` and `G1_ENGINE` set to the verified project-relative inputs, verify using `PYTHONPATH=. .venv/bin/python scripts/firelight_g1_stress_profile.py --run-dir "$G1_RUN_DIR" --engine "$G1_ENGINE" --out-dir tmp/firelight-g1-offline-spike/atomic-json-single-pass-encode-profile` (or record the equivalent focused command and its 200/20 nearest-rank method).
  - Evidence: `PYTHONPATH=. .venv/bin/python tmp/wb_measure_driver.py` measured the verified corpus copy through the real writer; report `tmp/wb-measure-report.json` records 200/20 nearest-rank measurements and stress writeback 7.808/16.603 ms, within 15/40 ms.

## 5. Measurement Evidence Documentation

- [x] 5.1 Fill the pending FR-13 section in `design.md` with the measured checkpoint size/hash, byte-identity result, verified corpus/method and engine identities, host/platform, quiet-window interval, actual writer p50/p95, budget comparison, command, and project-relative report path. Preserve the ruling-provided baseline separately from the post-implementation result. Verify the values against the produced `profile-report.json` or equivalent evidence artifact and run `git diff --check -- openspec/changes/atomic-json-single-pass-encode/design.md`.
  - Evidence: FR-13 baseline remains unchanged and separate; post-implementation figures and method are documented from `tmp/wb-measure-report.json`, with byte-identity confirmed by the focused tests.

## 6. Final Integration Verification

- [x] 6.1 Run `python3 scripts/check_ascii_compliance.py --summary-only`, `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate atomic-json-single-pass-encode --strict`, and `git diff --check`. Record exact outputs; do not commit or archive the change.
  - Evidence: ASCII checker reported `scanned_files=0 files_with_violations=0 violations=0 fixed_files=0 fixed_chars=0`; direct byte scan passed for all changed files. Strict validation reported `Change 'atomic-json-single-pass-encode' is valid`; core dry-run selected the new test (`selected=399 not_selected=89 not_run=0`) with no unclassified candidates; `git diff --check` passed.
