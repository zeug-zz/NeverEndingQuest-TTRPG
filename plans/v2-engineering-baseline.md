# Wave 1.5 Engineering Baseline

## Snapshot boundary

Target checkout: `353b7e19cd638135c0be29d1e2a1f1086516cb3e`
(`chore/v2-engineering-consolidation`). This is an evidence and routing
snapshot, not a runtime authorization, a fresh verification, or a clean-worktree
claim. Planning documents had pre-existing edits; the scoped runtime roots had
no source delta from the target commit. Counts below use the tracked source and
manifest at that SHA unless identified as historical or primary-supplied.

The reproducible AST scope is tracked Python under `core/`, `updates/`,
`utils/`, `web/`, and root `main.py`: 361 files parsed with no errors.

| AST measure | Count |
| --- | ---: |
| Function and async-function definitions | 5,666 |
| Definitions without a return annotation | 987 |
| `ast.Name` references named `Any` | 5,793 |
| Bare `except` handlers | 87 |
| `except` handlers whose body is only `pass` | 284 |
| Textual `json.dump(` matches | 83 |
| AST executable `json.dump` calls | 81 |

These are syntactic inventory signals, not defect counts or quality scores.
Function totals include nested definitions and methods; the missing-return
count does not distinguish public API from private helpers. `Any` counts only
`ast.Name` nodes named `Any`, not type usage or severity. Bare-except and
pass-only-except counts are different predicates and may overlap. The text
search can match comments or examples; the AST count recognizes only calls
whose callee has the exact `json.dump` attribute shape. It does not count
aliases, other JSON APIs, or all persistence writes.

Reproduce from the repository root at the target SHA (standard-library Python):

```bash
git diff --quiet 353b7e19cd638135c0be29d1e2a1f1086516cb3e -- core updates utils web main.py
python3 - <<'PY'
import ast
import pathlib
import re
import subprocess

paths = [
    pathlib.Path(path)
    for path in subprocess.check_output(
        ["git", "ls-files", "--", "core", "updates", "utils", "web", "main.py"],
        text=True,
    ).splitlines()
    if path.endswith(".py")
]
functions = []
handlers = []
any_names = 0
json_dump_matches = 0
json_dump_calls = 0
for path in paths:
    text = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(text, filename=str(path))
    nodes = list(ast.walk(tree))
    functions.extend(
        node for node in nodes
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    )
    handlers.extend(node for node in nodes if isinstance(node, ast.ExceptHandler))
    any_names += sum(isinstance(node, ast.Name) and node.id == "Any" for node in nodes)
    json_dump_matches += len(re.findall(r"json\.dump\(", text))
    json_dump_calls += sum(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "dump"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "json"
        for node in nodes
    )
print({
    "files": len(paths),
    "functions": len(functions),
    "missing_return_annotations": sum(node.returns is None for node in functions),
    "Any_name_refs": any_names,
    "bare_except": sum(node.type is None for node in handlers),
    "pass_only_except": sum(
        bool(node.body) and all(isinstance(child, ast.Pass) for child in node.body)
        for node in handlers
    ),
    "json_dump_regex_matches": json_dump_matches,
    "json_dump_ast_calls": json_dump_calls,
})
PY
```

## Test and OpenSpec inventories

At the target SHA, `scripts/test_manifest.json` is schema version 1 and still
declares baseline SHA `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`. Its 503 entries
are 414 core, 1 slow, and 88 quarantine. The quarantine entries comprise 81
unittest and 7 script entries. Within quarantine, 24 entries require config and
42 carry provider-network markers; 15 entries carry both, so these are
overlapping marker subsets, not separate buckets. Their union is 51 entries;
the marker counts do not establish which tests are safe or ready to promote.
No manifest entry was moved, removed, or rerun for this snapshot.

Reproduce the manifest totals and quarantine subsets with standard-library
Python:

