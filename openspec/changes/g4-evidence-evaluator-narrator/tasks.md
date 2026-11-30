# Tasks

## 1. G4 Narrator Per-Run Evaluator

- [x] 1.1 In `scripts/capture_evidence.py`, validate the prompt inventory for every G3/G4 profile against the current `_prompt_identity()` relative-path key set, with valid SHA-256 values; keep missing, empty, incomplete, wrong-keyed, and malformed identities blocking. Limit the 300-second timeout and exact G4 matrix-key corrections to the exact G4 `narrator-dialogue-travel` profile. Extend provider-free tests in `scripts/test_capture_drive.py` for complete G3 P4 `combat-smoke-enemy-hit` and `combat-smoke` evidence, G4 `combat-smoke`, and G4 narrator P1/P4 shapes. Verify complete G3 P4 and G4 narrator P1 return `READY_FOR_PRIMARY_REVIEW` with `primary_verdict=PENDING`; a G4 narrator P4 shape with `g4_narrator_route_and_actor_observations=BLOCKED` remains `BLOCKED`; and missing/malformed required counts or bounds, wrong/absent narrator matrix keys, or missing/incomplete/wrong-keyed/malformed prompt identity remain blocked. Do not edit the manifest writer, shared timeout helper, G4 scripts/checks, or the five protected FR-11 files. Verify: `PYTHONPATH=/private/tmp/reval /Users/zeug/Projects/NeverEndingQuest/.venv/bin/python -m unittest -q scripts.test_capture_drive`.
  - Evidence: `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_capture_drive` (108 tests, OK); `py_compile`, direct ASCII check, `git diff --check`, and protected-file diff vs `origin/main` passed.

## 2. Gate Compatibility

- [x] 2.1 Add deterministic compatibility assertions in `scripts/test_capture_drive.py` using pre-change serialized baselines. Verify G3 and G4 outputs change only in prompt-identity validation when a complete current inventory is present or an invalid inventory is supplied (removing the false `prompt_identity_missing` for complete inventories; missing, incomplete, wrong-keyed, and malformed identities remain blocking); G4 narrator may also receive its timeout/key corrections. Verify all non-prompt G3/G4 behavior remains unchanged and G5/G7/G9/G10 serialized evaluator outputs remain byte-for-byte identical. Verify: `PYTHONPATH=/private/tmp/reval /Users/zeug/Projects/NeverEndingQuest/.venv/bin/python -m unittest -q scripts.test_capture_drive`.
  - Evidence: Canonical serialized-result SHA-256 baselines generated from `origin/main` (`fa793885`) and checked for G3/G4 compatibility plus G5/G7/G9/G10 output stability; `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_capture_drive` (112 tests, OK).

## 3. Retained-Bundle Replay and Final Validation

