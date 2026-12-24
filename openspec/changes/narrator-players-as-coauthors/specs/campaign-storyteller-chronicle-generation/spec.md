# Story so far contribution delta

## MODIFIED Requirements

### Requirement: Story compiler SHALL generate 3rd-person retrospective fantasy prose

The long-form campaign storyteller SHALL compile confirmed campaign history into 3rd-person, past-tense fantasy prose that reads as a retrospective chronicle rather than a raw transcript.

#### Scenario: Generated story follows literary chronicle contract
- **WHEN** the story compiler produces long-form campaign text
- **THEN** the chapter body SHALL be prose-only, 3rd person, past tense, and free of transcript formatting or raw JSON/schema language; contribution credits SHALL appear separately under their chapter

## ADDED Requirements

### Requirement: Story chapters use and credit confirmed player contributions

Story so far SHALL use confirmed contributions as attributed source material for chapter prose. Python SHALL append a credit line per contribution beneath the corresponding chapter in both generated and fallback output. The confirmed fingerprint SHALL include each contribution's kind, character name, and words.

#### Scenario: Credit survives omission from prose
- **WHEN** the chapter prose omits a contribution or falls back to deterministic text
- **THEN** the chapter SHALL still show the stored character name and words, as `Kira introduced: ...` or `Kira decided: ...` according to kind

#### Scenario: Credit change invalidates cached story
- **WHEN** only a confirmed contribution changes
- **THEN** the confirmed fingerprint SHALL change so the cached Story so far cannot return stale credit
