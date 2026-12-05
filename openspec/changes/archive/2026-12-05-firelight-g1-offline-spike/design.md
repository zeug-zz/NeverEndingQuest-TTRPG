# Design

## Context

See `proposal.md` for motivation. The Overseer recorded rulings for the toolchain, source/checksum procedure, and G0 latency budget on 2026-11-30 (see the Owner Ruling Record), and subsequently approved OD-3 under ruling `neq-w1-203-204-od3-firelight-20261130`, item 2. The approval authorizes the bounded main-checkout G1 run only from a project-local `tmp/` build verified against the published `SHA256SUMS` and pinned commit; engine execution is offline, with no network and no installed binary. The approved FR-12 baseline inputs are `fr12-narr-p1-06` and `fr12-narr-p4-06`; both are now available for their respective party shapes. Measurement still requires sample count and warm-up to be frozen in the run manifest first.

ADR-0033 keeps Python as host and canonical store, pins Firelight Engine v0.1.0 at commit `e807382cac6d8686a664b5a53f4621ea4b9865ff`, and requires reproducible builds from the pin. G1 is explicitly confined to `scripts/` and disposable `tmp/` artifacts, with no runtime hook. The G0 corpus is seeded 1-PC and four-PC Capture Arena copies, a synthetic 10,000-item world, and the approved FR-12 baseline captures `fr12-narr-p1-06` and `fr12-narr-p4-06` for their respective party shapes.

The current repository already has a pending Firelight G1 row in `plans/v2-narrative-overview.md` s10.3. The row and any verdict remain overview-owner work; this change does not edit that document.

## Goals / Non-Goals

**Goals:**

- Make owner decisions explicit, and keep execution within their recorded scope and remaining prerequisites.
- Define an isolated, checksum-first, offline evidence run that can answer the G0 gaps without modifying the runtime.
- Evaluate latency only against a budget frozen before measurement and leave any miss visible.

**Non-Goals:**

- Downloading or executing an upstream Firelight release binary, measuring before the sampling method is frozen, implementing a bridge, or adding a runtime hook.
- Changing Firelight authority, canonical state, published modules, campaign data, dependency files, `AGENTS.md`, plans, ADRs, or the overview.
- Using an installed campaign, provider calls, or an unapproved package/dependency.

## Decisions

### 1. Keep execution within the recorded owner rulings

No action exceeds its recorded ruling. Rulings 1-3 below and OD-3 item 2 are recorded. OD-3 authorizes phase 3 on the FR-12 baselines `fr12-narr-p1-06` and `fr12-narr-p4-06`, subject to the offline, verified-build, and no-installed-binary constraints above. Both party-shape sources are now available. Measurement requires an immutable sample-count and warm-up method in the run manifest before it begins; owner gate review and overview handling remain owner-only.

| Ruling | Approved value and basis | Ruling status and remaining inputs |
| --- | --- | --- |
| Toolchain | Go module directive `go 1.23`; compiler/toolchain and bundled `go` build driver `go1.27.1`; standard library only. Use the ADR-0033 reproducible flags: `CGO_ENABLED=0`, `-trimpath -buildvcs=false -ldflags "-s -w -buildid="`. | Approved by ruling `neq-w1-four-calls-20261130`, item 3(a). |
| Source and published checksums | Fetch `https://github.com/MoonlightByte/firelight` by git; verify tag `v0.1.0` resolves to `e807382cac6d8686a664b5a53f4621ea4b9865ff`. Download only the v0.1.0 `SHA256SUMS` asset at `https://github.com/MoonlightByte/firelight/releases/download/v0.1.0/SHA256SUMS` for comparison with locally built outputs. Do not download or execute an upstream Firelight binary. | Approved by ruling `neq-w1-four-calls-20261130`, item 3(b)-(c). The SHA256SUMS asset and exact matching output entries are recorded in the run manifest. |
| Go toolchain archive | Download only `https://go.dev/dl/go1.27.1.darwin-arm64.tar.gz`, size 68,100,347 bytes, published SHA-256 `ee215d57e0ec269c60cc9ceca68e6bda321ba9ee5afe24f4b0988703c2d87d12`; verify before extraction to the run-local toolchain directory. | Approved by ruling `neq-w1-four-calls-20261130`, item 3(c)-(d); no system install or PATH change. |
| Latency budget and method | Ratified G0 limits are projection 20/60 ms, process call 50/150 ms, writeback/document 15/40 ms, and total 100/250 ms (p50/p95); at most two engine calls per player turn outside combat. No retrospective relaxation. | Approved by ruling `neq-w1-four-calls-20261130`, item 3(e). Sample count and warm-up are NOT FIXED BY RULING - to be frozen in the run manifest before measurement, then immutable. |
| OD-3 execution, corpus, and replay | Execute only offline from a project-local `tmp/` build verified against the published `SHA256SUMS` and pinned commit; no network during engine execution and no installed binary. Use FR-12 baseline captures `fr12-narr-p1-06` and `fr12-narr-p4-06` for their respective party shapes. | Approved by ruling `neq-w1-203-204-od3-firelight-20261130`, item 2, under the owner's standing instruction; both named baseline inputs are now available. |

