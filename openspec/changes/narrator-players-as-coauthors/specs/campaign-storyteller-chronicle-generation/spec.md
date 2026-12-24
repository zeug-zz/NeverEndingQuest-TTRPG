# Story so far contribution delta

## MODIFIED Requirements

### Requirement: Story compiler SHALL generate 3rd-person retrospective fantasy prose

The long-form campaign storyteller SHALL compile confirmed campaign history into 3rd-person, past-tense fantasy prose that reads as a retrospective chronicle rather than a raw transcript.

#### Scenario: Generated story follows literary chronicle contract
- **WHEN** the story compiler produces long-form campaign text
- **THEN** the chapter body SHALL be prose-only, 3rd person, past tense, and free of transcript formatting or raw JSON/schema language; contribution credits SHALL appear separately, under their chapter or in the closing section when chapter markers do not match

## ADDED Requirements

### Requirement: Story chapters use and credit confirmed player contributions

Story so far SHALL send every confirmed contribution to the prose prompt and keep it in the Diary. Python SHALL write the credit lines itself, by character name. The confirmed fingerprint SHALL include each contribution's kind, character name, and words.

#### Scenario: Chapter credits follow their chapter
- **WHEN** generated prose has one chapter marker per diary entry, in order
- **THEN** each chapter's credit lines SHALL follow that chapter's prose, written as `Kira introduced: ...` or `Kira decided: ...` according to kind, at most 8 per chapter with introductions first and characters taken in turn, and the markers SHALL be removed

#### Scenario: Mismatched markers keep the prose
- **WHEN** generated prose does not carry one chapter marker per diary entry, in order
- **THEN** Python SHALL keep the generated prose with markers removed and SHALL add the credits once at the end under the heading "What the players added", grouped by character, at most 8 lines per character

#### Scenario: Deterministic fallback only without prose
- **WHEN** the model returns no generated prose or the generation call fails
- **THEN** the deterministic fallback SHALL be used, with per-chapter credits under the same 8-line limit

#### Scenario: Credit survives omission from prose
- **WHEN** the chapter prose omits a contribution
- **THEN** the credit line SHALL still show the stored character name and words within the applicable limit

#### Scenario: Credit change invalidates cached story
- **WHEN** only a confirmed contribution changes
- **THEN** the confirmed fingerprint SHALL change so the cached Story so far cannot return stale credit
