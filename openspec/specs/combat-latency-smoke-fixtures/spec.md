# combat-latency-smoke-fixtures Specification

## Purpose
Define fixed, repeatable smoke fixtures for the Phase 0 combat latency baseline.
The fixtures exercise both the multi-PC product path and the 1-PC party path
without changing production combat rules or provider behavior.

## Requirements

### Requirement: The MP fixture SHALL be fixed at four PCs, three rounds, and one enemy batch

The multi-PC latency fixture SHALL use four player characters, execute three
combat rounds, and include one enemy batch. Its actor roster, round count,
phase sequence, and command sequence SHALL be fixed and documented in the
fixture contract.

#### Scenario: MP baseline fixture runs

- **WHEN** the MP fixture is executed with tracing enabled
- **THEN** it SHALL exercise four PC action windows across three rounds
- **AND** it SHALL exercise one enemy-batch window
- **AND** it SHALL emit trace data sufficient to report stages, provider sites,
  compression, file operations, fast-path outcomes, and decisions

### Requirement: The MP fixture SHALL exercise TABLETOP MODE compliance boundaries

The MP fixture SHALL cover the existing initiative/phase gate, roster
integrity, legal PC actor handling, enemy-batch processing, and turn/round
boundaries relevant to latency measurement. The fixture SHALL not introduce
new mechanics or bypass existing combat guards.

#### Scenario: MP compliance remains intact

- **WHEN** the MP fixture completes
- **THEN** initiative and phase markers SHALL remain coherent
- **AND** all four PCs SHALL remain represented without duplicate roster entries
- **AND** the enemy batch SHALL use the existing combat path

### Requirement: The 1-PC party fixture SHALL be fixed at one combat round

The 1-PC party latency fixture SHALL execute one combat round through the
minimum-party tabletop path (ADR-0032). It SHALL be independent of the MP-only
roster setup and SHALL exercise the same observational trace gate.

#### Scenario: 1-PC party baseline fixture runs

- **WHEN** the 1-PC party fixture is executed with tracing enabled
- **THEN** it SHALL complete one combat round
- **AND** it SHALL emit reportable stage and provider-site trace data
- **AND** it SHALL preserve 1-PC party behavior and state authority

### Requirement: Fixtures SHALL support disabled-path verification

Each fixture SHALL be runnable with tracing disabled. The disabled run SHALL
perform zero trace writes and SHALL use the same combat actions and prompts as
the enabled run.

#### Scenario: Disabled fixture run

- **WHEN** either fixed fixture runs with the default trace gate OFF
- **THEN** no trace file SHALL be created or appended
- **AND** the combat result and provider-call behavior SHALL remain unchanged

### Requirement: Fixture failures SHALL identify the failed boundary

Fixture tests SHALL fail with bounded diagnostics that identify the fixture,
round or stage, and violated invariant. Fixture failure handling SHALL NOT add
provider calls or mutate production game state for reporting purposes.

#### Scenario: Fixture invariant fails

- **WHEN** a fixed fixture does not reach its required round, batch, or mode
- **THEN** the verification output SHALL identify the failed fixture contract
- **AND** the report path SHALL remain provider-free

### Requirement: Reusable Scripted Capture Ensemble

The change SHALL provide a reusable scripted capture ensemble for the live
baseline: a lean sandbox copy under `tmp/`, a dedicated `Capture_Arena` capture
module, and scripted capture scenarios (socket-driven driver primary;
`playwright-cli` documented as the browser alternative) that capture 4-PC and
1-PC traces and tear down cleanly. The ensemble SHALL be test tooling and SHALL
NOT change product runtime behavior. It SHALL also expose the G5R selector by
reusing the existing P1/P4 action scripts unchanged and run three distinct
captures per party shape beneath `tmp/router-rollout/g5r/<run-id>/`.

#### Scenario: Sandbox isolation

- **WHEN** the ensemble prepares or runs a capture
- **THEN** the installed tree SHALL remain unchanged
- **AND** all sandbox runtime state SHALL live under `tmp/`

#### Scenario: Capture module role

- **WHEN** a capture scenario needs an arena with walkable locations, combat
  hostiles, and NPC or feature objects
