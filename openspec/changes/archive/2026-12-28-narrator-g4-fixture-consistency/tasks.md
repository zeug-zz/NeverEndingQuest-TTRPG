# Tasks

## 1. Provider-Free Fixture Reproduction

- [x] 1.1 Add a provider-free unit test that copies authored Capture_Arena BU inputs into an isolated `tmp/` fixture, materializes live variants, applies the G4 narrator transform, and asserts zero contradictory cues in the scoped area/plot/context fields, intact CA01-to-CA02-to-CA03 connectivity, Warden Mira presence, complete per-file SHA-256 output, and unchanged source bytes; update the transform to satisfy it. Verify: `.venv/bin/python -m unittest -q scripts.test_capture_drive.FixedGatePreparationTests.test_g4_narrator_fixture_copy_consistency`.
  Evidence: Targeted provider-free test passed; area/plot schema checks, route and Mira preservation, cue-free validator input, source immutability, hashes, and idempotence verified.
- [x] 1.2 Add a negative provider-free test for `combat-smoke` and a non-G4 Capture_Arena scenario, proving the G4 transform is not invoked and authored fixture cues and hashes remain unchanged. Verify: `.venv/bin/python -m unittest -q scripts.test_capture_drive.FixedGatePreparationTests.test_non_narrator_fixture_cues_unchanged`.
  Evidence: Targeted negative test passed for G4 `combat-smoke` and G9 `narrator-auto`; transform was not invoked and authored fixture bytes/cues remained unchanged.

## 2. Hash-Recorded Preparation Output

- [x] 2.1 Retain the transformed sandbox-relative path-to-SHA-256 map in the G4 seeder preparation output without adding a separate manifest or changing the scenario gate. Verify: `.venv/bin/python -m unittest -q scripts.test_capture_drive.FixedGatePreparationTests.test_g4_seed_records_fixture_hashes` and rerun tests 1.1-1.2.
  Evidence: Preparation test passed; all five transformed sandbox-relative paths were printed with SHA-256 values matching their fixture bytes.

## 3. Provider-Free Integration Verification

- [x] 3.1 Run the focused capture regression suite, strict change validation, ASCII check, and whitespace check; confirm all pass before requesting live booking. Verify: `.venv/bin/python -m unittest -q scripts.test_capture_drive`; `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate narrator-g4-fixture-consistency --strict`; `python3 scripts/check_ascii_compliance.py --summary-only`; `git diff --check`.
  Evidence: Capture suite (99), N3 route suite (3), test-runner suite (12), strict validation, py_compile, direct ASCII scan, and whitespace check passed.

## 4. Primary-Owned Live Re-Run

- [ ] 4.1 After focused verification and a clean provider-free preflight at the exact source SHA, the primary orchestrator MUST obtain a fresh explicit Overseer booking for the narrator G4 party rows and satisfy all current `.opencode/skills/neq-capture-arena/SKILL.md` preconditions. Builders MUST NOT run live captures. Verify: the booking, exact SHA, preflight result, and authorized rows are recorded before any sandbox preparation; otherwise leave this task blocked.
  Superseded by #200: the FR-12 rerun recorded explicit rulings and a clean exact-SHA preflight (47ff1af7); no new booking is inferred.
- [ ] 4.2 Under that fresh booking, the primary orchestrator reruns `narrator-dialogue-travel` for 1-PC using `.venv/bin/python scripts/seed_combat_capture.py --prepare --party 1 --scenario narrator-dialogue-travel` and `.venv/bin/python scripts/capture_drive.py --gate g4 --party 1 --scenario narrator-dialogue-travel --run-dir tmp/router-rollout/g4/<p1-run-id> --state-root tmp/combat_capture --server-log tmp/router-rollout/g4/server-<p1-run-id>.log --url http://localhost:8360`, following the runbook's owned-server start/stop steps. Verify: preserve the unique P1 bundle and review expected-versus-observed route, state, transcript, and fixture-hash evidence; driver exit alone is not a pass.
  Superseded by #200: P1 was rerun, one attempt completed with caveat; this is not a gate PASS.
- [ ] 4.3 Under the same still-valid booking, the primary orchestrator reruns `narrator-dialogue-travel` for 4-PC using `.venv/bin/python scripts/seed_combat_capture.py --prepare --party 4 --scenario narrator-dialogue-travel` and `.venv/bin/python scripts/capture_drive.py --gate g4 --party 4 --scenario narrator-dialogue-travel --run-dir tmp/router-rollout/g4/<p4-run-id> --state-root tmp/combat_capture --server-log tmp/router-rollout/g4/server-<p4-run-id>.log --url http://localhost:8360`, following the runbook's owned-server start/stop steps. Verify: preserve the unique P4 bundle and review expected-versus-observed route, state, transcript, and fixture-hash evidence; driver exit alone is not a pass.
  Superseded by #200: P4 was rerun with blocked-path evidence, not a complete passing P4 route.
- [ ] 4.4 The primary reviews both narrator bundles and records a defect-specific PASS, FAIL, or BLOCKED ruling, with missing evidence and any failed assertion named. Verify: CA02-to-CA03 travel no longer enters the contradictory-fixture validation loop in both party shapes, the subsequent scripted path and Mira response meet their checks, and the evidence is preserved under `tmp/router-rollout/g4/`; do not claim the full four-key G4 matrix PASS from these two narrator rows. Failures (a) and (c) remain separate follow-ups.
  Superseded by #200: the defect-specific disposition is recorded (fixture loop did not recur); not the full both-party route or a four-key matrix PASS.
