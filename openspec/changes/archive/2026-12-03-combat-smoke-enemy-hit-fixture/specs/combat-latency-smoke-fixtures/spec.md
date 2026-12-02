# Spec Delta

## ADDED Requirements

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