- **THEN** it SHALL use the dedicated `Capture_Arena` module
- **AND** no gameplay state from another installed module SHALL be required

#### Scenario: Scripted 4-PC and 1-PC captures

- **WHEN** the 4-PC and 1-PC scenarios are executed through scripted capture
  scenarios (socket-driven driver primary; `playwright-cli` documented as the
  browser alternative)
- **THEN** each scenario SHALL produce a trace usable by
  `scripts/combat_latency_report.py`

#### Scenario: G5R reuses fixed scenario scripts

- **WHEN** an operator selects G5R for either party shape
- **THEN** the ensemble SHALL use the existing P1/P4 action script and fixture
  identity without modifying its scripted actions
- **AND** it SHALL preserve three unique run IDs and the required per-run
  evidence under the G5R evidence root

#### Scenario: Trace capture and teardown

- **WHEN** a capture completes or fails
- **THEN** the trace SHALL be preserved to a local path under `tmp/`
- **AND** the ensemble SHALL stop the sandbox server and restore sandbox state

#### Scenario: Documented reuse

- **WHEN** a future narration or other gameplay capture is needed
- **THEN** the documented skill and checklist SHALL provide the start/stop
  commands, selectors, and extension points to run it without new test
  infrastructure

### Requirement: G5A SHALL use separate named ally-controller scenarios

The capture ensemble SHALL add distinct `g5a-ally-p1` and `g5a-ally-p4` scenarios in the isolated Capture_Arena module, each with at least one active allied NPC.

#### Scenario: The 1-PC G5A scenario runs
- **WHEN** the primary selects `g5a-ally-p1`
- **THEN** the fixture SHALL use a 1-PC party and at least one active allied NPC
- **AND** the scripted play SHALL include a valid `/cmd` directive that is honored in the ally's next plan
- **AND** the play SHALL include an observed legal authored `take_cover` choice under the existing Python cover contract

#### Scenario: The 4-PC G5A scenario runs
- **WHEN** the primary selects `g5a-ally-p4`
- **THEN** the fixture SHALL use a 4-PC party and at least one active allied NPC
- **AND** the scripted play SHALL include a valid `/cmd` directive that is honored in the ally's next plan
- **AND** the play SHALL include an observed legal authored `take_cover` choice under the existing Python cover contract

### Requirement: G5A captures SHALL prove ally-batch legality and call bounds

G5A SHALL report each accepted ally batch independently from hostile enemy batches and background requests, and SHALL fail closed on missing or ambiguous required observations.

#### Scenario: Ally batches meet their call and legality bounds
- **WHEN** an ally batch is evaluated in a G5A run
- **THEN** it SHALL have at most two synchronous provider calls for its plan and narration
- **AND** every applied ally choice SHALL be legal under the issued Python menu
- **AND** background prefetch requests SHALL be counted separately and SHALL NOT exceed two per ally batch

#### Scenario: G5A observes directive and current defensive behavior per party shape
- **WHEN** the three P1 runs or three P4 runs are aggregated
- **THEN** each party-shape aggregate SHALL contain at least one observed honored `/cmd` directive and one legal authored `take_cover` ally choice
- **AND** missing required observations SHALL be reported as BLOCKED rather than zero-filled or passed

#### Scenario: Allies never flee or surrender through the model path
- **WHEN** the six G5A runs are evaluated
- **THEN** no ally menu or applied model choice SHALL contain flee or surrender
- **AND** any observed ally flee or surrender SHALL fail the gate

### Requirement: G5A scripted combat damage SHALL be legal for its declared weapons

Every scripted damage input in the G5A scenarios SHALL be a legal 5th-edition non-critical damage value for the acting character's declared weapon.

#### Scenario: Scripted damage is checked against authored weapons
- **WHEN** the G5A fixture or report validates scripted `/dmg` inputs
- **THEN** each value SHALL fall within the legal damage range of that actor's declared weapon
- **AND** the check SHALL use the fixture's authored weapon data rather than a guessed damage range

### Requirement: G5A evidence SHALL be isolated and primary-owned

The primary orchestrator SHALL run three independent P1 and three independent P4 G5A captures on one source revision and preserve each run under `tmp/router-rollout/g5a/<run-id>/`.