OD-3 main-checkout execution is approved under ruling `neq-w1-203-204-od3-firelight-20261130`, item 2, within the scope recorded above. The supplied 4-PC baseline satisfies the ruling's source prerequisite; approval does not waive baseline provenance, the immutable sampling-method prerequisite, or owner-only gate review and overview handling.

The ruling authorizes source-by-git-fetch and a locally built output comparison, not a Firelight release binary or archive download. Do not infer or download any other asset. If the pinned tag, Go archive hash, SHA256SUMS asset digest, or matching built-output entry fails verification, stop and report the mismatch.

### 2. Isolate and verify authorized build inputs before extraction or build

Create a new, empty per-run directory under `tmp/firelight-g1-offline-spike/<run-id>/`. Download the Go toolchain archive into that run directory and verify it against the published Go checksum before extraction. Download only the approved Firelight `SHA256SUMS` asset into `release/` and compare its SHA-256 with the release metadata digest; the file is used to verify local build outputs, not to execute a release asset.

After the Go archive checksum passes, extract only into a separate empty `toolchain/` directory in the run tree. Fetch Firelight source into the disposable `source/` directory, verify the tag commit before checkout/build, and use no external modules or dependencies. Build from the pinned source, not an upstream NEQ-bundled or release binary. Record command argv, source pin, toolchain identity, flags, build output names, platform, and output checksums. Compare the locally built `firelight` and `firelight-apply` outputs with their matching `SHA256SUMS` entries; a mismatch is evidence, not a reason to alter flags or the pin. Execute only the verified local build under the approved OD-3 scope: from project-local `tmp/`, offline, with no network and no installed binary.

The ADR-0033 host support list is `darwin-arm64` and `linux-amd64`; it says Windows hosting is out of scope even though a Windows binary is published. Record the actual measurement host/platform. Do not claim a platform result that was not built and verified.

### 3. Ratify and measure the G0 latency budget as written

The ratified G0 limits and component budgets are:

| Stage | Ratified p50 | Ratified p95 |
| --- | ---: | ---: |
| World projection (cached per campaign revision) | 20 ms | 60 ms |
| Process call (spawn, encode, engine, decode) | 50 ms | 150 ms |
| Canonical writeback and document write | 15 ms | 40 ms |
| Total per engine call | 100 ms | 250 ms |

Outside combat, at most two engine calls are allowed per player turn (the proposal plus one corrected proposal after refusal). These are the ratified values from `plans/v2-firelight-g0/design.md` s7. The Narrator rule applies: a miss cannot be turned into a pass by retrospective budget relaxation.

For every measured call, use wall-clock timing around each stage and around the complete call from projection start through canonical writeback and document write. The process-call interval includes spawn, encoding, engine execution, and decoding. Compute p50 and p95 from the per-call samples for each stage and total; report sample count and environment, and do not derive total p50/p95 by adding stage percentiles. Use disposable fixture copies for writeback measurements. Sample count and warm-up are NOT FIXED BY RULING - freeze them in the run manifest before measurement, then keep that record immutable. OD-3 authorizes measurement within its recorded offline scope only after this method is frozen. If measuring a stage would require a runtime hook or touching an installed campaign, stop and report the stage as unavailable; the gate stays incomplete.

Record world-source size as the exact UTF-8 byte length of the projected source, together with the corresponding party/item shape. Measure 1-PC and four-PC seeded worlds and the 10,000-item stress world. The repository gives no numeric source-size acceptance limit, so size is reported as evidence, not treated as a separate pass threshold. Apply the owner-ratified latency limits to each required world shape, including the stress case.

### 4. Use only disposable seeded worlds and a named replay source

Create independent seeded Capture Arena copies for 1-PC and four-PC parties beneath the run's `tmp/` directory. Preserve the source/seed identity, party shape, item counts, and hashes in the run report. Generate the 10,000-item stress world as a disposable fixture. Any route durations needed by the fixture are added to that copy only, as described in the G0 design; do not edit published module data.

