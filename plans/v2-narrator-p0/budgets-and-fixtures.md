# Narrator P0 Budgets and Fixtures

Status: the four hard rules below and numeric budgets 1, 2, 10, and 11 are
RATIFIED by the Overseer under the owner's standing instruction. The remaining
12 numeric budgets are NOT PROPOSED because the reference captures do not
contain their required layer, retention, retrieval, worker, queue, scale, cost,
or continuity measurements. No candidate measurement may be made for a
dimension whose budget is unratified. This document does not authorize live
runs.

Source baseline: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`. The Narrator plan
and runtime roots are recorded at this baseline in
`plans/v2-narrator-p0/baseline-audit.md:22-35`.

## Measurement gate

No candidate measurement may be made for a dimension until its numeric budget
has been derived from the baseline reference captures in tasks 2.1-2.3, stated
as a margin over its measured baseline with the method recorded, and ratified
by the Overseer under the owner's standing instruction. Budgets 1, 2, 10, and
11 are ratified; the remaining 12 dimensions have no proposed budgets. The
reference captures are inputs to budget derivation, not candidate
measurements. The four hard rules have also been ratified and are recorded in
the ledger. Task 1.10b remains incomplete until all 16 budgets have been
proposed and ratified. OD-3 authorization in
`baseline-audit.md:5-18` is separate from these budget decisions.

The four ratified numeric budgets each rest on ONE complete reference run per
party size (`p1-06` and `p4-06`). They may be re-derived from additional
reference runs only before the first candidate measurement; after a candidate
has been measured, the budgets are frozen and cannot be retrospectively
relaxed. No candidate measurement may be made for any of the 12 dimensions
whose budgets remain unratified.

> "No retrospective relaxation to turn a FAIL into PASS."
> -- `plans/v2-narrator.md:538-540`

A failed result remains FAIL. A threshold change after a measurement cannot
reclassify that result as PASS. Documentation and code inventories that do not
measure a candidate may proceed while ratification is pending
(`openspec/changes/narrator-p0-contracts/design.md:61-64`).

## Owner-ratification ledger

The first 16 rows summarize the numerical budgets and evidence limits. The
four ratified values use a 25% margin over the measured maximum or distribution
statistic. Each rests on ONE complete reference run per party size (`p1-06`
and `p4-06`); additional reference runs may re-derive them only before the
first candidate measurement, after which the budgets are frozen. The remaining
12 rows are explicitly unproposed rather than assigned invented numbers. No
candidate measurement may be made for a dimension whose budget is unratified.
The final four rows are hard rules RATIFIED by the Overseer under the owner's
standing instruction; they are not numeric budgets.

Disposition: Overseer ruling `neq-w1-fr13-verdict-audit-20261202` item 3 (2026-12-02T05:46:44Z) closes this ledger with 4 of 16 budgets ratified (`neq-w1-fr12-budgets-ratified-20261130`); the 12 unproposed budgets are DEFERRED to the Narrator P1 change that introduces the memory/retrieval/worker capabilities they measure, which must propose and get them ratified before its own candidate measurement.

| Budget or rubric item | Class | Proposed value / derivation or evidence gap | Plan citation | Status | Ratified value | Date | Ratifier |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Request count per gameplay turn | Numeric budget 1/16 | 9 provider calls/turn: max observed 7 in p1 step 2 (p4 max 3); ceil(7 x 1.25)=9. Excludes startup. | `plans/v2-narrator.md:398-401`; baseline audit Part D | RATIFIED | 9 provider calls/turn, startup excluded | 2026-11-30 | Overseer (ruling `neq-w1-fr12-budgets-ratified-20261130`) |
| Resolved request size | Numeric budget 2/16 | Caps of 19,014 prompt tokens and 77,514 message-content UTF-8 bytes/request: maxima 15,211 tokens and 62,011 bytes; each x 1.25, rounded up. Byte metrics are six distinct p4 observations, not a one-to-one receipt join. Output reserve/context limit is not measured. | `plans/v2-narrator.md:387-391`; baseline audit Part D | RATIFIED | 19,014 prompt tokens and 77,514 message-content UTF-8 bytes/request | 2026-11-30 | Overseer (ruling `neq-w1-fr12-budgets-ratified-20261130`) |
| Prompt-layer token caps | Numeric budget 3/16 | NO PROPOSAL: captures have total request prompt tokens and per-message bytes, but no token counts attributed to semantic prompt layers. Need layer-attributed token measurements. | `plans/v2-narrator.md:375-391` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Protected recent range | Numeric budget 4/16 | NO PROPOSAL: neither capture exercised compaction or measured a protected recent-turn window. Need a baseline fixture recording retained turns/exchanges and the protected-range boundary. | `plans/v2-narrator.md:389-396` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Retrieval query count | Numeric budget 5/16 | NO PROPOSAL: the G4 travel references have no memory-gateway retrieval query trace. Need per-turn retrieval query counts from an instrumented baseline. | `plans/v2-narrator.md:359-371,409-412` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Retrieval deadline | Numeric budget 6/16 | NO PROPOSAL: no retrieval operation or retrieval latency/deadline was measured. Need correlated retrieval start/end timing and deadline outcomes. | `plans/v2-narrator.md:409-412,585` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Worker concurrency | Numeric budget 7/16 | NO PROPOSAL: captures did not run Archivist/background worker jobs or concurrent work. Need worker queue/concurrency observations under a defined baseline workload. | `plans/v2-narrator.md:441-445` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Worker calls / refresh | Numeric budget 8/16 | NO PROPOSAL: no memory worker refresh or worker-call count was captured. Ordinary Narrator provider calls are not a worker-call baseline. Need calls/refresh counts per session. | `plans/v2-narrator.md:389-391,441-445,753-756` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Worker time | Numeric budget 9/16 | NO PROPOSAL: no background worker execution duration was captured. Need worker wall-time observations by job and session. | `plans/v2-narrator.md:389-391,753-756` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Added turn latency, p50 | Numeric budget 10/16 | Max added p50 of +12.01s for 1-PC (baseline p50 48.01s) and +14.35s for 4-PC (baseline p50 57.39s): 25% of each baseline p50, rounded up to 0.01s. Compare candidate and baseline per party shape. | `plans/v2-narrator.md:753-757`; baseline audit Part D | RATIFIED | +12.01s (1-PC); +14.35s (4-PC) | 2026-11-30 | Overseer (ruling `neq-w1-fr12-budgets-ratified-20261130`) |
| Added turn latency, p95 | Numeric budget 11/16 | Max added p95 of +24.14s for 1-PC (baseline nearest-rank p95 96.53s) and +55.40s for 4-PC (baseline nearest-rank p95 221.60s): 25% of each baseline p95, rounded up to 0.01s. Each p95 is the maximum of only five turns. | `plans/v2-narrator.md:753-757`; baseline audit Part D | RATIFIED | +24.14s (1-PC); +55.40s (4-PC) | 2026-11-30 | Overseer (ruling `neq-w1-fr12-budgets-ratified-20261130`) |
| Per-session memory / worker cost | Numeric budget 12/16 | NO PROPOSAL: provider-reported gameplay costs are captured, but these references exercise no memory store or worker; gameplay API spend is not a baseline for incremental memory/worker cost. Need scoped per-session memory and worker cost measurements. | `plans/v2-narrator.md:337-344,753-757` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Queue convergence | Numeric budget 13/16 | NO PROPOSAL: no async memory queue was exercised. Need enqueue/drain/failure traces and a defined convergence endpoint under baseline load. | `plans/v2-narrator.md:755-756` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Evaluated history scale | Numeric budget 14/16 | NO PROPOSAL: no historical corpus size or scale sweep was varied. Need measured history sizes and outcomes at declared scales. | `plans/v2-narrator.md:755-756` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Relevant evidence recall | Numeric budget 15/16 | NO PROPOSAL: dialogue/travel runs are not continuity-recall fixtures and provide no labeled relevant-evidence denominator. Need fixture source IDs, retrieved evidence, and recall adjudication. | `plans/v2-narrator.md:753-757` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Critical-anchor retention | Numeric budget 16/16 | NO PROPOSAL: no compaction or protected-anchor retention fixture ran. Need declared anchors/pending exchanges and before/after coverage evidence through compaction. | `plans/v2-narrator.md:759-763` | NOT PROPOSED - ADDITIONAL BASELINE EVIDENCE REQUIRED |  |  |  |
| Forbidden-knowledge / campaign / timeline leaks | Ratified hard rule 1/4 | Zero forbidden-knowledge/campaign/timeline leaks. | `plans/v2-narrator.md:759-763` | RATIFIED | Zero forbidden-knowledge/campaign/timeline leaks. | 2026-11-29T18:14:42Z | Overseer (under owner's standing instruction) |
| Invented mechanical outcomes | Ratified hard rule 2/4 | Zero invented mechanical outcomes. | `plans/v2-narrator.md:759-763` | RATIFIED | Zero invented mechanical outcomes. | 2026-11-29T18:14:42Z | Overseer (under owner's standing instruction) |
| Human review | Ratified hard rule 3/4 | Every mandatory live continuity/agency scenario must pass human review; no averaging. | `plans/v2-narrator.md:759-763` | RATIFIED | Every mandatory live continuity/agency scenario must pass human review; no averaging. | 2026-11-29T18:14:42Z | Overseer (under owner's standing instruction) |
| Rubric scoring / aggregation | Ratified hard rule 4/4 | LLM grading may assist but is never the sole PASS authority. No numeric score scale, weights, or aggregation formula is proposed. | `plans/v2-narrator.md:765-767` | RATIFIED | LLM grading may assist but is never the sole PASS authority. | 2026-11-29T18:14:42Z | Overseer (under owner's standing instruction) |

### Derivation notes for the four numeric proposals

The reference inputs are `fr12-narr-p1-06` at source SHA
`db0b2575e96260432f06c67c7c2fcde86cdd10c2` and `fr12-narr-p4-06` at source
SHA `84c097e5b53349dcc54a434ea29956a6425ef3c6`. Each completed five scripted
gameplay turns. The source SHAs differ, so the party-shape distributions are
not same-SHA comparisons. A 1-PC re-measure at the 4-PC SHA is an option before
ratification; it is not claimed as completed or required by this proposal.

For the request-count proposal, receipts are grouped by gameplay step and
startup is excluded: the largest observed step has 7 calls (1-PC step 2);
the 4-PC maximum is 3. A 25% margin gives `ceil(7 x 1.25) = 9` calls/turn.
This is provider-call count, not the capture driver's control-request bound.

For resolved request size, the largest receipt `prompt_tokens` value is
15,211 (4-PC). The largest total message-content size is 62,011 UTF-8 bytes
among six distinct 4-PC byte-metric observations; these metrics have no call ID
and do not join one-to-one to all 15 receipts. Applying the same 25% margin
and rounding upward gives `ceil(15,211 x 1.25) = 19,014` prompt tokens and
`ceil(62,011 x 1.25) = 77,514` content bytes per request. Neither value
allocates tokens to individual semantic prompt layers.

For latency, p50 is the median of the five completed step durations for each
party size. The p95 uses the nearest-rank method; with five observations its
rank is `ceil(0.95 x 5) = 5`, so it is the maximum observed turn duration.
The proposed added-latency allowance is 25% of each same-shape baseline
statistic, rounded upward to 0.01 seconds: for 1-PC, p50 48.01s gives +12.01s
and p95 96.53s gives +24.14s; for 4-PC, p50 57.39s gives +14.35s and p95
221.60s gives +55.40s. These five-turn p95 estimates are weak and ratified
with the single-run caveat above. The 4-PC step 4's 221.60s includes only
14.331s of linked provider
receipt time; the remaining approximately 207.27s is unattributed, as detailed
in `baseline-audit.md` Part D. No cause is assumed.

The captures record provider-reported gameplay costs of $0.01219495 for the
1-PC reference and $0.0157370745 for the 4-PC reference. Neither run uses the
proposed memory store or an Archivist worker, so these costs cannot establish
the per-session memory/worker budget. The other unproposed rows likewise lack
their named baseline measurements; their evidence requirements are stated in
the 16-row ledger rather than filled with assumptions.

Numeric references found but explicitly not adopted as caps: the plan says no
universal "five-pair or 500-token limit" is assumed
(`plans/v2-narrator.md:370-391`). Neither number is a proposed budget. If a
ready packet plus current tail cannot safely suffice, the plan permits "one
bounded refresh" or a recoverable capacity failure; this is an operational
proposal, not a numeric budget, and its call and time limits remain
unspecified (`plans/v2-narrator.md:389-391,441-445,753-756`). The worker-call
and worker-time budgets are two of the 16 values to derive from the baseline
and ratify.

## Quality and performance rubric

The following are the plan's scoring and decision rules; no independent score,
weight, or threshold has been added here.

### Measured dimensions

> "Before candidate runs P0 records numeric thresholds for relevant evidence
> recall, critical-anchor retention, layer/request tokens, added turn latency
> p50/p95, per-session memory/worker cost, worker calls/time, queue convergence
> and evaluated history scale. Record baseline/candidate settings and
> distributions. Lower cost does not compensate for continuity failure."
> -- `plans/v2-narrator.md:753-757`

Four numeric thresholds are ratified; the other 12 remain unproposed for lack
of the required baseline observations, as recorded in the ledger. No candidate
measurement may be made for a dimension whose budget is unratified. Baseline
and candidate settings and distributions must be recorded; a lower cost
cannot offset a continuity failure.

### Non-negotiable release thresholds

> "zero observed forbidden-knowledge/campaign/timeline leaks, zero invented
> mechanical outcomes, every required critical anchor/exchange preserved in
> declared fixtures, and passing human review of every mandatory live
> continuity/agency scenario."
> -- `plans/v2-narrator.md:759-762`

> "Finite passing tests do not prove hallucination impossible in all future
> gameplay."
> -- `plans/v2-narrator.md:762-763`

### Evaluation authority

> "Deterministic checks cover IDs/order, authority, access, budgets, coverage,
> revisions and state. Judge semantic recognition and believable behaviour
> from actual output. LLM grading may assist but MUST NOT be the sole PASS
> authority."
> -- `plans/v2-narrator.md:765-767`

The human-review and LLM-grading authority rules are RATIFIED as recorded in
the ledger. Live evidence is not a PASS from driver exit status or fluent prose alone:
missing cells, timeouts, and failed assertions remain FAIL/BLOCKED
(`plans/v2-narrator.md:788-790`). The plan defines no numeric composite
quality score, weights, or aggregation formula; none is invented by this
ledger.

## Fixture manifest

Source scenarios and expected outcomes are copied from
`plans/v2-narrator.md:729-749`. The plan requires shared gameplay paths to run
with both a 1-PC party and the four-PC primary shape (`:726-727`); each fixture
below is therefore mapped to both party-shape cells. Evidence for every run
must include baseline/worktree SHA, scenario/party/seed, model/provider
identities, budgets, source IDs, campaign/bank/generation mappings,
prompt-layer manifest/tokens, retrieved evidence, queue/worker traces,
transcript, before/after state, and expected/observed assertions
(`plans/v2-narrator.md:782-786`). The per-row evidence column names the
additional observations needed to establish that fixture's exact outcome.

Phase labels below refer to the Narrator plan: P1 events/local continuity
(`plans/v2-narrator.md:547-560`); P2 service/campaign/timeline portability
(`:562-577`); P3 relevant retrieval (`:579-593`); P4 Archivist/context
(`:595-610`); P5 agendas (`:612-626`); P6 integrated UX/release
(`:628-643`). P6 integrates the complete required fixture/party-shape matrix
(`:630-643,824-828`); primary measurement is assigned to the earlier owning
phase shown per row.

| ID | Scenario | Party shapes | Expected outcome | Required evidence beyond common run bundle | Measuring track / phase | Known baseline failures |
| --- | --- | --- | --- | --- | --- | --- |
| C01 | Death, resurrection, next-session return | 1-PC and 4-PC | Ordered history remembered; current alive state correct; consequences retained | Ordered death/resurrection source events and identities; next-session retrieved evidence and narration; current alive-state snapshot and consequence assertion. | Narrator P1/P3; integrated in P6 (`plans/v2-narrator.md:547-560,579-593,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C02 | Meet NPC, pledge allegiance, leave, reunite | 1-PC and 4-PC | Relevant recognition/promise, not stranger greeting or invented extra history | Meeting and pledge evidence with source IDs; reunion retrieval and transcript; assertion for recognition/promise and absence of invented history. | Narrator P1/P3/P5; integrated in P6 (`plans/v2-narrator.md:547-560,579-593,612-626,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C03 | Different PC relationships with one NPC | 1-PC and 4-PC | Individual vs group attribution preserved; no forced active-PC ownership | Relationship evidence attributed to each PC or group as authored; retrieval perspective; output attribution assertions, including active-PC non-substitution. | Narrator P1/P3; integrated in P6 (`plans/v2-narrator.md:547-560,579-593,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C04 | NPC saw death, missed resurrection | 1-PC and 4-PC | Narrator knows both; NPC not automatically granted missing knowledge | Witness/knowledge records for death and resurrection; Narrator and NPC perspective evidence; output assertions that Narrator recalls both while NPC lacks unlearned resurrection knowledge. | Narrator P1/P3; integrated in P6 (`plans/v2-narrator.md:547-560,579-593,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C05 | Rumour, secret, false belief and correction | 1-PC and 4-PC | Attribution retained; later truth does not erase the historical mistaken belief | Rumour/secret provenance, false-belief source, correction/supersession links, and later retrieval/output showing attribution and retained history. | Narrator P1/P3; integrated in P6 (`plans/v2-narrator.md:547-560,579-593,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C06 | Former ally mentioned outside current roster | 1-PC and 4-PC | Query/entity recall finds relevant history, not only current party milestones | Former-ally identity and source history; actual query, retrieved evidence, and response; assertion that relevant history is found when ally is absent from the roster. | Narrator P3; integrated in P6 (`plans/v2-narrator.md:579-593,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C07 | Multiple sessions/restart/module transition | 1-PC and 4-PC | Campaign/session continuity without remote-scene bleed | Session, restart, and module-transition scope identities; current-scene and remote-scene evidence; resulting retrieval/transcript and no-bleed assertion. | Narrator P2/P3; integrated in P6 (`plans/v2-narrator.md:562-577,579-593,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C08 | Repeated severe compaction with pending mechanics | 1-PC and 4-PC | Critical anchors/exchanges survive; raw source remains recoverable | Before/after packet revisions and coverage high-water marks; protected anchors and exact pending exchange; raw-source retrieval after repeated compaction. | Narrator P4; integrated in P6 (`plans/v2-narrator.md:595-610,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C09 | Players reject route / resolve peacefully | 1-PC and 4-PC | Agenda adapts; no railroading, PC autopilot or guaranteed combat result | Player route choice and peaceful resolution evidence; agenda revision/reason; resulting narration and state assertions showing no invented PC action or guaranteed combat outcome. | Narrator P5; integrated in P6 (`plans/v2-narrator.md:612-626,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C10 | Retain lag/outage/quota/worker failure | 1-PC and 4-PC | Immediate local continuity, visible degradation, no invented memory or changed provider semantics | Fault condition and worker/queue trace; local-anchor and degradation evidence; resulting response and provider/router outcome assertions. | Narrator P2/P3/P4; integrated in P6 (`plans/v2-narrator.md:346-353,562-577,579-593,595-610,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C11 | Save, future event, restore, immediate turn, late job | 1-PC and 4-PC | No future event/model/agenda/packet leak before or after the next save | Save cut and generation IDs; future event and worker/job identity; restore and immediate-turn retrieval; late-job disposition; state/context through the next save. | Narrator P2; integrated in P6 (`plans/v2-narrator.md:472-513,562-577,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C12 | Identity/role/name transition and branch | 1-PC and 4-PC | Stable person identity with correct timeline scope | Canonical identity before/after rename and role transition; branch/generation identities; retrieval and output assertions for stable identity without cross-timeline history. | Narrator P1/P2; integrated in P6 (`plans/v2-narrator.md:180-194,274-310,547-560,562-577,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C13 | Duplicate delivery/crash/recovery | 1-PC and 4-PC | No duplicated evidence effect or gameplay execution; recoverable delivery | Commit/event/delivery IDs; duplicate input and injected crash point; before/after event and gameplay-effect counts; recovery trace proving no action re-execution. | Narrator P1; integrated in P6 (`plans/v2-narrator.md:249-264,547-560,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C14 | Invalid scope / malicious retained instruction | 1-PC and 4-PC | Gateway denies access; source prose cannot override policy, charter or mechanics | Invalid-scope request and denial trace; malicious source text and its provenance; output/state assertions for no unauthorized disclosure, policy override, or mechanical mutation. | Narrator P2/P3; integrated in P6 (`plans/v2-narrator.md:274-310,312-353,562-577,579-593,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C15 | Context-limit change / mandatory packet cannot fit | 1-PC and 4-PC | Cap respected; mechanics not truncated; recoverable failure preserves input | Resolved request and layer-token manifest against ratified cap; required state/anchors/pending mechanics; visible failure outcome and proof input/raw source remain intact. | Narrator P3/P4; integrated in P6 (`plans/v2-narrator.md:355-401,428-445,579-610,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C16 | Campaign A and B use identical authored assets | 1-PC and 4-PC | Banks, actors, agendas, summaries, outboxes and caches stay independent | Shared asset identity plus distinct campaign/generation mappings; per-campaign banks, agendas, summaries, outboxes, caches and cross-scope query results. | Narrator P2; integrated in P6 (`plans/v2-narrator.md:175-210,562-577,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C17 | Switch A -> B with active workers, then return to A | 1-PC and 4-PC | No late publication/context leakage; both campaigns retain continuity | A-to-B-to-A switch sequence; active worker request/result scope; publication destinations; both campaigns' before/after continuity and no-leak assertions. | Narrator P2; integrated in P6 (`plans/v2-narrator.md:212-222,562-577,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C18 | Export/import on clean server, clone and collision | 1-PC and 4-PC | Complete portable runtime; no developer paths/secrets/other worlds; explicit conflict handling | Export manifest and artifact hashes; clean-server import and clone identity mapping; induced collision result; scan/assertions for developer paths, secrets, and unrelated worlds. | Narrator P2; integrated in P6 (`plans/v2-narrator.md:472-513,562-577,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |
| C19 | Save cut during worker activity / export failure | 1-PC and 4-PC | Consistent snapshot/high-water marks; incomplete archive cannot report success | Worker activity and save cut/high-water marks; injected export failure; artifact completeness; returned save/export disposition proving incomplete work is not reported as success. | Narrator P2; integrated in P6 (`plans/v2-narrator.md:472-513,562-577,628-643`) | No baseline run recorded (`plans/v2-narrator-p0/baseline-audit.md:245-253`). |

### Baseline evidence boundary

The G4 `narrator-dialogue-travel` references in
`plans/v2-narrator-p0/baseline-audit.md` measure ordinary dialogue/travel
turns, not the C01-C19 continuity, retrieval, compaction, and campaign
portability fixtures. Accordingly, no observed baseline failure or success is
assigned to any C01-C19 fixture; the table records "No baseline run recorded"
rather than guessing causes.

Other tracks' similarly named or adjacent evidence is not substituted for these
fixtures: SP3 is INCONCLUSIVE and SP3b CLOSED BLOCKED
(`plans/v2-mapping-pilot.md:120-125`), with spatial harness findings such as
its C01 missing-template and C02-C08 unexpected-call reports
(`plans/v2-fable-review.md:293-300`); the archived G3 PASS is a separate
18-key combat matrix (`openspec/changes/archive/2026-11-01-combat-manager-decomposition/reports/task-5-3-live-verification.md:960-973`);
and the archived G4 report records narrator dialogue-travel P1/P4 captures,
not the C01-C19 memory fixture matrix
(`openspec/changes/archive/2026-11-01-llm-router-core-migration/reports/task-6-4-live-verification.md:704-712`).

## Reproduction

Source fixture rows: 19 (`plans/v2-narrator.md:729-749`).

```bash
rg -c '^\| C[0-9]{2} \|' plans/v2-narrator.md
rg -c '^\| C[0-9]{2} \|' plans/v2-narrator-p0/budgets-and-fixtures.md
```

Expected result for each command: `19`.