#### Scenario: A primary G5A live run is captured
- **WHEN** a required G5A live run is authorized after provider-free verification
- **THEN** it SHALL use a real sandbox copy under `tmp/combat_capture/`, port 8360, and `NEQ_OPEN_BROWSER=0`
- **AND** its evidence SHALL record scenario, party, seed, source revision, model/provider identity, expected and observed checks, and artifact paths

#### Scenario: The primary reviews all six runs
- **WHEN** all six required G5A run bundles are available
- **THEN** the primary SHALL assign PASS, FAIL, or BLOCKED from the preserved evidence
- **AND** automated readiness or builder verification SHALL NOT be recorded as the live verdict

### Requirement: G5A SHALL preserve all pre-existing combat compatibility guards

Adding G5A SHALL NOT change the identities or byte-level outputs of G1, G3, G4, G5R, the nine legacy combat prompt hashes, or existing G5T behavior.

#### Scenario: Existing combat gates remain byte-identical
- **WHEN** G5A fixtures and tooling are added
- **THEN** the G1, G3, G4, and G5R compatibility guards SHALL remain byte-identical
- **AND** all nine legacy combat prompt hashes SHALL remain unchanged
- **AND** the existing G5T Gate10 offline re-evaluation SHALL remain byte-identical
- **AND** existing G5T and G5R evidence and goldens SHALL remain unchanged

### Requirement: G5 SHALL add an isolated capture gate without changing defaults

The existing capture rig SHALL accept `g5` as an added gate and SHALL continue to default to `g3`. G3 and G4 per-run prompt identity validation SHALL accept the complete current prompt inventory emitted by the capture manifest builder and SHALL continue to block missing, incomplete, wrong-keyed, or malformed identities. Apart from this shared prompt-inventory correction and the G4 `narrator-dialogue-travel` timeout/matrix-key compatibility checks, G3/G4 evaluator behavior SHALL remain unchanged.

#### Scenario: Capture runs without a gate argument

- **WHEN** the existing capture driver is invoked without `--gate`
- **THEN** it SHALL retain the existing G3 default and output contract

#### Scenario: G5 capture is selected

- **WHEN** an authorized capture is invoked with `--gate g5`
- **THEN** its evidence SHALL be written beneath `tmp/router-rollout/g5/<run-id>/`
- **AND** it SHALL NOT write into G1, G3, or G4 evidence roots

#### Scenario: Existing G3 and G4 evaluators run

- **WHEN** G3 evidence or G4 `combat-smoke` evidence is evaluated
- **THEN** non-prompt evaluator behavior SHALL remain unchanged
- **AND** prompt identity behavior SHALL follow the G3/G4 inventory requirements below

### Requirement: G5 SHALL use the fixed 4-PC and 1-PC fixtures

Each G5 before and after capture SHALL use the existing default 4-PC latency script (historical label `4 PCs x 3 rounds + 1 enemy batch`), unchanged, and the existing 1-PC/one-round command script with the same seed and measurement method.

#### Scenario: G5 captures the multi-PC fixture
- **WHEN** the G5 multi-PC fixture is captured
- **THEN** it SHALL run the existing default 4-PC latency script (historical label `4 PCs x 3 rounds + 1 enemy batch`), unchanged
- **AND** observed rounds, steps, and enemy batches SHALL be recorded, not asserted beyond the script
- **AND** it SHALL preserve the existing phase, roster, initiative, and enemy-batch boundaries

#### Scenario: G5 captures the minimum-party fixture
- **WHEN** the G5 1-PC fixture is captured
- **THEN** it SHALL exercise one PC through one combat round
- **AND** it SHALL use the tabletop runtime without an MP-only roster setup

### Requirement: Capture_Arena Goblin fixtures SHALL declare one attack per turn

The existing Capture_Arena 1-PC and 4-PC encounter fixtures SHALL set the Goblin's existing `numAttacks` field explicitly to `1`, matching the SRD Goblin's one Scimitar OR Shortbow attack per turn and preventing selectable attack types from becoming multiple prerolls.

