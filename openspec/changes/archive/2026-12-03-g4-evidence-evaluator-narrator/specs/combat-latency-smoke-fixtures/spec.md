# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
