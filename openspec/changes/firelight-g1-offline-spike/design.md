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
