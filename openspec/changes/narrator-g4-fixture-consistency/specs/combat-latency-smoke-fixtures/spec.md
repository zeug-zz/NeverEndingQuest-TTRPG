# Spec Delta

## MODIFIED Requirements

### Requirement: G5 SHALL add an isolated capture gate without changing defaults

The existing capture rig SHALL accept `g5` as an added gate and SHALL continue to default to `g3`; G3 and G4 selectors, evidence paths, and evaluators SHALL remain unchanged. G4 `combat-smoke` and every other non-narrator scenario fixture SHALL remain unchanged; only G4 `narrator-dialogue-travel` sandbox fixture content may be normalized under the added G4 consistency requirement.

#### Scenario: Capture runs without a gate argument

- **WHEN** the existing capture driver is invoked without `--gate`
- **THEN** it SHALL retain the existing G3 default and output contract

#### Scenario: G5 capture is selected

- **WHEN** an authorized capture is invoked with `--gate g5`
- **THEN** its evidence SHALL be written beneath `tmp/router-rollout/g5/<run-id>/`
- **AND** it SHALL NOT write into G1, G3, or G4 evidence roots

#### Scenario: Existing G3 and G4 evaluators run

- **WHEN** the existing G3 or G4 evidence is evaluated
- **THEN** its evaluator behavior and output SHALL remain byte-for-byte unchanged

## ADDED Requirements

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

### Requirement: Non-narrator Capture_Arena scenarios SHALL retain their fixture cues

The G4 narrator normalization SHALL run only for `narrator-dialogue-travel`; `combat-smoke` and every other named scenario SHALL retain their existing authored Capture_Arena fixture bytes and cues.

#### Scenario: Other scenario fixture copy is not normalized

- **WHEN** a provider-free test prepares `combat-smoke` and a non-G4 named Capture_Arena scenario
- **THEN** the G4 narrator transform SHALL not run for either preparation
- **AND** the authored fixture cues and bytes SHALL match their pre-preparation source hashes
