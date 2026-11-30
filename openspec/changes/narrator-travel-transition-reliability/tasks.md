# Tasks

## 1. Reconcile clearly committed same-module travel

- [ ] 1.1 Extend the deterministic travel-intent/reconciliation path for the G4 step's continuative movement and directional-destination cues, keeping inference limited to a uniquely resolved topology-safe destination and rejecting clear movement that cannot be safely resolved. Add `scripts/test_narrator_travel_transition_reliability.py` using the recorded empty action-name shape (`actions: []`) and test-authored synthetic narration; exercise the real travel reconciliation and canonical action application, asserting either a `transitionLocation` and persisted CA01 or rejection with CA02 unchanged. Do not use provider calls or copy capture narration. Verify with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_narrator_travel_transition_reliability`.

## 2. Prevent validation skip from accepting unresolved movement

- [ ] 2.1 Integrate the travel decision with validation handoff so clear committed movement cannot reach successful narration-only skip without a matching canonical transition. Add regression assertions for unresolved movement and for the recovered transition path. Verify with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_narrator_travel_transition_reliability scripts.test_validation_skip_routing`.

## 3. Verify compatibility and source binding

- [ ] 3.1 Run the focused travel, narrated-arrival, validation-routing, and authored-exit suites; confirm the change preserves both the 1-PC regression floor and multi-PC behavior and does not absorb the p1-05 or p4-04 guard-loop follow-ups. Verify with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_narrator_travel_transition_reliability scripts.test_travel_state_sync_guard scripts.test_scene_location_sync scripts.test_validation_skip_routing scripts.test_narrator_location_exclusivity_guards`.
- [ ] 3.2 If `main.py` is edited, remeasure and redeclare every affected FR-11 profile hash at the resulting source SHA before any same-SHA preflight or booking, and retain the characterization evidence with the implementation record. Verify the declarations with `PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_live_gate_preflight_profiles`. If `main.py` is not edited, verify that with `git diff --exit-code -- main.py`.
- [ ] 3.3 Run the strict change validation, repository ASCII scan, and whitespace check. Verify with `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate narrator-travel-transition-reliability --strict`, `python3 scripts/check_ascii_compliance.py --summary-only`, and `git diff --check`.

## Workflow follow-up

- The primary orchestrator owns the live G4 rerun. Builders MUST NOT run captures. Only after provider-free verification and a clean exact-SHA FR-11 preflight, obtain a fresh explicit Overseer booking, then rerun the required 1-PC and 4-PC cases and retain evidence under `tmp/router-rollout/g4/`. Preserve the 4-PC active-character switch; a successful driver exit alone is not a PASS.
