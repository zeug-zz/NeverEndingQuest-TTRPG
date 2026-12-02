# test-tiers Specification

## Purpose
Defines how Python test files are classified and executed in isolated, provider-free tiers, and how their results are reported and surfaced through advisory CI.

## Requirements

### Requirement: Every Python test file is classified in the manifest

The manifest MUST contain exactly one entry for every tracked or staged candidate-tree `scripts/test_*.py` file and record its execution kind, tier, tripwire-helper use, provider/network/browser markers, and whether its import chain needs `config.py`.

#### Scenario: A candidate-tree test file is missing from the manifest
- **WHEN** the runner discovers a tracked or staged candidate-tree `scripts/test_*.py` file with no manifest entry
- **THEN** it MUST fail before launching any test and identify the unclassified path

#### Scenario: A manifest entry is duplicated or malformed
- **WHEN** a test file has duplicate entries or lacks required classification fields
- **THEN** the runner MUST fail before launching tests and identify the invalid entry

### Requirement: Tier membership controls automated eligibility

Each entry MUST have exactly one tier: `core` (deterministic provider-free), `slow` (longer provider-free), `manual` (provider, network, browser, or live-window dependent), or `quarantine` (fails at baseline or deterministically in intended CI context; record the observation SHA). `--tier` MUST accept these values and `all`, default to `core`; manual entries MUST never launch; `all` runs core, slow, and quarantine and reports manual entries as not run.

#### Scenario: The core tier is selected
- **WHEN** the core tier runs
- **THEN** only core entries are launched and slow, manual, and quarantine entries are reported as not selected

#### Scenario: A manual tier is selected without its required external resource
- **WHEN** a manual entry is selected for an unattended run
- **THEN** it MUST NOT be launched and the report MUST name its required external resource

#### Scenario: A quarantine entry is declared
- **WHEN** a test is classified as quarantine because it fails at its recorded baseline or fails deterministically in the intended CI context
- **THEN** its manifest entry MUST include a non-empty reason describing the observed failure and context, the full first-seen SHA for the baseline or CI-context observation, and an owner, and the core tier MUST exclude it

#### Scenario: All automated tiers are selected
- **WHEN** the `all` tier is selected to reproduce a baseline
- **THEN** core, slow, and quarantine entries are evaluated in isolated processes and manual entries are reported as not run with their external-resource reason

#### Scenario: Quarantine metadata is incomplete
- **WHEN** a quarantine entry lacks its reason, first-seen SHA, or owner
- **THEN** manifest validation MUST fail before launching tests

### Requirement: Baselines distinguish populated and clean checkouts

The baseline MUST record the exact source SHA and results for both the populated checkout and a clean checkout. A test that requires untracked local data MUST skip when that specific path is missing and name the missing path; missing local data MUST NOT be represented as a passing test.

#### Scenario: Baseline results are captured at the recorded SHA
- **WHEN** the baseline is produced
- **THEN** its report identifies the exact SHA and distinguishes populated-checkout results from clean-checkout results

#### Scenario: A clean checkout lacks local test data
- **WHEN** a test needs an untracked path that is absent in a clean checkout
- **THEN** that test MUST skip with the missing path named, while other eligible core tests continue

### Requirement: Each automated test runs in a provider-free isolated process

The runner MUST launch each selected file in its own process, MUST NOT co-load test files, MUST omit provider-key environment variables, and MUST invoke subprocesses with argument lists rather than shell command strings.

#### Scenario: Multiple tests are selected
- **WHEN** more than one test file is selected, including tripwire-armed suites
- **THEN** each file runs in a separate process with provider keys absent from its environment

#### Scenario: A provider call is attempted
- **WHEN** an automated test attempts a provider call
- **THEN** the call MUST be blocked, the test MUST NOT be reported as a provider-free pass, and the run MUST record the attempted call

### Requirement: Runner options and result reports are reproducible

The runner MUST support `--tier`, `--jobs`, `--timeout`, and `--report`. Its report MUST be written below `tmp/test-runs/<run-id>/` and record each selected file's pass, fail, error, timeout, or skip outcome and duration, plus a total provider-call count of zero for a provider-free pass. Runner status output MUST be ASCII and use `[PASS]` and `[FAIL]`.

#### Scenario: A report is requested
- **WHEN** a run is invoked with `--report`
- **THEN** the report records the run ID, source SHA, selected tier, per-file outcome and duration, and aggregate provider-call count under `tmp/test-runs/<run-id>/`

#### Scenario: A test exceeds its timeout
- **WHEN** a selected test process exceeds `--timeout`
- **THEN** the report records `timeout` and its elapsed duration, and the run fails

#### Scenario: A provider-free run completes
- **WHEN** every selected test completes without an attempted provider call
- **THEN** the report records zero provider calls and the summary uses ASCII `[PASS]`/`[FAIL]` status markers

### Requirement: Test failures fail the selected run

The runner MUST return a failing run result when a selected test fails, errors, times out, or an attempted provider call is detected; expected quarantine classification MUST NOT make a core run include that file.

#### Scenario: A selected test deliberately fails
- **WHEN** a selected test process exits with a test failure
- **THEN** the report records `fail` and the runner exits unsuccessfully

### Requirement: Python CI runs the core tier without provider secrets

The workflow MUST run on pull requests and pushes to `main`, install `requirements-lock.txt`, run core without provider keys, and upload reports on failure. Actions MUST be full-SHA pinned with repository, version, SHA, and provenance source recorded in the PR; unlisted actions require owner review. If needed, CI MAY copy `config_template.py` to `config.py` inside the workspace only, never commit or retrieve local configuration or provider credentials.

#### Scenario: Core CI runs from a clean checkout
- **WHEN** the Python CI job runs on a pull request or push to `main`
- **THEN** it runs the core tier in a clean checkout, installs the locked dependencies, supplies no provider keys, and uploads the report

#### Scenario: A core import requires config.py
- **WHEN** a core test's import chain requires `config.py`
- **THEN** CI creates it only in the job workspace from `config_template.py`, with provider keys still absent

#### Scenario: A test run fails in CI
- **WHEN** a core test fails, errors, or times out
- **THEN** the workflow reports failure and still uploads the run report

#### Scenario: An action lacks a verified pin or provenance
- **WHEN** a workflow action is not pinned to a full commit SHA or its provenance is not recorded in the PR
- **THEN** the workflow change is not accepted until the pin and provenance are verified

### Requirement: Frontend CI uses existing scripts without source changes

The `python-tests.yml` workflow MUST include a frontend job that runs `npm ci`, `npm run typecheck`, and `npm run test -- --run` in `web/frontend/`; this capability MUST NOT require frontend source changes.

#### Scenario: The frontend job runs
- **WHEN** the workflow handles a pull request or push to `main`
- **THEN** it installs from the frontend lockfile, runs typecheck and `npm run test -- --run` once, and does not modify frontend source

### Requirement: Advisory CI and live-gate policy remain distinct

The new test workflow MUST initially remain advisory and MUST NOT be made a required branch-protection check automatically. Ten consecutive green runs on `main` MUST trigger a request for the owner to decide whether to make it required. CI test results MUST NOT count as live-gate evidence or change any live-gate rule.

#### Scenario: Ten consecutive main runs are green
- **WHEN** the workflow records ten consecutive green runs on `main`
- **THEN** the owner is asked whether to make the check required, and branch protection remains unchanged until the owner acts

#### Scenario: CI reports a green test run
- **WHEN** the core tier and frontend job pass
- **THEN** the result remains test/CI evidence and does not establish or waive a live-gate requirement
