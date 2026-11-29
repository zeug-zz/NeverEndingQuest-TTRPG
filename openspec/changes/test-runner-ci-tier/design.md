# Design

## Context

See `proposal.md` for motivation and `specs/test-tiers/spec.md` for the contract. At the planning base, `git ls-files 'scripts/test_*.py' 'scripts/**/test_*.py' | sort -u | wc -l` returns 476 tracked test files, matching FR-10's approximate count. A filesystem search returns 477 because the populated workspace also contains one pre-existing untracked `scripts/test_overseer_watcher.py`; it and its companion are unrelated user work and are not part of the candidate tree. FR-10 says to classify by test style, tripwire use, provider/network/browser markers, and `config.py` imports (`plans/v2-fable-review.md:235-263`). The two tripwire helpers are `scripts/core_chat_test_safety.py` and `scripts/combat_tactical_test_support.py`. Co-loading suites is a known isolation limitation (`plans/v2-narrative-overview.md:807-810`).

The existing Python dependency lock, template config, and frontend scripts are authoritative inputs: `requirements-lock.txt`, `config_template.py`, and `web/frontend/package.json`. The frontend job is workflow-only and must be coordinated with worktree N; it does not own frontend source changes.

## Goals / Non-Goals

**Goals:**

- Make the inventory and baseline reproducible at the full planning SHA `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.
- Keep the manifest as the one classification source and make drift fail closed.
- Reuse Python's standard `unittest` invocation for unittest modules, while retaining direct argument-list execution for plain test scripts.
- Make core CI useful on an actual clean checkout, not only on a populated developer tree.
- Keep CI advisory until the owner decides otherwise after ten consecutive green `main` runs.

**Non-Goals:**

- Fixing quarantined tests, moving test files, or introducing pytest.
- Adding dependencies or GitHub Actions beyond the proposal's allowlist without owner review.
- Changing frontend source, live-gate rules, or gameplay/runtime behavior.

## Decisions

1. **Use one versioned manifest, checked against the candidate Git tree.** Store repository-relative test paths in `scripts/test_manifest.json`, under a top-level `tests` array and a schema version. Each entry records `path`, `kind` (`unittest` or `script`), `tier`, tripwire helpers, provider/network/browser markers, and whether its import chain needs `config.py`. Quarantine entries cover failures at the recorded baseline or deterministic failures in the intended CI context; they additionally carry a reason, full `first_seen_sha` (the baseline SHA or the SHA where the CI-context failure was observed), and `owner`. Compare the manifest to the tracked/staged candidate test-file set before launching anything; this catches new tests included in the candidate without treating the pre-existing untracked workspace test as repository content. Do not adopt or move that local file, create a second test hierarchy, or change the tracked suite to accommodate it.

2. **Freeze the baseline before runner or manifest changes.** At the exact planning SHA, run each of the 476 tracked test files once in its own process, first from the populated checkout and again from a clean checkout. Do not add the pre-existing untracked test to the baseline. Use a disposable standard-library harness under project-local `tmp/test-runs/<run-id>/` until the runner exists; it passes argument lists and records `pass`, `fail`, `error`, `timeout`, `skip`, and duration. The existing unittest form is `PYTHONPATH=. .venv/bin/python -m unittest scripts.<module>` (`plans/v2-fable-review.md:246-249`); plain scripts use direct Python file invocation. Keep provider keys out of both parent and child environments.

   The clean-checkout comparison is mandatory, not a secondary smoke test. Tests that require untracked local paths such as `config.py`, `tmp/` evidence, `.venv`, or `modules/Capture_Arena` runtime areas must skip with the exact missing path named. CI may create `config.py` only by copying the tracked template into its ephemeral workspace when the core import chain requires it; the copy has no provider credentials.

3. **Make the tier interface safe by default and useful for baseline reproduction.** `--tier` defaults to `core`; `slow` is opt-in; `manual` is reported but never launched by the unattended runner; `quarantine` can be explicitly exercised and remains excluded from core. `all` runs core, slow, and quarantine while recording manual entries as not run, providing one command for a full baseline count. A quarantine failure remains a failed `all` run; its classification does not hide the result. The simplest alternative, requiring one command per tier, is less reproducible and obscures the all-tier counts.

   `--jobs` controls the number of separate child processes, not test co-loading; default it to one until parallel safety is demonstrated. `--timeout` is a per-file process limit chosen from measured baseline durations and the CI time budget, with the selected value documented. `--report` names a report file beneath `tmp/test-runs/<run-id>/`; generate a run ID when omitted. This avoids adding an independent baseline-only CLI.

4. **Keep subprocess and provider boundaries explicit.** Build each child environment from an allowlist rather than copying the parent environment, set the project import path explicitly, and omit provider credentials. Build `argv` arrays for both unittest modules and plain scripts; never pass shell strings. Preserve one subprocess per test file even when `--jobs` is greater than one. Existing test tripwires or injected provider-boundary guards must block and count any attempted provider call; a nonzero attempt count prevents a provider-free pass.

5. **Keep reports durable for the run and safe to upload.** Write a structured report under `tmp/test-runs/<run-id>/` with source SHA, tier, each selected file's status and duration, manual/not-selected reasons, aggregate totals, and provider-call count. Write the report on failures and timeouts as well as success. Console status lines use ASCII `[PASS]`, `[FAIL]`, `[ERROR]`, `[TIMEOUT]`, and `[SKIP]`; escape non-ASCII diagnostic text rather than allowing it into the summary. The CI artifact upload runs even when tests fail.

6. **Add CI without creating a new enforcement gate.** Use one `python-tests.yml` workflow on pull requests and pushes to `main`, with independent Python-core and frontend jobs. The Python job creates the workspace `.venv` and installs from `requirements-lock.txt`; the frontend job uses `npm ci`, `npm run typecheck`, and `npm run test -- --run` under `web/frontend/` on Node 22. Keep the job advisory by leaving it out of required branch protection; failures remain visible. Before editing the frontend job, coordinate the workflow touch with worktree N.

   Use only `actions/checkout`, `actions/setup-python`, `actions/setup-node`, and `actions/upload-artifact` unless the owner approves an addition. Pin every `uses:` reference to a full commit SHA. Record each action's upstream repository, release/version, resolved SHA, and provenance source in the PR, following the full-SHA provenance example in `.github/workflows/security-audit.yml:103-108`; do not copy mutable version tags from older workflow steps.

7. **Keep adoption and live-gate authority with the owner.** Ten consecutive green runs on `main` trigger an owner request to consider making the check required. No automation changes branch protection. A green CI report remains ordinary test evidence and cannot satisfy, waive, or alter any live-gate requirement.

## Risks / Trade-offs

- **A test can be mislabeled core despite provider or local-data dependencies** -> Review static markers and import chains before manifest approval; run the baseline twice; keep credentials out of the process environment; fail closed on attempted provider calls and missing manifest entries.
- **Quarantined failures can be mistaken for a green aggregate** -> Keep their per-file outcomes visible and make an `all` run fail on selected failures; never fix or silently reclassify them as part of this change.
- **Developer-only files can make a populated run look healthier than CI** -> Require clean-checkout results and named skips for each missing untracked path; core CI must pass in the clean job workspace.
- **Action pin drift or unreviewed workflow expansion weakens supply-chain review** -> Require full-SHA pins and PR provenance, and stop for owner review before introducing an unlisted action or package.

## Migration Plan

No application, data, or test-file migration is required. Introduce the workflow as advisory; after ten consecutive green `main` runs, ask the owner to make a separate branch-protection decision. The live-gate process and its evidence authority remain unchanged.

## Open Questions

None. The timeout value is derived from the measured baseline and CI budget during implementation; this does not change the report contract or task order.