The approved recorded-session sources are FR-12 baseline reference captures `fr12-narr-p1-06` for 1-PC and `fr12-narr-p4-06` for 4-PC replay. Both are now available. Do not invent a recording or substitute another source. If an approved source is unavailable when replay is due, leave that replay incomplete and do not claim the G1 gate passed.

Keep Python as the authority for canonical records and PC/NPC identity. The spike observes projection and receipt/replay behavior; it does not change the engine's authority, migrate state, or write to an installed campaign. Preserve the distinction between party PCs and NPCs in the fixture and report.

### 5. Answer every G0 gap and preserve the owner gate

The evidence report has one row per gap, with observed evidence, source/artifact path, and a disposition of answered, unresolved, or blocked:

| G0 gap | Evidence question |
| --- | --- |
| 28-day campaign calendar vs. 30-day effect counter | Show how the fixture's calendar and timed-effect projection/replay relate; identify any unresolved conversion or expiry behavior. |
| Coin double-count | Show whether currency Resources and physical coin items are represented once or duplicated. |
| Missing rest scheduler | Record what the engine does and what host-side composition remains necessary; do not infer a scheduler that is absent. |
| Route durations | Record missing map durations and any fixture-only route durations used for the spike. |
| Derived vs. stored totals | Identify source facts and derived totals and show any duplicated or conflicting projection. |
| Duplicate effects | Check item-level and character-level effect records for duplicate projection. |
| Receipt-less retries | Record replay/retry outcomes and whether receipt-less item-only changes can be recovered from the evidence. |

The gate is satisfied only when the complete latency evidence fits the owner-ratified budget and the owner reviews the evidence-backed gap list. If `live_state` misses its budget, record the miss; the G0 design calls for evaluating checkpoint mode before G2, not for relaxing the threshold or declaring G1 passed.

The owner/overview owner is asked to maintain or update the pending G1 row in s10.3 after review. No G1 row is added or edited by this change.

### 6. Stop conditions and simplest alternative

Stop before the relevant action if its required authorization or input is missing: a frozen run manifest before measurement, or an approved FR-12 baseline reference capture before replay. OD-3 authorization is approved only within the scope recorded above. Also stop if a published checksum is missing/mismatched, a runtime hook or unapproved dependency is needed, or a provider call is needed. Record the blocker and preserve evidence already collected; do not silently substitute a URL, asset, session, toolchain, or budget.

The simplest safe alternative for any unavailable evidence is to retain it as incomplete. The available FR-12 baselines do not waive the sampling-method prerequisite or owner review, and they do not permit relaxing any latency threshold.

## Risks / Trade-offs

- [Risk] A source-built output may not match its published `SHA256SUMS` entry. -> Preserve the mismatch; do not alter the source pin or flags to manufacture a match.
- [Risk] A required metric or recorded-session replay may not be available without crossing the offline boundary. -> Mark the evidence incomplete and keep the gate pending; do not add a runtime hook or substitute a fixture.
- [Trade-off] The G1 budget includes projection and writeback beyond the engine process itself, so end-to-end results may be slower than upstream medians. -> This is intentional: the host turn path, not upstream-only latency, is the acceptance basis.

## Open Questions

These are the remaining run prerequisites; OD-3 itself is approved and must not be treated as pending:

1. Freeze sample count and warm-up in the run manifest before any measurement.
2. Use the supplied FR-12 baseline `fr12-narr-p1-06` for 1-PC and `fr12-narr-p4-06` for 4-PC.

## Owner Ruling Record

