# Design

## Context

See `proposal.md` and the two capability deltas. The G4 profile's fifth utterance is recorded at `scripts/combat_latency_fixtures.py:381`: it uses a continuative movement cue and destination direction, but not one of the directional verbs currently recognized at `main.py:1741-1757`. Travel intent requires both a recognized directional verb and a destination at `main.py:1763-1815`. Assuming the fixture input reaches validation unchanged, this step is therefore classified as non-travel.

When `is_travel_intent` is false, `evaluate_travel_state_sync_decision` immediately returns valid with no inferred actions (`utils/travel_state_sync_guard.py:597-603`); the call and action injection are at `main.py:1938-1971`. If intent is true, that function still requires a uniquely named non-current destination and topology safety, and emits `transitionLocation` only when it detects arrival (`utils/travel_state_sync_guard.py:677-767`).

The separate narrated-arrival path always runs (`main.py:1973-1994`), but infers an `updatePartyTracker` location commit only when narration matches an arrival pattern, identifies exactly one non-current known location, and resolves its catalog entry (`utils/travel_state_sync_guard.py:937-1022`). The retained capture evidence exposes an empty action-name list for `main_dm` call index 16 and the final persisted location CA02; it does not expose the post-reconciliation action list or the exact narration predicates. Thus the missed travel-intent classification is code-grounded, while whether narrated-arrival reconciliation also declined or a later persistence step failed remains unproven.

The authored-exit guard is not a missing-transition guard: it returns valid when no blocked-route claim is present, and otherwise checks route context, authored adjacency, transition/action support, and blocker metadata (`utils/narrator_location_exclusivity_guard.py:611-655`; called at `main.py:2277-2291`). Validation handoff uses `travel_sync_decision`, not `narrated_arrival_sync` (`main.py:2394-2404`). If deterministic domains pass and the resulting response has no action names, `should_skip_llm_validation` returns `narration_only` (`utils/validation_routing.py:319-361`); `main.py:2442-2478` then returns before the LLM validator. This explains how a missing transition can escape validation routing; it does not establish the exact runtime skip reason without that response's routing telemetry.

## Goals / Non-Goals

**Goals:**

- Make the current G4 travel cue testable through production classification, reconciliation, authoritative handoff, and validation-routing decisions.
- Distinguish a transition-emission failure from a persistence failure by asserting both the post-reconciliation action names and canonical location after applying the resulting action.
- Keep ambiguous atmospheric narration non-committal; only clear committed movement is inferred or rejected.

**Non-Goals:**

- Fix the p1-05 explicit-bookkeeping-correction loop, the p4-04 authored-exit-grounding loop, or startup response-shape issues.
- Change narrator prompts, model selection, routing, or retry policy unless a provider-free diagnosis proves that no deterministic correction can satisfy the contract.
- Change party-size gates or add a separate party-size state path.

## Decisions

1. **Resolve movement before skip routing.** The travel decision must use the production intent cues and movement evidence; a uniquely resolved topology-safe arrival gets a canonical `transitionLocation`, while a clearly committed but unresolved/impossible move is rejected. The simple alternative, treating every turn with no recognized travel verb as narration-only, is rejected because the G4 step demonstrates that an unrecognized cue can still describe a committed move. Preserve the existing fail-open treatment of ambiguous prose.

2. **Keep canonical state application in Python.** The inferred transition must flow through the existing response/action path and the canonical transition handler (`core/ai/action_handler.py:2086-2241`); tests must not write party state ad hoc. A provider-free test will feed the observed action-name shape (`actions: []`) with test-authored synthetic narration, exercise the real travel/reconcile/handoff/routing functions, and verify either a matching transition is inferred and persisted or the response is rejected with no location change. Do not copy capture narration into tests or tracked artifacts.

3. **Prefer a narrow deterministic change over prompt/model edits.** The source-backed miss is in deterministic intent/reconciliation coverage, so first extend or factor the existing deterministic path. Any proposed prompt/model change requires provider-free evidence that the deterministic contract cannot be met without it and a separate approval; it is not part of the current implementation plan.

4. **Respect FR-11 source binding.** Prefer keeping the correction outside `main.py` if that preserves correct ownership and behavior. If `main.py` changes, its FR-11 call-site profile hashes are invalidated: remeasure and re-declare the affected profiles before treating a same-SHA provider-free preflight or live booking as valid. A profile mismatch blocks further capture.

5. **Keep guard-loop follow-ups independent.** The p1-05 bookkeeping correction and p4-04 authored-exit grounding failures remain separate diagnoses and rulings unless the provider-free test establishes the same root cause. Combining them now would broaden the reliability change without evidence.

## Risks / Trade-offs

- [Risk] A broadened deterministic movement cue could mistake non-committal prose for arrival. -> Require clear movement commitment, one known destination, and topology safety for inference; reject only clear committed movement that cannot be resolved, and preserve ambiguous prose behavior.
- [Risk] Synthetic narration cannot prove the exact wording in the retained capture. -> Keep the exact response action shape but author synthetic text; then require a primary-owned live rerun to verify the real provider-backed route.
- [Risk] Editing `main.py` can invalidate FR-11 profiles. -> Re-measure and re-declare affected profiles and obtain a clean exact-SHA FR-11 preflight before any fresh live booking.

## Migration Plan

No state migration is required. The change affects response reconciliation and action processing only; reverting the code restores the prior behavior without rewriting campaign files.

## Verification Commands

Provider-free reproduction and focused regressions:

```bash
PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_narrator_travel_transition_reliability
PYTHONPATH=. .venv/bin/python -m unittest -q scripts.test_narrator_travel_transition_reliability scripts.test_travel_state_sync_guard scripts.test_scene_location_sync scripts.test_validation_skip_routing scripts.test_narrator_location_exclusivity_guards
```

Change and repository checks:

```bash
OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate narrator-travel-transition-reliability --strict
python3 scripts/check_ascii_compliance.py --summary-only
git diff --check
```

## Live Verification Boundary

Only the primary orchestrator may run the live G4 rerun, after a fresh explicit Overseer booking and clean FR-11 provider-free preflight at the exact source SHA. Builders MUST NOT run captures. Preserve separate 1-PC and 4-PC evidence under `tmp/router-rollout/g4/`; the 4-PC run retains the Acheron/Merisiel switch. A successful driver exit alone is not a PASS.
