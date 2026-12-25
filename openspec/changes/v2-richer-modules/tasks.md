Roles: one builder per numbered PR group; the orchestrator verifies and owns the gates. No live capture. No `main.py` edit.

## 1. PR1 - story beats reach the Narrator
- [ ] 1.1 Characterize current plot-block output at adventure start and with an active beat. Verify: tests pass on unchanged code.
- [ ] 1.2 Add failing tests for the next-beat and side-quest scenarios, including no later-beat description and unmet prerequisites. Verify: they fail for the stated reason.
- [ ] 1.3 Implement in `utils/plot_formatting.py` and `core/ai/prompt_assembly.py`; update only the goldens this changes. Verify: new tests, `scripts/test_prompt_assembly_goldens.py`, `scripts/test_narrator_prompt_validation_refactor.py`, `scripts/test_core_chat_request_contracts.py`.

## 2. PR2 - the room knows its area
- [ ] 2.1 Characterize the location message bytes for an area without the three fields. Verify: test passes on unchanged code.
- [ ] 2.2 Add failing tests for the area scenarios (1-PC and four-PC fixtures), then add the trailing `area` key in `core/ai/conversation_utils.py`. Verify: new tests, prompt goldens, conversation compressor tests.

## 3. PR3 - new modules with people worth meeting
- [ ] 3.1 Trace whether room rewrites keep extra person keys and whether any player-facing payload includes room person records; stop and report if a secret would reach players or be lost. Verify: file:line note in the PR.
- [ ] 3.2 Add failing tests for the generation scenarios with a stubbed model, then change the location prompt text and remove the two area templates. Verify: new tests, location/area generator tests, `core/validation/validate_module_files.py` on a disposable copy of one published module.

## 4. Closing checks (each PR)
- [ ] 4.1 ASCII compliance, `git diff --check`, core tier, `openspec validate v2-richer-modules --strict`. Verify: exact commands and results in the PR.
