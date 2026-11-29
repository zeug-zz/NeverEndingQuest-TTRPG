# Tasks

## 1. Inventory (read-only)

- [x] 1.1 At `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`, enumerate and statically classify every tracked candidate-tree test by unittest/plain-script style, tripwire-helper use, provider/network/browser markers, and whether its import chain needs `config.py`; do not edit test files. Retain the inventory only under `tmp/test-runs/<run-id>/`. Verify with `git ls-files 'scripts/test_*.py' 'scripts/**/test_*.py' | sort -u` and tracked-file scans such as `git ls-files -z -- 'scripts/test_*.py' 'scripts/**/test_*.py' | xargs -0 rg -l 'core_chat_test_safety|combat_tactical_test_support'` and `git ls-files -z -- 'scripts/test_*.py' 'scripts/**/test_*.py' | xargs -0 rg -n 'requests|urllib|socket|playwright|selenium|webdriver|config'` (476 tracked files at the planning base; 25 provider/network matches were reported at review time). Record the one pre-existing untracked `scripts/test_overseer_watcher.py` separately; do not run, stage, or modify it as part of this change.

## 2. Baseline at the recorded SHA

- [x] 2.1 Before changing the manifest or adding the runner, run each of the 476 tracked inventory entries in its own process in the populated checkout at the recorded SHA, with provider keys absent; retain pass/fail/error/timeout/skip and duration under `tmp/test-runs/<run-id>/populated/`. Exclude the pre-existing untracked test from the candidate-tree baseline. Use a disposable standard-library harness that invokes unittest modules as `PYTHONPATH=. .venv/bin/python -m unittest scripts.<module>` and plain scripts directly with argument lists. Verify by rerunning the recorded one-command harness invocation and comparing its report totals.
- [x] 2.2 Run the same 476-file per-file baseline at the same SHA in a clean checkout, without copying local `config.py`, `tmp/` evidence, `.venv`, or `modules/Capture_Arena` runtime data. Tests requiring absent untracked data must skip with the exact missing path named; do not count those as passes. Verify the clean-checkout report identifies the same full SHA and records outcomes separately under `tmp/test-runs/<run-id>/clean/`.

## 3. Manifest

- [x] 3.1 Add `scripts/test_manifest.json` with one entry per tracked candidate-tree inventory file, including execution kind, tier, and static markers. Assign quarantine only to failures at the recorded baseline or deterministic failures in the intended CI context, recording the full observation SHA, reason, and accountable owner for every such entry. Verify that the manifest path set matches the recorded inventory from both populated and clean checkouts, and verify exact candidate-tree file-set equality and quarantine fields with `python3 -c 'import json,pathlib,subprocess; m=json.loads(pathlib.Path("scripts/test_manifest.json").read_text()); entries=m["tests"]; got={e["path"] for e in entries}; files=subprocess.check_output(["git","ls-files","-z"]).decode().split("\0"); want={p for p in files if p.startswith("scripts/") and pathlib.PurePosixPath(p).name.startswith("test_") and p.endswith(".py") and pathlib.Path(p).is_file()}; assert len(got)==len(entries) and got==want, (want-got, got-want); assert all(all(isinstance(e.get(k),str) and e[k].strip() for k in ("reason","first_seen_sha","owner")) for e in entries if e["tier"]=="quarantine")'`.

## 4. Runner and its tests

- [x] 4.1 Implement `scripts/run_tests.py` with `--tier` (`core` default, `slow`, `manual`, `quarantine`, or `all`), `--jobs`, per-file `--timeout`, and `--report`; validate manifest completeness before launch, build child environments without provider keys, and use argument-list subprocesses with one process per file. Record statuses, durations, provider-call count, and the source SHA under `tmp/test-runs/<run-id>/`; keep summary output ASCII with `[PASS]`/`[FAIL]`. Verify syntax and the documented CLI with `.venv/bin/python -m py_compile scripts/run_tests.py` and `PYTHONPATH=. .venv/bin/python -m scripts.run_tests --help`.
- [x] 4.2 Add `scripts/test_run_tests.py` and its manifest entry. Prove missing/duplicate manifest entries fail before launch, files run in separate processes with provider keys absent, timeout/report outcomes are recorded, and a deliberately failing fake test makes the runner exit unsuccessfully. Verify with `PYTHONPATH=. .venv/bin/python -m unittest scripts.test_run_tests`; also document the one-command all-tier baseline reproduction using `PYTHONPATH=. .venv/bin/python -m scripts.run_tests --tier all --jobs 1 --timeout <measured-seconds> --report tmp/test-runs/<run-id>/report.json`.

## 5. CI and frontend job

- [ ] 5.1 Add `.github/workflows/python-tests.yml` for `pull_request` and pushes to `main`; create the workspace `.venv`, install with `.venv/bin/python -m pip install -r requirements-lock.txt`, run the core tier without provider keys, copy `config_template.py` to `config.py` only in the workspace if needed, and upload the report even on test failure. Keep the workflow advisory and pin only the proposed actions by full commit SHA with provenance recorded in the PR. Verify triggers, lockfile install, report upload, and full-SHA `uses:` pins by reviewing `rg -n 'pull_request|branches:|requirements-lock|run_tests|upload-artifact|if: always|uses:' .github/workflows/python-tests.yml`.
- [ ] 5.2 Coordinate the workflow edit with worktree N, then add its Node 22 frontend job using existing scripts only: `npm ci`, `npm run typecheck`, and `npm run test -- --run` from `web/frontend/`. Do not edit frontend source. Verify with `npm ci && npm run typecheck && npm run test -- --run` in `web/frontend/`.

## 6. AGENTS.md command and usage documentation

- [ ] 6.1 Add the minimal runner command to the existing `AGENTS.md` command block as required by FR-03; keep tier/flag details in `scripts/run_tests.py --help` rather than expanding general guidance. Verify with `rg -n 'scripts.run_tests|run_tests.py' AGENTS.md` and `PYTHONPATH=. .venv/bin/python -m scripts.run_tests --help`.

## 7. Final verification

- [ ] 7.1 Run the core tier in a fresh clean checkout of the candidate tree with provider keys absent and no local-only runtime data. The core tier must be green without `config.py`, unless the workflow copies `config_template.py` into that workspace; every missing untracked path must appear in a skip reason. Verify using `PYTHONPATH=. .venv/bin/python -m scripts.run_tests --tier core --jobs 1 --timeout <measured-seconds> --report tmp/test-runs/<run-id>/report.json` and inspect the retained report.
- [ ] 7.2 Run the ASCII scan and strict OpenSpec validation; verify both pass with `python3 scripts/check_ascii_compliance.py --summary-only` and `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate test-runner-ci-tier --strict`.

## Stop Points

- Pause for owner review before adding any package or GitHub Action beyond the proposal's allowlist.
- Pause if any test can pass only when supplied a secret; do not put provider keys in CI or weaken provider-free acceptance.
- Do not fix quarantined tests, move test files, adopt pytest, or treat this CI tier as live-gate evidence.

## Workflow follow-up

- After ten consecutive green runs on `main`, ask the owner whether to make the check required. Branch protection remains unchanged unless the owner takes that action.
