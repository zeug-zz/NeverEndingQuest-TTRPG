# Design

## Context

See `proposal.md` for motivation. This began as proposal-stage planning. The Overseer recorded rulings for the toolchain, source/checksum procedure, and G0 latency budget on 2026-11-30 (see the Owner Ruling Record). Those rulings authorize only the isolated Go toolchain download, pinned source fetch, and checksum-comparison build described below. OD-3 authorization for the eventual G1 run in the main checkout remains open: this work does not execute either Firelight binary, prepare the G1 corpus, or collect measurements.

ADR-0033 keeps Python as host and canonical store, pins Firelight Engine v0.1.0 at commit `e807382cac6d8686a664b5a53f4621ea4b9865ff`, and requires reproducible builds from the pin. G1 is explicitly confined to `scripts/` and `tmp/`, with no runtime hook. The G0 corpus is seeded 1-PC and four-PC Capture Arena copies, a synthetic 10,000-item world, and one recorded session's inventory/resource changes. No recorded-session path or identifier is named by the repository planning documents; it remains `UNKNOWN`.

The current repository already has a pending Firelight G1 row in `plans/v2-narrative-overview.md` s10.3. The row and any verdict remain overview-owner work; this change does not edit that document.

## Goals / Non-Goals

**Goals:**

- Make all owner decisions explicit and block execution until each is recorded.
- Define an isolated, checksum-first, offline evidence run that can answer the G0 gaps without modifying the runtime.
- Evaluate latency only against a budget frozen before measurement and leave any miss visible.

**Non-Goals:**

- Downloading or executing Firelight, making measurements, implementing a bridge, or adding a runtime hook.
- Changing Firelight authority, canonical state, published modules, campaign data, dependency files, `AGENTS.md`, plans, ADRs, or the overview.
- Using an installed campaign, provider calls, or an unapproved package/dependency.

## Decisions

### 1. Keep execution within the recorded owner rulings

No action exceeds its recorded ruling. Rulings 1-3 below are recorded; the separate OD-3 main-checkout execution ruling remains pending. The narrow source/build verification below is authorized, but Firelight binary execution, corpus preparation, replay, and measurement remain blocked.

| Ruling | Approved value and basis | Ruling status and remaining inputs |
| --- | --- | --- |
| Toolchain | Go module directive `go 1.23`; compiler/toolchain and bundled `go` build driver `go1.27.1`; standard library only. Use the ADR-0033 reproducible flags: `CGO_ENABLED=0`, `-trimpath -buildvcs=false -ldflags "-s -w -buildid="`. | Approved by ruling `neq-w1-four-calls-20261130`, item 3(a). |
| Source and published checksums | Fetch `https://github.com/MoonlightByte/firelight` by git; verify tag `v0.1.0` resolves to `e807382cac6d8686a664b5a53f4621ea4b9865ff`. Download only the v0.1.0 `SHA256SUMS` asset at `https://github.com/MoonlightByte/firelight/releases/download/v0.1.0/SHA256SUMS` for comparison with locally built outputs. Do not download or execute an upstream Firelight binary. | Approved by ruling `neq-w1-four-calls-20261130`, item 3(b)-(c). The SHA256SUMS asset and exact matching output entries are recorded in the run manifest. |
| Go toolchain archive | Download only `https://go.dev/dl/go1.27.1.darwin-arm64.tar.gz`, size 68,100,347 bytes, published SHA-256 `ee215d57e0ec269c60cc9ceca68e6bda321ba9ee5afe24f4b0988703c2d87d12`; verify before extraction to the run-local toolchain directory. | Approved by ruling `neq-w1-four-calls-20261130`, item 3(c)-(d); no system install or PATH change. |
| Latency budget and method | Ratified G0 limits are projection 20/60 ms, process call 50/150 ms, writeback/document 15/40 ms, and total 100/250 ms (p50/p95); at most two engine calls per player turn outside combat. No retrospective relaxation. | Approved by ruling `neq-w1-four-calls-20261130`, item 3(e). Sample count and warm-up are NOT FIXED BY RULING - to be frozen in the run manifest before measurement, then immutable. |

OD-3 asks whether G1 may run in the main checkout. Ruling item 3 does not decide this; the Overseer must record that authorization before any Firelight binary execution, G1 corpus work, replay, or measurement.

The ruling authorizes source-by-git-fetch and a locally built output comparison, not a Firelight release binary or archive download. Do not infer or download any other asset. If the pinned tag, Go archive hash, SHA256SUMS asset digest, or matching built-output entry fails verification, stop and report the mismatch.

### 2. Isolate and verify authorized build inputs before extraction or build

Create a new, empty per-run directory under `tmp/firelight-g1-offline-spike/<run-id>/`. Download the Go toolchain archive into that run directory and verify it against the published Go checksum before extraction. Download only the approved Firelight `SHA256SUMS` asset into `release/` and compare its SHA-256 with the release metadata digest; the file is used to verify local build outputs, not to execute a release asset.

After the Go archive checksum passes, extract only into a separate empty `toolchain/` directory in the run tree. Fetch Firelight source into the disposable `source/` directory, verify the tag commit before checkout/build, and use no external modules or dependencies. Build from the pinned source, not an upstream NEQ-bundled or release binary. Record command argv, source pin, toolchain identity, flags, build output names, platform, and output checksums. Compare the locally built `firelight` and `firelight-apply` outputs with their matching `SHA256SUMS` entries; a mismatch is evidence, not a reason to alter flags or the pin. Do not execute either output under this authorization.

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

