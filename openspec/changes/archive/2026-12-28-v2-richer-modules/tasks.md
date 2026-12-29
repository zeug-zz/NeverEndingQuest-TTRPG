Roles: one builder per numbered task group; the orchestrator verifies and owns the gates. No live capture. No `main.py` edit. See [V2 narrative overview, slice 9](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24).

## 3. First PR - new modules with people worth meeting
- [x] 3.1 Preserve omitted person fields across room rewrites without undoing explicit changes or re-adding removed people. Audit socket and REST payloads, player projection, Diary, Story so far, player quest files and exports. Strip the fields at an existing filter if that is sufficient; stop if a broader change is needed. Verify: provider-free 1-PC and four-PC rewrite regressions and file:line audit notes in the PR.
- [x] 3.2 After 3.1 clears, add failing tests for the generation scenarios with a stubbed model, then change the location prompt text and remove the two area templates. Verify: new tests, location/area generator tests, `core/validation/validate_module_files.py` on a disposable copy of one published module.

## 2. Later PR, after #292 - the room knows its area
- [x] 2.1 Characterize the location message bytes for an area without the three fields. Verify: test passes on unchanged code.
- [x] 2.2 Add failing tests for the area scenarios (1-PC and four-PC fixtures), including exclusion of known template and random filler from `areaFeatures` and `notes`, then add the trailing `area` key in `core/ai/conversation_utils.py`. Verify: new tests, prompt goldens, conversation compressor tests.

## 4. Closing checks (each PR)
- [ ] 4.1 ASCII compliance, `git diff --check`, `openspec validate v2-richer-modules --strict`, and core tier in CI only. Verify: exact local commands and results in the PR, with the CI result recorded separately.
  Not run: local command outcomes and the separate core CI record are not established; #293 and #294 landed the implementations, and the merge alone is not proof.