#### Scenario: The 1-PC encounter fixture is seeded
- **WHEN** the Capture_Arena 1-PC encounter fixture is seeded
- **THEN** the Goblin encounter data SHALL contain `numAttacks: 1`
- **AND** preroll setup SHALL not present two attacks for its Scimitar and Shortbow choices

#### Scenario: The 4-PC encounter fixture is seeded
- **WHEN** the Capture_Arena 4-PC encounter fixture is seeded
- **THEN** the Goblin encounter data SHALL contain `numAttacks: 1`
- **AND** preroll setup SHALL not present two attacks for its Scimitar and Shortbow choices

#### Scenario: General preroll count inference is considered
- **WHEN** fixture coverage identifies the generator's general attack-count inference defect
- **THEN** this change SHALL record it as an out-of-scope owner follow-up
- **AND** it SHALL NOT modify the general generator behavior

### Requirement: G5 evidence bundles SHALL support an auditable before/after pair

Each G5 bundle SHALL have a distinct run ID and record fixture, party size, seed, measurement method, provider/model identity, current worktree/source digest, and required capture artifacts.

#### Scenario: Before reference is recorded
- **WHEN** the G5 before capture is completed
- **THEN** its bundle SHALL be preserved under its unique G5 run directory before any runtime optimization edit
- **AND** it SHALL record the source digest and direct OpenAI `gpt-6-luna` identity

#### Scenario: After capture is recorded
- **WHEN** the G5 after capture is completed
- **THEN** it SHALL use a different run ID and the same fixture, party size, seed, provider/model, and measurement method as the before capture
- **AND** its trace and capture receipts SHALL be preserved in its own G5 run directory

#### Scenario: Before evidence is not available
- **WHEN** the required G5 before bundle is absent
- **THEN** optimization implementation tasks SHALL remain blocked
- **AND** a mock, builder report, or driver exit code SHALL NOT satisfy the live capture requirement

#### Scenario: Historical G1 evidence is referenced
- **WHEN** the G5 evidence bundle cites the archived G1 capture
- **THEN** it SHALL preserve G1's original gpt-5.6-luna identity
- **AND** it SHALL NOT relabel G1 as the G5 before capture

### Requirement: G5T SHALL provide separate named commander scenarios

The capture ensemble SHALL provide distinct named P1 and P4 commander scenarios using the dedicated Capture_Arena module.

#### Scenario: G5T P1 and P4 selectors run

- **WHEN** the operator selects `g5t-commander-p1` or `g5t-commander-p4`
- **THEN** the capture SHALL use the dedicated Capture_Arena fixtures and preserve artifacts under `tmp/router-rollout/g5t/<run-id>/`
- **AND** each scenario SHALL designate a Hobgoblin Captain commander and include goblins with explicit authored multiattack declarations
- **AND** each scenario SHALL include an explicitly authored cover feature
- **AND** it SHALL record party shape, scenario identity, seed, source revision, model/provider identity, expected and observed checks, and artifact paths

### Requirement: G5T tactical flags SHALL be isolated to its sandbox

G5T MAY enable the tactical brain and resolver flags only in its isolated Capture_Arena sandbox. The installed campaign and shipped defaults SHALL remain unchanged.

#### Scenario: G5T seeder enables only the isolated tactical path

- **WHEN** a G5T sandbox is seeded
- **THEN** tactical brain and resolver flags MAY be enabled in the sandbox only
- **AND** the installed campaign and shipped default flags SHALL remain unchanged
- **AND** selecting G5R SHALL retain its existing resolver-only patch behavior

### Requirement: Existing capture contracts SHALL remain unchanged

Adding G5T SHALL NOT modify existing P1/P4 action scripts or existing G1/G3/G4/G5/G5R fixture identities and evaluator behavior.

#### Scenario: Existing capture contracts are unchanged

- **WHEN** G5T selectors and fixtures are added
- **THEN** existing G1/G3/G4/G5/G5R fixture identities and evaluators SHALL retain their prior behavior
- **AND** the existing P1/P4 action scripts SHALL NOT be edited to represent commander cases

#### Scenario: G5T script supports the Extra Attack fixture

