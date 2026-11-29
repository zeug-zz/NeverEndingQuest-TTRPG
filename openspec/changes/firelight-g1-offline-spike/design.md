# Design

## Context

See `proposal.md` for motivation. This is proposal-stage planning only: the Overseer/owner must rule on the toolchain, exact release download, and latency budget before any download, build, engine execution, or measurement.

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

### 1. Keep this at the proposal/owner-ruling gate

No download or execution starts until all three rulings below are recorded. The proposed values are not approvals.

| Ruling | Proposal and basis | Unknowns requiring an explicit owner answer |
| --- | --- | --- |
| Toolchain | Go module directive `go 1.23`; compiler/toolchain and bundled `go` build driver `go1.27.1`; standard library only. Use the ADR-0033 reproducible flags: `CGO_ENABLED=0`, `-trimpath -buildvcs=false -ldflags "-s -w -buildid="`. ADR-0033 pins `go1.27.1`; `plans/v2-firelight.md` records the module directive and standard-library-only basis. No separate build tool is proposed. | Owner must approve this compiler/build-driver pairing and flags before use. |
| Exact release download | Known identity: Firelight Engine tag `v0.1.0`, pinned commit `e807382cac6d8686a664b5a53f4621ea4b9865ff`; checksum source: the published release `SHA256SUMS`. The G0 record notes a prior `gh release download v0.1.0` checksum match. | Exact download URL: `UNKNOWN`. Source/archive type: `UNKNOWN`. Source/archive asset name: `UNKNOWN`. `SHA256SUMS` asset URL/name and which entries cover the approved download: `UNKNOWN`. The repository identifies `github.com/MoonlightByte/firelight` but does not specify an exact release URL or asset name. |
| Latency budget and method | Ratify or amend the G0 proposal before collecting any candidate measurements. Preserve the approved values and method in the evidence report. | Trial count and warm-up procedure are not specified in the repository plans; record them as `UNKNOWN` until the owner sets them as part of the pre-measurement method. |

OD-3 also asks whether G1 may run in the main checkout. This proposal grants no such authorization; the owner must confirm that execution location before the later spike can run.

The owner ruling must identify the exact download URL, version/tag, archive/source and asset names, and the checksum file/source. Do not infer release URL patterns or asset names. If the approved archive has no matching published checksum entry, stop and request a ruling; do not substitute a locally computed checksum or a different artifact.

### 2. Isolate and verify the approved release before extraction or execution

After all rulings, place only the owner-approved release artifact(s) and published `SHA256SUMS` in a new, empty per-run directory under `tmp/firelight-g1-offline-spike/<run-id>/release/`. Verify each approved artifact against its exact published checksum entry before extracting the archive or running any archive content. A proposed local verification command on macOS is `shasum -a 256 -c SHA256SUMS`, executed from the directory containing the exact named assets; the owner must ensure the approved checksum file format and asset names support that command. A missing entry, mismatch, ambiguous file name, or verification error blocks extraction and execution.

Once verified, extract only into a separate empty directory within that run's `tmp/` tree. Build from the pinned source, not from an upstream NEQ-bundled binary. Record the source pin, toolchain identity, flags, build output name (`firelight-apply` per ADR-0033), platform, and output checksum. Compare build outputs against the published checksums for the supported published platforms; a mismatch is evidence of a failed reproducibility check, not a reason to alter flags or the pin.

The ADR-0033 host support list is `darwin-arm64` and `linux-amd64`; it says Windows hosting is out of scope even though a Windows binary is published. Record the actual measurement host/platform. Do not claim a platform result that was not built and verified.

### 3. Ratify and measure the G0 latency budget as written

The proposed G0 limits and component budgets are:

| Stage | Proposed p50 | Proposed p95 |
| --- | ---: | ---: |
| World projection (cached per campaign revision) | 20 ms | 60 ms |
| Process call (spawn, encode, engine, decode) | 50 ms | 150 ms |
| Canonical writeback and document write | 15 ms | 40 ms |
| Total per engine call | 100 ms | 250 ms |