```bash
python3 - <<'PY'
import collections
import json
import pathlib

tests = json.loads(
    pathlib.Path("scripts/test_manifest.json").read_text(encoding="utf-8")
)["tests"]
quarantine = [test for test in tests if test["tier"] == "quarantine"]
needs_config = [test for test in quarantine if bool(test.get("needs_config"))]
provider_network = [
    test for test in quarantine if bool(test.get("provider_network_markers"))
]
print({
    "total": len(tests),
    "tiers": dict(collections.Counter(test["tier"] for test in tests)),
    "quarantine_kinds": dict(collections.Counter(test["kind"] for test in quarantine)),
    "quarantine_needs_config": len(needs_config),
    "quarantine_provider_network": len(provider_network),
    "quarantine_both_markers": len(
        {test["path"] for test in needs_config}
        & {test["path"] for test in provider_network}
    ),
})
PY
```

The active-change inventory reviewed `openspec list` and
`openspec instructions apply --change <id> --json` for all nine active changes.
At that inventory point, seven partial changes reported `ready`, two complete
changes reported `all_done`, and 136/166 task checkboxes were checked.
`ready` and `all_done` are CLI/apply summaries, not execution authorization or
current status adjudication. Task boxes can be stale; use the current overview
and owner rulings below when they disagree.

| Change (`tasks.md`) | Apply progress at inventory | Current routing / disposition |
| --- | ---: | --- |
| [`v2-opentunnel-sharing-lifecycle`](../openspec/changes/v2-opentunnel-sharing-lifecycle/tasks.md) | 33/35 | N3 contract-v6 tasks 6.2 and 8.5 share the same paired evidence requirement: a macOS v6 rerun and native-Linux arm64 owner leg at one final SHA and matching live/preflight manifest digests. Each leg remains separately booked; do not duplicate the pair for the two task records. Historical v5 macOS attempt 28 cannot carry forward. |
| [`v2-network-packaging-release`](../openspec/changes/v2-network-packaging-release/tasks.md) | 11/12 | Primary-owned task 6.1 still needs clean-install/update evidence on macOS arm64 and Linux arm64. Its installed packages then feed the separately booked lifecycle task 6.2 at the same reviewed SHA. This is separate from the shared 6.2/8.5 task evidence description, not a builder task. |
| [`v2-mise-en-scene-study3b-hydration-parity`](../openspec/changes/v2-mise-en-scene-study3b-hydration-parity/tasks.md) | 17/17 | `all_done`; closed research/tooling record, review-only. No Study 3b replay, prior-study mutation, or new PASS. |
| [`v2-mise-en-scene-study3-contract-parity`](../openspec/changes/v2-mise-en-scene-study3-contract-parity/tasks.md) | 13/15 | Historical checklist only for research status. Study 3 is closed; tasks 5.1/5.2 do not authorize integration, a replay, or another PASS. |
| [`v2-mise-en-scene-authoring-projection-evaluation`](../openspec/changes/v2-mise-en-scene-authoring-projection-evaluation/tasks.md) | 10/14 | Research/evaluation is closed for this snapshot. Section 2 was not authorized; the old offline-prototype allowance does not reopen this closed research. |
| [`v2-mapping-pilot-execution`](../openspec/changes/v2-mapping-pilot-execution/tasks.md) | 8/10 | SP4 is closed by owner decision. The unchecked live/review checklist is stale routing evidence, not permission to replay or collect ratings. |
| [`v2-live-gate-provider-free-preflight`](../openspec/changes/v2-live-gate-provider-free-preflight/tasks.md) | 9/9 | `all_done`; review-only. Completion of this tooling change is not an exact-SHA preflight result or a live-gate PASS for another change. |
| [`v2-internet-gameplay-verification`](../openspec/changes/v2-internet-gameplay-verification/tasks.md) | 31/46 | N4 provider-free/live prerequisites remain as detailed below. Do not infer readiness from the `ready` label or task checkboxes in isolation. |
| [`narrator-g4-fixture-consistency`](../openspec/changes/narrator-g4-fixture-consistency/tasks.md) | 4/8 | Independent primary-owned live rerun remains pending; it is not established by Narrator P0 evidence or another gate. |

## Research closure and current authority

**Disposition: CLOSED / NO REPLAY / NO NEW PASS.** This is the current routing
for the mapping pilot and standalone LLM mise-en-scene staging research. Preserve
the historical outcomes below without rerunning studies, reopening checklists,
or asserting a new PASS. Current authority is the
[V2 narrative overview](v2-narrative-overview.md) sections 7 and 10, the
[spatial plan](v2-spatial.md) (lines 3-15), and
[ADR-0034](../adrs/0034-spatial-authority-and-projections.md). Historical task
checklists and CLI `ready` states do not override those records.