- **WHEN** the G5T P1 or P4 commander script is constructed
- **THEN** Acheron's fixture character SHALL declare the Extra Attack class feature and an equipped training blade with `1d6+2 slashing` damage
- **AND** P1 SHALL contain two Acheron attack/damage pairs in round 3, while P4 SHALL contain two pairs in round 2
- **AND** the covered-target attack/damage pair SHALL remain at steps 2 and 3 in both party shapes
- **AND** a missed covered attack SHALL skip only its paired damage row; a later same-PC attack and damage row SHALL remain eligible
- **AND** G5T step counts and request/control caps SHALL be derived from its revised script, without changing legacy gate fixtures or hashes

#### Scenario: G5T preserves legal damage and a bloodied Goblin decision

- **WHEN** the scripted Goblin and PC attacks are evaluated
- **THEN** each `/dmg` input SHALL be within the minimum-to-maximum non-critical total damage range parsed from the acting PC's declared weapon damage string
- **AND** the HP trajectory SHALL be checked for both hit and miss outcomes of the covered-target attack, including the driver's paired-damage skip on a miss
- **AND** a Goblin SHALL be alive at 3/7 HP at an `/end` in both covered-target branches for P1 and P4
- **AND** the Captain SHALL remain alive at 9/39 HP at a near-death `/end` so surrender remains legal; P4 SHALL have this opportunity at round 4 and again at round 5 after the goblins have fled or been defeated
- **AND** all enemies SHALL be defeated by the final scripted PC attacks in both branches
- **AND** each script SHALL follow those attacks with a distinct DM `/end` batch that runs existing combat-exit and XP handling
- **AND** the sent closing batch SHALL wait for `combat_exit_complete` before after-run capture; a closing batch after an earlier exit SHALL be recorded as skipped with `combat_ended`
- **AND** the script SHALL make flee and cover available as model choices, not forced outcomes

### Requirement: G5T SHALL script per-creature self-preservation evidence

Each named commander capture SHALL include an eligible per-creature flight choice and preserve authoritative evidence of its result.

#### Scenario: G5T flight is observable
- **WHEN** a scripted living creature flees in a G5T capture
- **THEN** its applied action SHALL be Disengage and it SHALL make no attack that turn
- **AND** its encounter status SHALL be `defeated` with `defeatReason=fled`
- **AND** it SHALL be absent from subsequent actor and target menus while the remaining encounter state stays coherent

### Requirement: Enemy-hit smoke variant SHALL seed first-round Goblin attack prerolls

The capture tooling SHALL expose `combat-smoke-enemy-hit` for 1-PC and 4-PC parties using the existing combat-smoke action sequence and provider-backed G3 path. It SHALL preserve PC AC 14 and the authored Goblin attack bonus +4, and use fixed seeds 39 for 1-PC and 852 for 4-PC to provide natural-20 first-round attack prerolls for every Goblin.

#### Scenario: The 1-PC enemy-hit variant is seeded

- **WHEN** the seeder prepares `combat-smoke-enemy-hit` for a 1-PC party
- **THEN** Acheron's seeded AC SHALL remain 14
- **AND** the Goblin's authored Scimitar attack bonus SHALL remain +4
- **AND** the fixed preroll seed SHALL be 39 and the Goblin's first-round attack preroll SHALL be a natural 20
- **AND** the existing `combat-smoke` and `combat-smoke-allied-inactive` profiles SHALL remain unchanged

#### Scenario: The 4-PC enemy-hit variant is seeded

- **WHEN** the seeder prepares `combat-smoke-enemy-hit` for a 4-PC party
- **THEN** all four PCs' seeded AC SHALL remain 14
- **AND** the Goblins' authored Scimitar attack bonuses SHALL remain +4
- **AND** the fixed preroll seed SHALL be 852 and both Goblins' first-round attack prerolls SHALL be natural 20s
- **AND** the existing `combat-smoke` and `combat-smoke-allied-inactive` profiles SHALL remain unchanged

### Requirement: Enemy-hit smoke evidence SHALL retain the existing combat-smoke checks

The evidence checker SHALL recognize `combat-smoke-enemy-hit` as a named combat-smoke candidate while preserving the existing 18-row required matrix.

#### Scenario: The named variant is checked