Outside combat, the proposal allows at most two engine calls per player turn (the proposal plus one corrected proposal after refusal). These are proposals from `plans/v2-firelight-g0/design.md` s7, not effective acceptance thresholds until owner ratification. The Narrator rule applies: a miss cannot be turned into a pass by retrospective budget relaxation.

For every measured call, use wall-clock timing around each stage and around the complete call from projection start through canonical writeback and document write. The process-call interval includes spawn, encoding, engine execution, and decoding. Compute p50 and p95 from the per-call samples for each stage and total; report sample count and environment, and do not derive total p50/p95 by adding stage percentiles. Use disposable fixture copies for writeback measurements. If measuring a stage would require a runtime hook or touching an installed campaign, stop and report the stage as unavailable; the gate stays incomplete.

Record world-source size as the exact UTF-8 byte length of the projected source, together with the corresponding party/item shape. Measure 1-PC and four-PC seeded worlds and the 10,000-item stress world. The repository gives no numeric source-size acceptance limit, so size is reported as evidence, not treated as a separate pass threshold. Apply the owner-ratified latency limits to each required world shape, including the stress case.

### 4. Use only disposable seeded worlds and a named replay source

Create independent seeded Capture Arena copies for 1-PC and four-PC parties beneath the run's `tmp/` directory. Preserve the source/seed identity, party shape, item counts, and hashes in the run report. Generate the 10,000-item stress world as a disposable fixture. Any route durations needed by the fixture are added to that copy only, as described in the G0 design; do not edit published module data.

The repository says to replay one recorded session but does not name a recording. Set the source field to `UNKNOWN` until the owner supplies and approves an exact repository path or recording identifier. Do not create a synthetic substitute. If no approved source is available, mark replay incomplete and do not claim the G1 gate passed.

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

Stop before the relevant action if any of these occurs: the three rulings are incomplete; the approved artifact lacks a verifiable published checksum; the recorded-session source remains unknown when replay is due; a runtime hook is needed; an unapproved package/dependency is needed; or any provider call is needed. Record the blocker and preserve evidence already collected; do not silently substitute a URL, asset, session, toolchain, or budget.

The simplest alternative is to leave G1 as documentation-only and not run a spike. It is safer but does not satisfy FR-13's latency and replay evidence requirements, so this change plans the offline spike while keeping it blocked pending owner rulings.

## Risks / Trade-offs

- [Risk] The exact release archive or its checksum entry may not be identified in the ruling. -> Do not download or execute; require the owner to name an artifact covered by the published `SHA256SUMS`.
- [Risk] A required metric or recorded-session replay may not be available without crossing the offline boundary. -> Mark the evidence incomplete and keep the gate pending; do not add a runtime hook or substitute a fixture.
- [Trade-off] The G1 budget includes projection and writeback beyond the engine process itself, so end-to-end results may be slower than upstream medians. -> This is intentional: the host turn path, not upstream-only latency, is the acceptance basis.

## Open Questions

These are the explicit owner rulings required by FR-13/OD-3, not decisions to resolve during execution:

1. Approve or amend the Go toolchain/build-driver proposal and flags.
2. Name and approve the exact release URL, tag, archive/source asset names, and published checksum entry/source.
3. Ratify or amend the G0 stage and total latency budgets, calls-per-turn cap, and measurement sampling method before measurement.
4. Supply or approve the recorded-session source; until then it remains `UNKNOWN`.
5. Confirm OD-3 authorization for the eventual G1 run in the main checkout.

## Owner Ruling Record

- Toolchain ruling: PENDING
- Release download ruling: PENDING
- G0 latency budget and measurement-method ratification: PENDING
- OD-3 main-checkout execution authorization: PENDING
- Recorded-session source: UNKNOWN
