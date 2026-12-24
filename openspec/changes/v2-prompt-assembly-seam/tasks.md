## 1. Goldens

- [x] 1.1 Before production edits, pin eight exact router-bound message lists on current main: ordinary, transient-correction retry, location transition, and normal `combat_main`, each for seeded 1-PC and four-PC parties. Reuse the fake-router/config stubs, immediate message capture and process tripwires from `scripts/test_narrator_p0_prompt_byte_identity.py`; exercise real history producers and combat projection with deterministic inputs and no provider calls. Verify all eight fixed goldens pass on the baseline in core tier and record the baseline SHA.

## 2. Extraction

- [ ] 2.1 Move the designated bodies into the single composer and repoint existing callers at their current assembly points. Wire debug-only named counts at the send boundaries. Verify the eight unchanged goldens, with metrics off and on, and assert exact UTF-8 counts, total reconciliation and fail-open behavior.

## 3. Verification

- [ ] 3.1 Run the focused golden and existing prompt/hygiene tests, the provider-free core tier, ASCII compliance and strict OpenSpec validation. Review the diff for duplicate moved code, unchanged prompt assets and policies, and combat edits confined to the router binding. Put exact commands, results and SHA in the PR description; no report files. Use at most two PRs.
