# Tasks

## 1. PR1 - Read-only exits and the narrator place packet

- [x] 1.1 Before changing the DM note, extend `scripts/test_prompt_assembly_goldens.py` and its existing fixture to capture and pass byte-for-byte goldens of today's live `main_game_loop` DM note for 1-PC and 4-PC. Verify the baseline exercises the actual note-building paths, not preassembled input supplied to the seam.
- [x] 1.2 Implement the one read-only exits query in `utils/location_path_finder.py` and expose it via `utils/authoritative_state_packet.py` for both consumers. Test same-area and cross-area exits, colliding bare IDs across modules, authored ways, and explicit unknown destinations. Test load/reload with legacy repair-triggering data and verify map/area and `_BU.json` bytes stay unchanged while topology still resolves.
- [x] 1.3 Wire both DM-note layouts and validator packet assembly to the shared facts, with host changes limited to call sites. Replace names-only adjacency with the current place, landmarks/doors, and known or unexplored exits. Review 1-PC and 4-PC DM-note diffs before updating goldens deliberately; rerun the existing prompt goldens and packet checks. Verify unrelated note content and narrator atlas filtering stay intact.
- [x] 1.4 Block ambiguous same-area and cross-area exits sharing a room ID, naming both choices. Verify the party does not move for either party size.
- [x] 1.5 Carry area-qualified room identity through travel, use linked rooms for area-ID requests, and derive note aliases from the resolver without scanning other modules. Verify authored and unique-ID routes for 1-PC and 4-PC parties.

## 2. PR2 - Check and trim existing validation

- [x] 2.1 Add the conservative place check inside the existing validation path. Verify clear authored landmark relocation and exit contradictions are flagged through existing correction handling; verify ambiguous colour and an unmapped place mentioned by a player or narrator pass the place check. Assert that narration creates no route and travel without a legal route cannot commit; exercise 1-PC and 4-PC and verify existing call and retry limits.
- [x] 2.2 Trim duplicate place facts from the existing validator context using the packet view. Compare before/after emitted validator blocks to verify overlapping facts appear once, distinct evidence and deterministic handoff remain available, and the provider call shape and outage behavior are preserved. Rerun focused validator and prompt golden checks.

- [x] 2.3 People check, same shape as the place rule: replace the invented-people rejections in both validator prompts and the DM-note NPC rules with invention-first wording, and let the Narrator welcome player-offered places and people. Keep Python party/NPC guards unchanged. Verify for 1-PC and 4-PC that the request carries the rule, a player-introduced person passes Python, and known-NPC contradictions stay named.

## Workflow follow-up

- For each PR changing `main.py`, after all functional changes and focused checks, run exactly one FR-11 profile re-measurement and use the measured declaration update as that PR's last commit. Verify with `scripts/test_live_gate_preflight_profiles.py`; never skip or hand-edit the test. This is a PR closeout requirement, not permission to commit during planning or apply.

## Status

Slice 3 complete: #274 (b1d89d02), then #279, #280 and #281 merged together through #281.