For every measured call, use wall-clock timing around each stage and around the complete call from projection start through canonical writeback and document write. The process-call interval includes spawn, encoding, engine execution, and decoding. Compute p50 and p95 from the per-call samples for each stage and total; report sample count and environment, and do not derive total p50/p95 by adding stage percentiles. Use disposable fixture copies for writeback measurements. Sample count and warm-up are NOT FIXED BY RULING - to be frozen in the run manifest before measurement, then immutable. No measurement occurs in this run. Do not measure until OD-3 authorization and a run manifest with the sampling method are recorded. If measuring a stage would require a runtime hook or touching an installed campaign, stop and report the stage as unavailable; the gate stays incomplete.

Record world-source size as the exact UTF-8 byte length of the projected source, together with the corresponding party/item shape. Measure 1-PC and four-PC seeded worlds and the 10,000-item stress world. The repository gives no numeric source-size acceptance limit, so size is reported as evidence, not treated as a separate pass threshold. Apply the owner-ratified latency limits to each required world shape, including the stress case.

### 4. Use only disposable seeded worlds and a named replay source

Create independent seeded Capture Arena copies for 1-PC and four-PC parties beneath the run's `tmp/` directory. Preserve the source/seed identity, party shape, item counts, and hashes in the run report. Generate the 10,000-item stress world as a disposable fixture. Any route durations needed by the fixture are added to that copy only, as described in the G0 design; do not edit published module data.

The approved recorded-session source is the FR-12 baseline reference captures once they exist. Until then set replay to `BLOCKED`; do not invent a recording or substitute another source. If no approved source is available when replay is due, leave replay incomplete and do not claim the G1 gate passed.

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

Stop before the relevant action if its required authorization is missing: OD-3 authorization before binary execution, corpus preparation, replay, or measurement; a frozen run manifest before measurement; or an available FR-12 baseline reference capture before replay. Also stop if a published checksum is missing/mismatched, a runtime hook or unapproved dependency is needed, or a provider call is needed. Record the blocker and preserve evidence already collected; do not silently substitute a URL, asset, session, toolchain, or budget.

The simplest alternative is to stop after the checksum-verified source build and leave G1 as documentation-only until OD-3 and the FR-12 replay source are available. It is safer but does not satisfy FR-13's latency and replay evidence requirements; no later G1 evidence is claimed here.

## Risks / Trade-offs

- [Risk] A source-built output may not match its published `SHA256SUMS` entry. -> Preserve the mismatch; do not alter the source pin or flags to manufacture a match.
- [Risk] A required metric or recorded-session replay may not be available without crossing the offline boundary. -> Mark the evidence incomplete and keep the gate pending; do not add a runtime hook or substitute a fixture.
- [Trade-off] The G1 budget includes projection and writeback beyond the engine process itself, so end-to-end results may be slower than upstream medians. -> This is intentional: the host turn path, not upstream-only latency, is the acceptance basis.

## Open Questions

These are the explicit owner rulings required by FR-13/OD-3, not decisions to resolve during execution:

1. Confirm OD-3 authorization for the eventual G1 run in the main checkout.
2. Freeze sample count and warm-up in the run manifest before any measurement.
3. Use the FR-12 baseline reference captures as the replay source once they exist; until then replay remains blocked.

## Owner Ruling Record

- Toolchain ruling: APPROVED (Overseer ruling `neq-w1-four-calls-20261130`, item 3(a)): Go 1.27.1, Go 1.23 module directive, standard library only, `CGO_ENABLED=0`, `-trimpath -buildvcs=false -ldflags "-s -w -buildid="`.
- Release download ruling: APPROVED (Overseer ruling `neq-w1-four-calls-20261130`, item 3(b)-(d)): git-fetch `https://github.com/MoonlightByte/firelight`; verify `v0.1.0` -> `e807382cac6d8686a664b5a53f4621ea4b9865ff`; download only the Go archive `https://go.dev/dl/go1.27.1.darwin-arm64.tar.gz` and Firelight `SHA256SUMS` at `https://github.com/MoonlightByte/firelight/releases/download/v0.1.0/SHA256SUMS`; no upstream binary is downloaded or executed. Verified `SHA256SUMS` asset: 1,161 bytes, SHA-256 `45ed9a2d94fb49074b0d45f1e5ef1de6c146a81650ab1ce3f8619c15174f0e52`. Matching entries: `firelight-darwin-arm64` -> `71a75520b9f33021a4a7a863ce80d8cd1177038f53ddac3b0d4861a876e49ea2`; `firelight-apply-darwin-arm64` -> `4525fa99e9eab247ca95c2eaff22bc84b5d5f1a66db6ace0d1b54c013730190f`; both local builds MATCH. Run manifest: `tmp/firelight-g1-offline-spike/g1-20261130-01/manifest.json`.
- G0 latency budget and measurement-method ratification: RATIFIED (Overseer ruling `neq-w1-four-calls-20261130`, item 3(e)): projection 20/60 ms, process call 50/150 ms, writeback/document 15/40 ms, total 100/250 ms (p50/p95), at most two engine calls per player turn outside combat; no retrospective relaxation. Sample count and warm-up: NOT FIXED BY RULING - to be frozen in the run manifest before measurement, then immutable.
- OD-3 main-checkout execution authorization: PENDING. Ruling item 3 does not explicitly authorize the eventual G1 run in the main checkout; leave task 1.4 unchecked and ask the Overseer to rule before any Firelight binary execution, corpus preparation, replay, or measurement.
- Recorded-session source: use the FR-12 baseline reference captures once they exist; until then this item remains BLOCKED and no recording is invented.