- Toolchain ruling: APPROVED (Overseer ruling `neq-w1-four-calls-20261130`, item 3(a)): Go 1.27.1, Go 1.23 module directive, standard library only, `CGO_ENABLED=0`, `-trimpath -buildvcs=false -ldflags "-s -w -buildid="`.
- Release download ruling: APPROVED (Overseer ruling `neq-w1-four-calls-20261130`, item 3(b)-(d)): git-fetch `https://github.com/MoonlightByte/firelight`; verify `v0.1.0` -> `e807382cac6d8686a664b5a53f4621ea4b9865ff`; download only the Go archive `https://go.dev/dl/go1.27.1.darwin-arm64.tar.gz` and Firelight `SHA256SUMS` at `https://github.com/MoonlightByte/firelight/releases/download/v0.1.0/SHA256SUMS`; no upstream binary is downloaded or executed. Verified `SHA256SUMS` asset: 1,161 bytes, SHA-256 `45ed9a2d94fb49074b0d45f1e5ef1de6c146a81650ab1ce3f8619c15174f0e52`. Matching entries: `firelight-darwin-arm64` -> `71a75520b9f33021a4a7a863ce80d8cd1177038f53ddac3b0d4861a876e49ea2`; `firelight-apply-darwin-arm64` -> `4525fa99e9eab247ca95c2eaff22bc84b5d5f1a66db6ace0d1b54c013730190f`; both local builds MATCH. Run manifest: `tmp/firelight-g1-offline-spike/g1-20261130-01/manifest.json`.
- G0 latency budget and measurement-method ratification: RATIFIED (Overseer ruling `neq-w1-four-calls-20261130`, item 3(e)): projection 20/60 ms, process call 50/150 ms, writeback/document 15/40 ms, total 100/250 ms (p50/p95), at most two engine calls per player turn outside combat; no retrospective relaxation. Sample count and warm-up: NOT FIXED BY RULING - to be frozen in the run manifest before measurement, then immutable.
- OD-3 main-checkout execution authorization: APPROVED (Overseer ruling neq-w1-203-204-od3-firelight-20261130, item 2, under the owner's standing instruction): the fable review recommends approval. Execute Firelight only offline from the project-local `tmp/` build verified against the published `SHA256SUMS` and pinned commit; no network during engine execution and no installed binary. Corpus and replay inputs SHALL be FR-12 baseline captures: `fr12-narr-p1-06` for 1-PC and `fr12-narr-p4-06` for 4-PC; both are now available. Proceed with FR-13 phase 3 on both party shapes within this scope. The G0 latency budget remains as ratified. Sample count and warm-up must be frozen in the run manifest before measurement; owner gate verdict and overview update remain owner-only tasks 4.2/4.3.
- Recorded-session sources: use `fr12-narr-p1-06` for 1-PC and `fr12-narr-p4-06` for 4-PC. Both supplied baselines are available; no substitute recording is permitted.

## Post-G1 evidence (rulings neq-w1-fr13-profile-decisions-20261202 and neq-w1-owner-resume-20261202)

- Frozen method: 200 samples + 20 warm-ups, nearest-rank. Engine `firelight-apply` darwin/arm64 SHA-256 `4525fa99e9eab247ca95c2eaff22bc84b5d5f1a66db6ace0d1b54c013730190f`. Budgets (p50/p95) remain projection 20/60 ms, process 50/150 ms, writeback 15/40 ms, total 100/250 ms; none relaxed. Verdict remains owner-only; G2 has not started.
- Writeback optimisation (PR #219, merged): `AtomicFileWriter.write_json` uses byte-identical single-pass JSON encoding. Official stress-10000 `writeback_document` p50/p95 30.09/33.22 ms; frozen-method re-measurement 7.81/16.60 ms (quiet window 2026-12-03 00:15-00:16 NZDT, peak 1-min load 2.29), within budget. 1-PC 0.85/1.20 and 4-PC 0.90/1.12 are within budget. Stress `process_call` remains 53.89/62.26 ms versus 50/150; this is engine-side.
- Stress profile (PR #217, merged): stress `process_call` p50 55.28 ms = request encode 1.77 + engine call 49.40 (pinned binary floor) + decode 4.13. Host-side request cache reached 54.26 ms, still a miss; no host change can pass the 50 ms p50 at 10,000 items.
- Checkpoint-mode evaluation: `scripts/firelight_g1_checkpoint_mode_eval.py`; local, gitignored evidence in `tmp/firelight-g1-offline-spike/g1-checkpoint-mode-fr13-quiet-20261203-01` and `-02`. Both runs used one deterministic journal action per turn, depths 0/10/50, and identical measurement for both modes. Run -01 peak 1-min load 3.23, start 1.31; run -02 start 2.21, peak 5.71 (load rose during run), below discard threshold 10.

| Mode / history depth | Stress-10000 process p50/p95 ms | Stress-10000 total p50/p95 ms | Result |
| --- | ---: | ---: | --- |
| checkpoint 0 | 47.7/52.8 | 55.9/62.9 (run -01 total 54.9/60.3) | PASS all four stage budgets |
| checkpoint 10 | 73.9/79.7 | 81.3/88.0 | FAIL process p50 |
| checkpoint 50 | 179.5/195.9 | 187.7/207.2 | FAIL process p50 and p95 |
| live_state 0 | 61.1/68.0 | 64.6/71.5 | FAIL process p50 only |
| live_state 10 | 61.3/66.6 | 65.0/70.2 | FAIL process p50 only |
| live_state 50 | 62.9/72.0 | 66.7/75.7 | FAIL process p50 only |

- 1-PC and 4-PC pass every stage budget in both modes at all depths; 13 of 18 configurations meet all four budgets, with the five failures all stress-10000. One-time checkpoint genesis cost is recorded in the report. Stress checkpoint size is about 1.49 MB (1,490,855 bytes at depth 0; 1,577,562 at depth 50).
- Stress engine-wall p50: checkpoint 38.9 ms (depth 0), 64.6 (10), 169.3 (50), about 2.6 ms per replayed action at 10,000 items; live_state is flat at 54.5-55.8 ms. Checkpoint mode meets the stress budget only with essentially no replayed history, so is not a standalone fix. Stress live_state misses process-call p50 by about 11 ms due to engine wall time (~54 ms). Both are engine-side upstream performance findings; no upstream contact or engine fork.
- Revision-numbering correctness comparison: the modes intentionally use different counters (`PROTOCOL.md`: world revision after call, every committed request advances it; `LIVE_STATE.md`: document revision counts requests changing the held document). On a 1-PC world, checkpoint response/receipt/event revisions advance 1,2,3,4 over actions 1-4; fresh-world live_state response/receipt/event revision is 1 each time while document revision advances 1,2,3,4. Checkpoint-minus-live_state offset is 0,0,1,2,3, not constant. Event IDs differ (`event:2:1` vs `event:1:1`), as do `receipt.request.expected_revision` (1 vs 0). For action 2, both emitted the same `JournalRecorded` event with same operation index, actor, and journal/place data.
- In the real runs, 1,467 of 2,133 compared pairs differed, only in receipt/revision fields (`raw_revision_mismatch_count` 1467). The evaluator normalizes only a verified-constant offset, retains these as MISMATCH, and reports equivalence FAIL. Since the offset depends on history, this comparison did not establish identical non-revision body fields for every pair; that was established only for the probed action. Checkpoint adoption must not assume receipt/event-ID equality across modes. A follow-up could compare checkpoint response revision to live_state document revision and compare event bodies after masking revision-derived fields. This limitation is superseded by item 5 below.
- Masked correctness comparison (ruling `neq-w1-224-225-merged-20261202`, item 1): measured in a real run during a quiet window on 2026-12-03 10:11-10:14 NZDT (start 1-min load 1.45; peak 1-min load 2.86). Local evidence is in `tmp/firelight-g1-offline-spike/g1-checkpoint-mode-fr13-masked-20261203-01` and was copied to `tmp/fr13-evidence/` in the main checkout. Engine `firelight-apply` darwin/arm64 SHA-256 is `4525fa99e9eab247ca95c2eaff22bc84b5d5f1a66db6ace0d1b54c013730190f`. The frozen method was 200 samples and 20 warm-ups. The tool ran with `--equivalence-only`, no timing stages, over 2,133 pairs: shapes party-1, party-4, and stress-10000; history depths 0/10/50; 50 prefix action pairs per shape; and 220 trial iterations per depth.
  - Literal masked comparison: only top-level `receipt` and `revision` keys were removed from both modes' responses, in addition to the evaluator's existing exclusion of the mode-specific returned `checkpoint`/`live_state` state payload keys. Every remaining field was canonical-JSON identical for all 2,133 pairs: PASS, 0 exceptions.
  - Structured receipt check: only revision-derived values were masked (`event.revision`, the revision inside event ID `event:<rev>:<n>`, `receipt.revision`, and `receipt.request.expected_revision`). Event kind, operation index, actor, request_id, and kind-specific bodies (before/after values) were identical for all pairs: PASS, 0 exceptions.
  - Revision relation: for every pair, checkpoint revision equaled prior accepted actions + 1; a fresh live_state call revision equaled 1; and live_state document revision equaled prior accepted actions + 1: PASS.
  - Conclusion: checkpoint mode and live_state produce identical answers and events except for the by-design revision numbering (world revision versus document revision). This removes item 4's earlier honest limit: body equality had previously been unproven for every pair. The G1/G2 sequencing verdict is unchanged and owner-only; G2 has not started.

## Closeout disposition (ruling neq-w1-fr12-14-closeout-20261205, 2026-12-05)

- FR-13: G1 is recorded as PASS for 1-PC and 4-PC in both `live_state` and `checkpoint` modes, and FAIL for the 10,000-item stress world: engine-side process-call p50 is about 54-61 ms against the unrelaxed 50 ms budget, with engine wall time about 54 ms. Writeback meets budget after #219 (30.09 -> 7.81 ms p50). Checkpoint mode is not a standalone fix: it meets the stress budget only at history depth 0. The masked comparison (#227) shows the modes equivalent across 2,133 pairs with 0 exceptions, apart from by-design revision numbering. G2 has not started; the large-world decision remains with the owner. No budget is relaxed.