- Main SP3 was **INCONCLUSIVE**: 26/30 slots attempted, 18 FAIL, 8 BLOCKED,
  and 0 PASS. Its content findings and recorded deviations stand; content-failed
  rows are not replayed.
- SP3b was **CLOSED BLOCKED**: 0/8 fixture-party profiles were accepted and
  all 19 rows lacked verified profiles. No seeding, provider call, or new
  gameplay evidence occurred. Reopening requires new owner-level authorization,
  not a retry.
- SP4 was **CLOSED** by the owner decision of 2026-11-12. The 1,048-row D1
  claim audit is recorded as **NOT AUDITED**; the seven rateable SP3 transcripts
  were owner-waived as superseded, not rated and not scored. M1's 16 original
  owner ratings were below the frozen threshold (2.625 legibility and 2.875
  usefulness versus 3.5). The waiver closes the decision gate; it does not
  manufacture audit or rating evidence.
- Standalone LLM staging studies 1 and 2 failed for protocol defects. Study 3
  failed as run (one model-attributable guarded leak and two harness-parity
  failures). Study 3b had 2/3 deterministic PASS results; independent semantic
  review found it safe and faithful but extractive, with low staging value.
  There is no Study 4. These are historical outcomes, not permission to replay
  or to claim new PASS results.
- The owner-selected spatial direction is Builder-authored grids plus
  descriptions, with Python as source/canonical authority, Firelight for
  migrated mechanical legality, and the Narrator constrained by those facts.
  Open facts remain open for the Builder or TITAN to resolve; narration does
  not resolve them. This closes the standalone LLM staging pass, not the
  broader mise-en-scene goal.
- ADR-0034 is **Accepted** (2026-11-09). Acceptance permitted later spatial
  phases to be proposed under their own OpenSpec changes; by itself it did not
  authorize implementation or evaluation spend. The owner decision on
  2026-11-12 later selected the high-level grids-plus-descriptions direction
  and closed SP4; detailed schema, scale, validation, and combat-enforcement
  choices remain phase-owned. Older authoring/evaluation task text that calls
  ADR-0034 Proposed, or leaves SP4 inputs open, is stale against the accepted
  ADR and later owner decision.
- Both build-worker sessions were paused under
  `neq-owner-pause-20261212-A/B` at the time of this snapshot; the owner lifted
  the pause on 2026-12-24. At the snapshot date, no overview reconciliation,
  `ready` state, task checkbox, or completed review resumed a worker, opened a
  new goal, or authorized implementation/live work.

The two `all_done` changes above are review-only. In particular, completed
Study 3b tooling is not a request to rerun it, and completed provider-free
preflight tooling is not a current preflight PASS. The mapping-pilot task file's
unchecked tasks 3.1/3.2 and Study 3's unchecked integration/execution tasks are
stale checklists for this purpose, not active research instructions.

## N3/N4 and independent gate routing

### N3 shared evidence

The 2026-12-02 N3 macOS v5 attempt 28 is historical and cannot carry into
contract v6. A current N3 PASS requires a booked macOS v6 rerun and a separately
booked native-Linux arm64 owner leg, both at one final SHA with matching live
and OD-6 preflight manifest digests. The paired evidence is shared by lifecycle
tasks 6.2 and 8.5; one pair of reviewed platform runs supports both task records.
The N3 packaging task 6.1 clean-install/update evidence remains a separate
primary-owned requirement. No N3 v6 verdict is claimed here.

The primary also still needs the LuLu outbound allow rule for the Capture_Arena
companion before the N3 work. The current overview section 10.4 is the source
for that and other owner actions.

### N4 open IDs and dispositions

The current N4 status is pending, with no live work. The full current owner and
gate context is the [overview section 10.2/10.4](v2-narrative-overview.md)
and `openspec/changes/v2-internet-gameplay-verification/tasks.md`.

