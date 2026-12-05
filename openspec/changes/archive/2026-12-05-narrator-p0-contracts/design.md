# Design

## Context

See `proposal.md` for the motivation and scope. The read-only audit baseline is tree-base commit `ce6fdccde2b5df38cfef94a85e4a1c4d04518189` on `docs/fr12-narrator-p0`, defined as `git merge-base HEAD origin/main`; the change artifacts are committed on top of that base. At inspection time the worktree also contained pre-existing untracked `plans/references/`, `plans/relay-plan.md`, `plans/skill.md`, `scripts/run_overseer_watcher.py`, and `scripts/test_overseer_watcher.py`; this change does not claim ownership of or modify them.

Existing code supplies partial, separately-owned contracts: `turn_commit.py` has turn/applied IDs and receipts; `web/extensions/player/contracts.py` defines a player-protocol envelope, not the Narrator committed-event envelope; `memory_db.py` has entities, aliases, events, and provenance tables. Firelight G0 defines a receipt-to-envelope seam, while ADR-0018, ADR-0033, and ADR-0034 constrain identity lifecycle and authority. These are inputs to the P0 documents, not permission to edit their owners.

## Goals / Non-Goals

**Goals:**
- Deliver a source-bound, reproducible P0 document set under `plans/v2-narrator-p0/` when this change is implemented.
- Make cross-track ownership, review state, budgets, fixture outcomes, and stop conditions auditable.
- Reserve the FR-16/FR-11-dependent baseline work without treating it as authorized or complete now.

**Non-Goals:**
- Implement Narrator memory, gameplay, compression removal, persistence remediation, Firelight bridge, Spatial behavior, or player protocol changes.
- Treat the Overseer's starting-position acceptance as a final cross-track signature or supply future track confirmations on their behalf.
- Reopen the OD-3 approval already ratified for Narrator P0 in the main checkout; that approval does not waive FR-16, FR-11, budget, or live-window gates.
- Rename N0-N6 gates, edit the narrative overview or ADRs, or take live-capture evidence before its prerequisites.

## Decisions

### 1. Use a small document-first package

The implementation deliverables are these eight documents; no inventory generator or parallel runtime schema is introduced.

| File under `plans/v2-narrator-p0/` | Contract content |
| --- | --- |
| `baseline-audit.md` | Baseline SHA and dirty-tree ownership; narrator calls/retries, memory/context, save/export/switch paths, ADR/OpenSpec ownership, deployment/provider/platform assumptions, and the eventual reference-prompt/transcript/model/provider/usage/latency evidence index |
| `event-envelope.md` | A: envelope field/source/migration/consumer map; perspective, packet, and agenda contract boundaries |
| `identity-contract.md` | B: one typed identity contract, required lifecycle cases, the recorded starting-position acceptance, required track re-confirmation, and unresolved decisions |
| `campaign-bundle-contract.md` | Campaign save/export/switch contract and FR-33 confirmation that P2a can carry empty bank-registry and ingestion fields until P2b |
| `hotspot-seams.md` | C: section 8 extended to function/file, first owner, next owners, merge order, reviewer, and disposition |
| `compression-inventory.md` | E: one row per mechanism with caller, trigger, input, output destination, model call, and diary/Story readers |
| `persistence-inventory.md` | F: one row per direct runtime `json.dump(` site and its state/debug-log/temp classification |
| `budgets-and-fixtures.md` | G: ratified hard rules, baseline-derived budgets requiring Overseer ratification, and section 16 fixture outcomes, including known baseline failures without untested causal attribution |

The simplest alternative is a single omnibus audit file. Separate files are retained because identity signatures, hotspot ownership, and inventory rows have different reviewers and reproducibility checks; merging them would obscure those review boundaries. The package remains documents only until the separately gated D phase.

### 2. Bind inventories to the checked baseline and exact commands

Record the full baseline SHA and `git status --short --branch`; preserve pre-existing dirty-tree entries as out of scope. All inventory tables include source file/line evidence and record command, scope, count, and result. The FR-12 F count is scoped to runtime roots, not every Python file:

```bash
rg -c 'json\.dump\(' --glob '*.py' core updates utils web main.py | awk -F: '{ n += $NF } END { print n }'
```

This command reports 84 at the recorded baseline. The inventory classifies each occurrence as persisted state, debug/log output, or temporary output. Persisted-state rows inform FR-24; remediation and its guard test remain FR-24 work, not this P0 package.

The event map cites rows from `core/combat/turn_commit.py:74-111,163-230,291-343,374-437`, `web/extensions/player/contracts.py:297-339,342-386`, `core/memory/memory_db.py:138-163,198-224,327-335`, and `plans/v2-firelight-g0/design.md:155-183`. It explicitly records that the player protocol's instance/session/event cursor fields are not a substitute for Narrator commit identity. The field map reuses `turn_id` and commit identity where present and identifies Firelight receipt fields as a producer seam, not an already-integrated envelope.

Compression discovery is recorded with reproducible source searches and per-row file/line references. `agnostic_conglomerator.py` and `conversation_compression.py` are removal candidates only; any removal belongs to P4 or a separately approved cleanup. The inventory states whether diary and Story readers depend on each mechanism rather than inferring that unused-looking code is safe to delete.