- **WHEN** a provider-backed `combat-smoke-enemy-hit` bundle is evaluated
- **THEN** the checker SHALL require and evaluate the same 13 checks as `combat-smoke`, including `hp_delta_snapshot_reconciliation`
- **AND** no required check SHALL be waived or marked not applicable
- **AND** the variant SHALL NOT be added to the existing 18-row required matrix

### Requirement: Enemy-hit live evidence SHALL require a reconciled enemy-phase PC HP change

The live variant SHALL remain a primary-owned provider-backed capture and SHALL pass only when an enemy phase changes PC HP and every captured HP delta is reconciled to successful `normal_commit_hp` evidence.

#### Scenario: The authorized 4-PC run exercises the normal commit evidence

- **WHEN** the primary runs one 4-PC variant at its exact candidate SHA after a clean provider-free preflight with zero infrastructure failures and matching dependency-lock identity
- **THEN** the run SHALL use the existing provider-backed G3 model call path under ruling `neq-w1-batch-20261130b` item 2, without requiring a fresh Overseer booking
- **AND** all 13 required checks SHALL pass, including an enemy-phase PC HP change with every HP delta reconciled to `normal_commit_hp`
- **AND** only then may the primary record evidence supporting closure of HP-trace task 5.1 and FR-16 task 4.2

#### Scenario: The enemy phase does not produce a PC HP change

- **WHEN** the authorized live run completes without an enemy-phase PC HP change
- **THEN** the result SHALL be recorded as NOT EXERCISED and SHALL NOT pass or close either parent task

#### Scenario: An HP delta lacks normal-commit evidence

- **WHEN** any HP delta is missing, contradictory, or not reconciled to `normal_commit_hp`, or any required check fails or is blocked
- **THEN** the run SHALL be recorded as FAIL or BLOCKED according to the evidence
- **AND** neither parent task SHALL be closed

### Requirement: G3 and G4 prompt identity SHALL match the capture inventory

For every G3 and G4 profile, the per-run evaluator SHALL recognize a complete prompt identity map for the current `prompts/combat/*.txt` inventory recorded by the capture manifest builder. The map SHALL contain exactly the current inventory's relative-path keys and well-formed SHA-256 values. A missing, empty, incomplete, wrong-keyed, or malformed identity SHALL remain blocking. No corresponding prompt-inventory behavior change is required for G5, G7, G9, or G10.

#### Scenario: Complete G3 P4 combat prompt inventory is accepted

- **WHEN** otherwise complete G3 `combat-smoke-enemy-hit` or `combat-smoke` P4 evidence contains the full current prompt inventory with valid SHA-256 values
- **THEN** the evaluator SHALL NOT report `prompt_identity_missing`
- **AND** the per-run result SHALL be `READY_FOR_PRIMARY_REVIEW`
- **AND** its `primary_verdict` SHALL remain `PENDING`

#### Scenario: Complete G4 combat-smoke prompt inventory is accepted

- **WHEN** otherwise complete G4 `combat-smoke` evidence contains the full current prompt inventory with valid SHA-256 values
- **THEN** the evaluator SHALL NOT report `prompt_identity_missing`

#### Scenario: G3 or G4 prompt identity is missing, incomplete, wrong-keyed, or malformed

- **WHEN** G3 or G4 evidence omits the prompt identity, supplies an empty or incomplete inventory, substitutes a wrong inventory key, or contains a malformed SHA-256 value
- **THEN** the evaluator SHALL report `prompt_identity_missing`
- **AND** the per-run `automated_status` SHALL NOT be `READY_FOR_PRIMARY_REVIEW`

### Requirement: G4 narrator per-run evaluation SHALL accept complete profile-valid evidence

The evaluator SHALL accept only complete G4 `narrator-dialogue-travel` evidence that matches its profile and exact per-run matrix key, and has complete prompt identity under the G3/G4 inventory requirement; missing or malformed evidence SHALL remain blocked.

#### Scenario: Complete G4 narrator evidence is ready for primary review

- **WHEN** a G4 narrator P1 or P4 bundle has all required checks passing, every required count and bound present and valid, the profile-authorized 300-second turn bound, its exact `narrator-dialogue-travel:p1` or `narrator-dialogue-travel:p4` matrix key, the complete current prompt identity inventory with valid SHA-256 values, and otherwise valid required evidence
- **THEN** its per-run `automated_status` SHALL be `READY_FOR_PRIMARY_REVIEW`
- **AND** its `primary_verdict` SHALL remain `PENDING`
- **AND** the evaluator SHALL NOT report a gate PASS

