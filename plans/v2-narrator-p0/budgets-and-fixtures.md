# Narrator P0 Budgets and Fixtures

Status: proposed measurement contract; owner budget and rubric ratification is
pending. This document does not authorize candidate measurements or live runs.

Source baseline: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`. The Narrator plan
and runtime roots are recorded at this baseline in
`plans/v2-narrator-p0/baseline-audit.md:22-35`.

## Measurement gate

No candidate measurement may run until the owner has dated and ratified every
required numeric budget and the quality/performance rubric, as required by
`openspec/changes/narrator-p0-contracts/tasks.md:16` and
`plans/v2-narrator.md:387-391,538-540`. The ledger below intentionally leaves
the ratified value, date, and ratifier blank. OD-3 authorization recorded in
`baseline-audit.md:5-18` is not numeric budget or rubric ratification.

> "No retrospective relaxation to turn a FAIL into PASS."
> -- `plans/v2-narrator.md:538-540`

A failed result remains FAIL. A threshold change after a measurement cannot
reclassify that result as PASS. Documentation and code inventories that do not
measure a candidate may proceed while ratification is pending
(`openspec/changes/narrator-p0-contracts/design.md:61-64`).

## Owner-ratification ledger

`No numeric value specified` means the plan names a dimension or qualitative
constraint but supplies no numeric cap/target. These entries require an owner
decision; they are not defaults. Each row remains pending until its ratified
value, date, and ratifier are recorded.

| Budget or rubric item | Value as PROPOSED | Plan citation | Status | Ratified value | Date | Ratifier |
| --- | --- | --- | --- | --- | --- | --- |
| Request count per gameplay turn | No numeric request-count cap proposed. Normal calls, validation retries, transitions, arrivals, and re-engagement must use consistent continuity assembly. | `plans/v2-narrator.md:398-401` | PENDING OWNER RATIFICATION |  |  |  |
| Resolved request size | No numeric token cap proposed. Budget the actual resolved request including system/tool/schema overhead, output reserve, and safety margin; use a declared conservative configured limit when the provider limit is unavailable. | `plans/v2-narrator.md:387-391` | PENDING OWNER RATIFICATION |  |  |  |
| Prompt-layer token caps | No numeric cap proposed for the stable beginning, bounded middle, or fresh end. | `plans/v2-narrator.md:375-391` | PENDING OWNER RATIFICATION |  |  |  |
| Protected recent range | No pair, message, or token count proposed for the protected recent range. | `plans/v2-narrator.md:389-396` | PENDING OWNER RATIFICATION |  |  |  |
| Retrieval query count | Retrieval must use bounded query counts; no numeric count is proposed. | `plans/v2-narrator.md:359-371,409-412` | PENDING OWNER RATIFICATION |  |  |  |
| Retrieval deadline | Retrieval must have deadlines; no numeric duration is proposed. | `plans/v2-narrator.md:409-412,585` | PENDING OWNER RATIFICATION |  |  |  |
| Worker concurrency | Coalesce redundant jobs and cap concurrency/budget; no numeric concurrency limit is proposed. | `plans/v2-narrator.md:441-445` | PENDING OWNER RATIFICATION |  |  |  |
| Worker calls / refresh | Numeric worker-call limits must be ratified. If a ready packet plus current tail cannot safely suffice, the plan permits "one bounded refresh" or a recoverable capacity failure; its call and time limits are otherwise unspecified. | `plans/v2-narrator.md:389-391,441-445,753-756` | PENDING OWNER RATIFICATION |  |  |  |
| Worker time | Numeric worker time limits must be ratified; no duration is proposed. | `plans/v2-narrator.md:389-391,753-756` | PENDING OWNER RATIFICATION |  |  |  |
| Added turn latency, p50 | Record p50 and ratify its numeric threshold; no target is proposed. | `plans/v2-narrator.md:753-757` | PENDING OWNER RATIFICATION |  |  |  |
| Added turn latency, p95 | Record p95 and ratify its numeric threshold; no target is proposed. | `plans/v2-narrator.md:753-757` | PENDING OWNER RATIFICATION |  |  |  |
| Per-session memory / worker cost | Measure per-session cost and ratify its numeric threshold; no amount is proposed. Hindsight-internal usage is separate from NEQ `llm.call()` usage. | `plans/v2-narrator.md:337-344,753-757` | PENDING OWNER RATIFICATION |  |  |  |
| Queue convergence | Queue convergence is a required measured dimension; no numeric target or deadline is proposed. | `plans/v2-narrator.md:755-756` | PENDING OWNER RATIFICATION |  |  |  |
| Evaluated history scale | History scale is a required measured dimension; no numeric workload/size is proposed. | `plans/v2-narrator.md:755-756` | PENDING OWNER RATIFICATION |  |  |  |
| Relevant evidence recall | A numeric threshold must be declared before candidate runs; no percentage or other score is proposed. | `plans/v2-narrator.md:753-757` | PENDING OWNER RATIFICATION |  |  |  |
| Critical-anchor retention | The plan's hard requirement is every required critical anchor/exchange preserved in declared fixtures; no aggregate numeric score is proposed. | `plans/v2-narrator.md:759-763` | PENDING OWNER RATIFICATION |  |  |  |
| Forbidden-knowledge / campaign / timeline leaks | Proposed hard threshold: zero observed leaks. | `plans/v2-narrator.md:759-763` | PENDING OWNER RATIFICATION |  |  |  |
| Invented mechanical outcomes | Proposed hard threshold: zero invented outcomes. | `plans/v2-narrator.md:759-763` | PENDING OWNER RATIFICATION |  |  |  |
| Human review | Every mandatory live continuity/agency scenario must pass human review; no averaging or partial-pass rule is proposed. | `plans/v2-narrator.md:759-763` | PENDING OWNER RATIFICATION |  |  |  |
| Rubric scoring / aggregation | No numeric score scale, weights, aggregation formula, or LLM-grader threshold is proposed. LLM grading may assist but cannot be the sole PASS authority. | `plans/v2-narrator.md:765-767` | PENDING OWNER RATIFICATION |  |  |  |

Numeric references found but explicitly not adopted as caps: the plan says no
universal "five-pair or 500-token limit" is assumed
(`plans/v2-narrator.md:370-391`). Neither number is a proposed budget. The
single "one bounded refresh" above is the only explicit positive call-count
proposal located in the request/context/retrieval/worker budget passages; it is
an alternative to capacity failure and remains subject to the pending
worker-call/time ratification.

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

All numeric thresholds above remain pending in the ledger. Baseline and
candidate settings and distributions must be recorded; a lower cost cannot
offset a continuity failure.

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

Live evidence is not a PASS from driver exit status or fluent prose alone:
missing cells, timeouts, and failed assertions remain FAIL/BLOCKED
(`plans/v2-narrator.md:788-790`). The plan defines no numeric composite
quality score; rubric disposition is pending owner ratification.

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

The Narrator P0 audit states that it produced no reference prompt, transcript,
provider/model identity, usage, latency, or cost capture, and that candidate
measurement remains gated (`plans/v2-narrator-p0/baseline-audit.md:245-253`).
Accordingly, no observed baseline failure is assigned to any C01-C19 fixture;
the table records "No baseline run recorded" rather than guessing causes.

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