- [x] 3.1 Copy the two retained G3 P4 bundles and the retained G4 P1/P4 bundles read-only into this change's untracked `tmp/` scratch and replay them through the updated per-run evaluator, without changing originals or running a live capture. Verify G3 `hit-enemy-hit-p4-01` (`combat-smoke-enemy-hit`) and `hp-trace-combat-smoke-p4-02` (`combat-smoke`) each move from `BLOCKED` with only `prompt_identity_missing` to `READY_FOR_PRIMARY_REVIEW`, with `primary_verdict=PENDING`. Verify G4 `fr12-narr-p1-06` is `READY_FOR_PRIMARY_REVIEW`; G4 `fr12-narr-p4-05` remains `BLOCKED` because its required `g4_narrator_route_and_actor_observations` check is `BLOCKED`; both retain `primary_verdict=PENDING`. Use the repository venv with the target checkout on `PYTHONPATH`. Example preparation commands:

  ```sh
  mkdir -p openspec/changes/g4-evidence-evaluator-narrator/tmp/g3-replay
  mkdir -p openspec/changes/g4-evidence-evaluator-narrator/tmp/g4-replay
  cp -R /Users/zeug/Projects/NeverEndingQuest/tmp/router-rollout/g3/hit-enemy-hit-p4-01 openspec/changes/g4-evidence-evaluator-narrator/tmp/g3-replay/hit-enemy-hit-p4-01
  cp -R /Users/zeug/Projects/NeverEndingQuest/tmp/router-rollout/g3/hp-trace-combat-smoke-p4-02 openspec/changes/g4-evidence-evaluator-narrator/tmp/g3-replay/hp-trace-combat-smoke-p4-02
  cp -R /Users/zeug/Projects/NeverEndingQuest/tmp/router-rollout/g4/fr12-narr-p1-06 openspec/changes/g4-evidence-evaluator-narrator/tmp/g4-replay/fr12-narr-p1-06
  cp -R /Users/zeug/Projects/NeverEndingQuest/tmp/router-rollout/g4/fr12-narr-p4-05 openspec/changes/g4-evidence-evaluator-narrator/tmp/g4-replay/fr12-narr-p4-05
  ```

  Replay with:

  ```sh
  PYTHONPATH=/private/tmp/reval /Users/zeug/Projects/NeverEndingQuest/.venv/bin/python - <<'PY'
  import json
  from pathlib import Path
  from scripts import capture_evidence as ce, combat_latency_fixtures as cf

  root = Path("openspec/changes/g4-evidence-evaluator-narrator/tmp")
  runs = (
      ("g3", "hit-enemy-hit-p4-01", "combat-smoke-enemy-hit", 4, "READY_FOR_PRIMARY_REVIEW"),
      ("g3", "hp-trace-combat-smoke-p4-02", "combat-smoke", 4, "READY_FOR_PRIMARY_REVIEW"),
      ("g4", "fr12-narr-p1-06", "narrator-dialogue-travel", 1, "READY_FOR_PRIMARY_REVIEW"),
      ("g4", "fr12-narr-p4-05", "narrator-dialogue-travel", 4, "BLOCKED"),
  )
  for gate, name, scenario, party, expected in runs:
      run_dir = root / (gate + "-replay") / name
      manifest = json.loads((run_dir / "manifest.json").read_text())
      checks = json.loads((run_dir / "checks.json").read_text())["checks"]
      if gate == "g3":
          profile = cf.build_gate_profile("g3", scenario, party, "", "", "", "")
      else:
          profile = cf.build_gate_profile("g4", scenario, party)
      result = ce.evaluate_evidence(
          manifest, checks, manifest["artifacts"], run_dir=run_dir, profile=profile
      )
      assert result["automated_status"] == expected, result
      assert result["primary_verdict"] == "PENDING", result
      assert "prompt_identity_missing" not in result["problems"], result
      if gate == "g4" and party == 4:
          blocked = {
              row.get("id") for row in result["blocked_required_checks"]
              if row.get("status") == "BLOCKED"
          }
          assert "g4_narrator_route_and_actor_observations" in blocked, result
      print("%s/%s=%s primary_verdict=%s" % (
          gate, name, result["automated_status"], result["primary_verdict"]
      ))
  PY
  ```

  Do not modify source bundles; remove copied scratch after replay.
  - Evidence (all six bundle copies matched their sources before and after read-only replay; scratch removed):
    | Bundle | Pre-change evaluator | Updated replay | Notes |
    |---|---|---|---|
    | G3 `hit-enemy-hit-p4-01` | `BLOCKED` (`prompt_identity_missing` only) | `READY_FOR_PRIMARY_REVIEW`, `PENDING` | Expected |
    | G3 `hp-trace-combat-smoke-p4-02` | `BLOCKED` (`prompt_identity_missing` only) | `READY_FOR_PRIMARY_REVIEW`, `PENDING` | Expected |
    | G4 `fr12-narr-p1-06` | n/a | `READY_FOR_PRIMARY_REVIEW`, `PENDING` | Expected |
    | G4 `fr12-narr-p4-05` | n/a | `BLOCKED`, `PENDING` | `g4_narrator_route_and_actor_observations` remains BLOCKED |
    | G4 `fr12-narr-p1-05` | n/a | `BLOCKED`, `PENDING` | `blocked_or_unobserved_required_checks`, `required_timeout` |
    | G3 `fr16-combat-smoke-p4-01` | n/a | `FAIL`, `PENDING` | `failed_required_checks`, `blocked_or_unobserved_required_checks` |
- [x] 3.2 Run final provider-free and planning checks after tasks 1-3.1: `PYTHONPATH=/private/tmp/reval /Users/zeug/Projects/NeverEndingQuest/.venv/bin/python -m unittest -q scripts.test_capture_drive`; `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate g4-evidence-evaluator-narrator --strict`; `! rg -n '[^\x00-\x7F]' openspec/changes/g4-evidence-evaluator-narrator`; and `git diff --check`. No live capture, commit, or archive is part of this change.
  - Evidence: In `/private/tmp/revi`, `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_capture_drive` (112 tests), `... scripts.test_run_tests` (12 tests), and `... scripts.test_seed_n3_luna_route` (3 tests) all passed. Strict OpenSpec validation passed; direct ASCII scan and `git diff --check` passed; protected-file diff vs `origin/main` is empty.
