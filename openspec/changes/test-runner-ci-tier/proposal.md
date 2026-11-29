# Proposal

## Why

FR-10 calls for a reproducible, provider-free test baseline and a small CI core tier so test failures surface before live work, without requiring quarantined suites to be fixed or changing the test framework. The review also found per-process isolation necessary for tripwire-armed suites and requires a clean-checkout check so local-only data cannot make CI appear green.

## What Changes

- Inventory every repository test file in the candidate Git tree at the recorded base SHA, including test style, tripwire-helper use, provider/network/browser markers, and whether its import chain needs `config.py`.
- Record a baseline at `ce6fdccde2b5df38cfef94a85e4a1c4d04518189` for both the populated checkout and a clean checkout. Keep provider keys absent and preserve per-file process isolation.
- Add `scripts/test_manifest.json` with exactly one tier per test file: `core`, `slow`, `manual`, or `quarantine`. Quarantine entries identify failures at the recorded baseline or deterministic failures in the intended CI context, and require a reason, observation SHA, and owner. An unclassified file fails the runner.
- Add `scripts/run_tests.py` and `scripts/test_run_tests.py`. The runner supports `--tier`, `--jobs`, `--timeout`, and `--report`; launches each file in its own process with argument-list subprocess calls; writes ASCII `[PASS]`/`[FAIL]` output and a report under `tmp/test-runs/<run-id>/`.
- Add `.github/workflows/python-tests.yml` for pull requests and pushes to `main`. Create the CI workspace `.venv`, install Python dependencies from `requirements-lock.txt`, run the core tier with provider keys absent, copy `config_template.py` to `config.py` only inside that workspace if imports require it, and upload the report. The check is advisory initially, not a branch-protection requirement.
- Coordinate the frontend CI job with worktree N; use the existing `web/frontend/package.json` scripts (`npm ci`, typecheck, and Vitest run) without changing frontend source.
- Add the runner command to the existing `AGENTS.md` command block with a minimal edit. After ten consecutive green runs on `main`, ask the owner to decide whether to make the check required; do not change branch protection automatically.

**Stop points:** Pause for owner review before adding any package or GitHub Action beyond `actions/checkout`, `actions/setup-python`, `actions/setup-node`, and `actions/upload-artifact`; pause if any test can pass only when supplied a secret. Every workflow action must be pinned to a full commit SHA, with action provenance recorded in the PR.

**Non-goals:** Fixing quarantined tests, moving test files, adopting pytest, changing frontend source, adopting the pre-existing untracked `scripts/test_overseer_watcher.py`, exposing provider credentials, or changing live-gate/capture rules. CI test results are not live-gate evidence; the existing live-gate rule is unaffected.

## Repository Facts at Planning Base

- The current branch is `chore/fr10-test-runner-ci` at `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`, matching `origin/main`. `git ls-files 'scripts/test_*.py' 'scripts/**/test_*.py' | sort -u | wc -l` returns 476 tracked test files, matching the review-time estimate. The filesystem count is 477 because it also sees the pre-existing untracked `scripts/test_overseer_watcher.py`; leave that user work untouched and outside the candidate-tree baseline/manifest.
- FR-10 specifies the per-module unittest invocation and baseline report fields (`plans/v2-fable-review.md:241-263`); the process-isolation limitation is also documented in `plans/v2-narrative-overview.md:807-810`.
- The tripwire helpers are `scripts/core_chat_test_safety.py:5-9` and `scripts/combat_tactical_test_support.py:6-30`.
- CI workflow examples are `.github/workflows/ascii-compliance.yml:13-23` and `.github/workflows/security-audit.yml:103-118`; the latter records full-SHA pins and their action versions/provenance.
- Python dependencies are pinned in `requirements-lock.txt:1-25`. `config_template.py:12-32` describes the local `config.py` copy; the current checkout has no `config.py`.
- Frontend scripts are `web/frontend/package.json:8-14` (`typecheck`, `test`/Vitest, and related existing scripts). The frontend job uses Node 22 per `web/frontend/package.json:5-6`.
- FR-03 requires the runner command in the `AGENTS.md` command block when FR-10 lands (`plans/v2-fable-review.md:196-202`; `AGENTS.md:48-68`). No existing capability covers test tiers, so this change adds one cohesive capability.

## Capabilities

### New Capabilities

- `test-tiers`: Defines test-file classification, provider-free isolated execution, reports, and the advisory CI contract.

### Modified Capabilities

- None.

## Impact

The implementation is limited to the test inventory/manifest and runner under `scripts/`, one Python CI workflow, the existing frontend CI commands, and the minimal `AGENTS.md` command addition. It uses the existing Python lock and frontend scripts; it adds no dependency. The new action allowlist is limited to the four named actions above, pinned by full commit SHA with provenance recorded in the PR. It does not alter runtime/gameplay behavior or live-gate requirements.