| Open or unchecked ID(s) | Disposition |
| --- | --- |
| 1.1-1.3 | Owner review of the 12-cell matrix and external handoff, provider/model route decision, then frozen manifest digest. Route remains deferred; D5 numeric caps being ratified does not decide the route. |
| 4.1-4.3 | Provider-free focused checks, 1-PC/4-PC regression checks, and repository security checks remain recorded prerequisites; use the task's existing command list, not a new test scope. |
| 4.4 | Primary-only exact-SHA provider-free preflight; it must report zero infrastructure failures and is neither a booking nor PASS. |
| 5.1-5.3 | Primary-only booking, external S1-S8 execution, evidence review, verdict, and release-index update. These cannot start until N3 PASS, the approved route/matrix, frozen manifest, focused checks, and exact-SHA preflight are in place. |
| 6.1 | Final ASCII/OpenSpec/diff validation for the N4 change after applicable work. |
| 7.2.10 | Verified as PR #258 (`0f9da454`), not #264. It is not fresh implementation work or a reason to replay. Task 7.2.11 confirms independent review; the stale planner note still needs reconciliation when allowed. |
| 7.6 | Primary-orchestrated live gate; remains pending and builder execution is prohibited. |
| 7.8 | #264 (`ad0b558a`) is review bookkeeping only. Its review status does not change the separate native-Windows live ACL/self-check requirement. |
| 7.11 | Security review passed under `neq-n-pr265-secreview-20261209` (#265). Its unchecked box is bookkeeping, not an open security review. |

Overview section 10.2 records task 7.10 as checked with planner verification at
`tasks.md:155`. The contradictory status sentence in `tasks.md:154` is stale;
7.10 is not an open ID. Its known scanner-related failures remain part of the
record, not a new gate. Do not repeat its reviewed work. The Windows Chrome/Edge
lanes still require the actual external Windows operator/device/network and
private evidence handoff; a simulated or local browser is not a substitute.

Before first player-bundle publication, the owner must configure repository
variable `PLAYER_BUNDLE_PUBLISHERS`, create the player-bundle `v0.1.0` release
tag, and review the resulting pin commit and exact source SHA. No bundle
tag/pin or tester release is claimed.

### Narrator G4 independence

`narrator-g4-fixture-consistency` is an independent gate. Its provider-free
fixture tasks 1.1-3.1 passed, but primary-owned tasks 4.1-4.4 still require a
fresh booking/preflight, separate 1-PC and 4-PC reruns, and a defect-specific
review. This work is independent of Narrator P0 and does not pass the full G4
matrix.

## Primary-supplied OpenSpec validation snapshot

Primary verification snapshot at `353b7e19` before the new scaffold. The
commands below are the primary's recorded invocations (including `--json`),
not commands rerun for this document:

| Command form | Primary-supplied result |
| --- | --- |
| `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate --changes --strict --json` | 9/9 active changes valid |
| `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate --specs --json` | 481/481 passed, 0 failed |
| `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate --specs --strict --json` | 209/481 passed; 272 warning failures, of which 268 were placeholder-purpose related |

The strict-spec result is not a clean pass. These results describe the primary's
verification snapshot, not a fresh run here or evidence that a later change's
live gate passed.

## Historical persistence inventory and limits

The existing [Narrator P0 persistence inventory](v2-narrator-p0/persistence-inventory.md)
is historical: it was audited at source SHA
`ce6fdccde2b5df38cfef94a85e4a1c4d04518189`, not at this snapshot. It records
84 textual `json.dump(` matches, 82 executable calls, 45 persisted-state calls,
32 debug/log calls, 5 temporary-file calls, and 2 non-executable matches. Of
the 45 persisted-state calls, 44 bypassed canonical writers across 28 files;
one was the `safe_write_json()` implementation.

At target SHA `353b7e19cd638135c0be29d1e2a1f1086516cb3e`, the same scoped search
returns 83 textual matches and AST confirms 81 executable `json.dump` calls.
The historical inventory's primary matched 44 original persisted-state
statement texts across 28 files; this was statement-text matching, not
classification of current call sites.
The only per-file change from the historical search is
`utils/file_operations.py`: its canonical writer now uses `json.dumps()`
followed by a file write instead of `json.dump()`. The historical 45/44/1
classification is not a refreshed current classification, and the 44 bypasses
are not a current semantic defect count. A fresh file-by-file call-site and
destination audit is separate work; debug output, JSONL logs, and temp files
must not be conflated with canonical persisted state.

## Refreshed routing pointers

These references route later work; they do not grant authorization. Recheck
current call sites and owners before apply.

| Package | Current plan and evidence pointers |
| --- | --- |
| FR-16 single-runtime unification | `plans/v2-fable-review.md:406-428`; `plans/v2-narrator-p0/hotspot-seams.md:22,32-48`; `scripts/test_single_tabletop_runtime_compatibility.py`. Completed, not pending. |
| FR-20 Narrator identity/events | `plans/v2-fable-review.md:432-442`; `plans/v2-narrator-p0/identity-contract.md`; `plans/v2-narrator-p0/event-envelope.md`; hotspot seams `:26-27`; `run_memory_migrations` and `scripts/test_memory_foundation.py`. Preserve PR1 identity -> PR2 envelope/commit hooks -> PR3 backfill ordering and the single event migration chain. |
| FR-23 prompt assembly/context views | `plans/v2-fable-review.md:473-500`; hotspot seams `:23-25`; `get_ai_response` and `update_conversation_history`. Step 1 is byte-identical extraction; Step 2 changes context views only after the seam. |
| FR-24 persistence | `plans/v2-fable-review.md:502-517`; `plans/v2-narrator-p0/persistence-inventory.md`; hotspot seams `:20-30`; `generate_chat_history`. Classify by final destination, route state to canonical writers, keep debug/log/temp outputs distinct, and keep `core/combat/` edits with its owner. |
| N4 player frontend boundary | `openspec/changes/v2-internet-gameplay-verification/tasks.md:39-68,103-156`; `web/frontend/src/App.tsx:39-52` (component/client state), `:92-117` (socket lifecycle/cleanup), `:119-126` (accepted receipt handling), `:242-250` (active-PC selection), and `:272-331` (input guards and command dispatch); `web/frontend/e2e/n4-run/live/real-ports-e2e.node-test.mjs`. `player-store.ts` and `player-protocol.ts` hold the client store and protocol contracts. `App.tsx` is presentation/client state, not host authority or canonical gameplay state. |

## Quality and tooling recommendations (NOT APPLIED)

These are follow-up recommendations only. This snapshot changes no source,
manifest, CI configuration, test tier, warning policy, or tool installation.

- **Strict-spec debt:** keep the primary-supplied 209/481, 272 warning failures,
  and 268 placeholder-purpose-related failures as the baseline. Remediate in
  small capability-scoped batches, preserve meaningful purpose text, and
  revalidate after each batch. Metric: strict findings per validation run,
  reported as passed/total and warning-failure count; the desired trend is
  fewer existing findings and no newly introduced findings, not a synthetic
  all-green claim.
- **Quarantine triage:** assign each quarantined entry an owner, concrete
  quarantine reason, and exit criterion before changing its tier. Metric:
  quarantined entries by `kind`, `needs_config`, and provider-network marker,
  plus the intersection; these dimensions overlap and must not be added as
  disjoint totals. Existing snapshot: 88 total, 81 unittest, 7 script, 24
  config-required, 42 provider-network-marked, 15 with both.
- **Persistence follow-up:** audit a site's final destination and canonical
  owner before changing its writer. Metric: semantically classified
  persisted-state sites that bypass the canonical writer, grouped by file and
  owner. The historical 44-site count is not the current value for that metric.
- **AST trend use:** compare only identical source scopes and exact counting
  predicates. AST counts are syntactic indicators; prioritization needs
  call-site review and focused evidence, not count-driven refactors.
- **Tooling scope:** reuse configured validators and test tiers. Any proposed
  new checker, runner, dependency, or CI gate requires separate owner approval;
  no new tooling is installed or enabled by these recommendations.
- **Coordinated workflow:** recommend (not applied here) a shared policy handoff,
  one impact map, a single TDD slice, bounded retries with escalation, evidence
  pointers, and tracking first-pass verification rate: tasks passing primary
  verification on the first try divided by tasks verified.

This snapshot records status and evidence only. It does not direct workers,
authorize implementation, grant a live booking, or assign a gate
verdict.