### 3. Record review, not implied approval

"Reviewed" means the row or contract records the reviewer role/name, date, disposition, and evidence or requested correction. An empty reviewer or disposition is pending, not approved. The Overseer accepted the identity contract as the starting position for Narrator P1, Spatial S1, and Firelight G2 under the owner's standing instruction; these tracks do not yet have separate owners. This is not a final cross-track signature. The identity contract records the reviewer, disposition, and date, and each track's own change MUST re-confirm or amend the contract at its start. It covers canonical-owner minting, display-name independence, authored module scope versus campaign-created scope, aliases as lookup rather than truth, rename, ADR-0018 in-place NPC-to-PC promotion, and module transition. No signature is fabricated by the author.

The hotspot table carries forward the source ownership and merge order in `plans/v2-fable-review.md:589-605`. It records the specific functions/files and row owners, including the FR-16 and FR-23 prompt seams, Spatial exits/atlas, validation prompt, FR-20 commit/event store, Narrator compression, Network player web, and host web. It does not change the source plan or silently reassign an owner.

### 4. Keep owner decisions as stop points

The four hard rules are RATIFIED by the Overseer under the owner's standing instruction. The 16 numeric budgets have no proposed values or baseline data yet. Tasks 2.1-2.3 produce the baseline reference captures; task 1.10b derives each budget as a stated margin over its measured baseline, records the method, and obtains Overseer ratification. Candidate measurement remains blocked until task 1.10b is complete. Baseline reference captures are not candidate measurements and are gated separately on FR-16, FR-11, and a booked live window. No retrospective threshold change can turn a failed result into a pass. Documentation and code inventories that do not measure a candidate may proceed.

The campaign bundle document confirms the FR-33 P2a shape only: bank-registry and ingestion fields can be present and empty before P2b. It does not claim P2b implementation or service availability. The ordering note for FR-02/OD-8 gate renaming stays a dependency note; gate renaming is a separate package.

### 5. Keep Part D final and gated

D1 and D2 remain unchecked and explicitly blocked in `tasks.md`. D1 logging code lands in this same change only after FR-16 merges. It uses a dedicated `debug_config.py` category, marks host code `# TABLETOP MODE:`, records per-block byte counts and cached-token data, and adds a proof that model-bound bytes are identical with logging disabled and enabled. It does not alter prompt assembly or provider policy.

D2 is run and judged by the primary orchestrator, not a builder. The baseline reference captures cannot start before FR-16, a clean FR-11 provider-free preflight at the exact run SHA, and a booked live window. These captures supply the measurements needed by task 1.10b; they are not candidate measurements. Candidate measurement remains blocked until the 16 baseline-derived budgets have each been proposed with a stated margin and method and ratified by the Overseer. The capture uses an isolated copy under `tmp/combat_capture/`, port 8360, `NEQ_OPEN_BROWSER=0`, and the repository venv; evidence is preserved under `tmp/router-rollout/narrator-p0/<run-id>/` before teardown. Both 1-PC and 4-PC cases are required. The primary records scenario/party/seed, worktree and model/provider identity, expected versus observed checks, and artifact paths. Missing scenarios, timeout, or failed assertions remain FAIL/BLOCKED.

OD-3 approval to run Narrator P0 in the main checkout is recorded as ratified in `baseline-audit.md:5-18`. It does not authorize candidate measurement or waive FR-16/FR-11/live-window gates. Anything requiring an overview or ADR edit is out of scope and stops for separate ownership review. Candidate measurement stays blocked until task 1.10b is complete. No unresolved design choice is silently assigned a default.

## Risks / Trade-offs

- [Inventory drift after the recorded SHA] -> Bind each count and source row to the recorded SHA and rerun the recorded command if the baseline changes.
- [Starting-position acceptance is mistaken for a final cross-track signature] -> Each track's own change MUST re-confirm or amend the identity contract at its start.
- [Numeric budgets lack baseline data] -> Complete baseline tasks 2.1-2.3, derive each budget as a stated margin with its method recorded, and obtain Overseer ratification before any candidate measurement.
- [Runtime logging changes request behavior] -> Gate it behind the dedicated debug category and require byte-identity proof before accepting D1.
- [Capture evidence is mistaken for a builder PASS] -> Keep D2 primary-owned and judge required assertions, not driver exit status alone.

## Closeout disposition (ruling neq-w1-fr12-14-closeout-20261205, 2026-12-05)

- FR-12: (a) The four review documents (`event-envelope.md`, `hotspot-seams.md`, `compression-inventory.md`, and `persistence-inventory.md`) are ACCEPTED as the P0 recorded inventories; (b) the identity contract stands as the accepted starting position, with re-confirmation required at each track's start (`neq-w1-fr12-inputs`), satisfying the P0 criterion; (c) the 1-PC `p1-06` and 4-PC `p4-06` baselines evaluate `READY_FOR_PRIMARY_REVIEW` after #204 and are ACCEPTED as P0 reference baselines (complete-with-caveat, not a G4 gate PASS); no rerun. Of 16 budgets, 4 are ratified and 12 are deferred to the Narrator P1 change (`neq-w1-fr13-verdict-audit-20261202`, item 3).