#### Scenario: A required count or bound is missing or malformed

- **WHEN** a G4 narrator bundle omits or supplies a non-finite or invalid value for any required count or bound
- **THEN** its per-run `automated_status` SHALL NOT be `READY_FOR_PRIMARY_REVIEW`
- **AND** the evaluator SHALL report the malformed count or bound

#### Scenario: The G4 narrator matrix key is wrong or missing

- **WHEN** a G4 narrator bundle's `artifacts.matrix_keys` is absent or is not exactly the matrix key derived from its narrator scenario and party size
- **THEN** its per-run `automated_status` SHALL NOT be `READY_FOR_PRIMARY_REVIEW`
- **AND** the evaluator SHALL report the matrix-key problem

#### Scenario: G4 narrator prompt identity is missing or incomplete

- **WHEN** a G4 narrator bundle's `prompt_identity_sha256` field is absent, empty, malformed, or omits or substitutes an entry from the current prompt identity inventory
- **THEN** its per-run `automated_status` SHALL NOT be `READY_FOR_PRIMARY_REVIEW`
- **AND** the evaluator SHALL report the prompt-identity problem

#### Scenario: A blocked required P4 narrator check remains blocking

- **WHEN** an otherwise complete G4 narrator P4 bundle marks `g4_narrator_route_and_actor_observations` as `BLOCKED`
- **THEN** its per-run `automated_status` SHALL be `BLOCKED`
- **AND** its `primary_verdict` SHALL remain `PENDING`

#### Scenario: Non-target gate evaluator output remains byte-identical

- **WHEN** equivalent G5, G7, G9, or G10 evidence is evaluated before and after the G3/G4 evaluator corrections
- **THEN** each gate's serialized evaluator output SHALL remain byte-for-byte identical

### Requirement: G4 narrator-dialogue-travel fixture content SHALL match its scripted route

For G4 `narrator-dialogue-travel`, story-facing area, plot, and module-context fields associated with CA01, CA02, CA03, and PP001 SHALL agree with the fixed travel and dialogue steps. They SHALL NOT assert an active hostile or goblin encounter at CA02; authored exits and the CA03 Warden Mira dialogue target SHALL remain intact.

#### Scenario: Provider-free fixture-copy reproduction removes contradictory cues

- **WHEN** a provider-free unit test copies the authored Capture_Arena fixture inputs and applies the G4 narrator transform to that isolated copy
- **THEN** the test SHALL find zero hostile/goblin/scuffle cues in the relevant CA01/CA02 area fields, `mainObjective` and PP001 plot fields, and CA02/module-entry context fields
- **AND** the CA01-to-CA02-to-CA03 authored route and CA03 Warden Mira record SHALL remain present
- **AND** the test SHALL make no provider request, network request, or live server call

### Requirement: G4 narrator fixture normalization SHALL be sandbox-only and hash-recorded

The G4 narrator fixture transform SHALL write only within the validated capture sandbox, SHALL leave canonical Capture_Arena sources unchanged, and SHALL return SHA-256 digests keyed by each transformed sandbox-relative fixture path. The seeder preparation record SHALL retain those digests.

#### Scenario: Transform output is isolated and auditable

- **WHEN** the G4 narrator transform completes on a fixture copy
- **THEN** every changed file SHALL be beneath the sandbox root and represented by its output SHA-256 digest
- **AND** the source fixture files outside the sandbox SHALL remain byte-identical

### Requirement: Other scenarios SHALL skip G4 narrator normalization

Other scenarios SHALL skip G4 narrator normalization. Profiles may apply their own sandbox transforms without changing authored sources.

#### Scenario: Other scenario fixture copy is not normalized

- **WHEN** a provider-free test prepares `combat-smoke` and a non-G4 named Capture_Arena scenario with no other fixture transforms
- **THEN** the G4 narrator transform SHALL not run for either preparation
- **AND** the authored fixture cues and bytes SHALL match their pre-preparation source hashes
