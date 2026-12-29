## ADDED Requirements

### Requirement: The journal is the one story
The journal (`journal.json`) is the one story: the Diary tab and the Story PDF SHALL show its pages with display tidying only, without changing stored text or making model calls.

#### Scenario: Diary and PDF render the same journal pages
- **WHEN** a player views the Diary or downloads the Story PDF
- **THEN** both views SHALL use the same journal pages, headings and bodies in file order
- **AND** display tidying SHALL leave the stored journal untouched
- **AND** the PDF wraps text and MAY transliterate or omit glyphs its font does not support

## MODIFIED Requirements

### Requirement: Story artifact generation SHALL support cache reuse
The system SHALL cache the rendered Story PDF using a fingerprint derived from the rendered story input and PDF layout version.

#### Scenario: Cached story is reused when confirmed fingerprint matches
- **WHEN** the current fingerprint matches an existing cached PDF file
- **THEN** the system SHALL reuse the file instead of rendering it again

#### Scenario: Story is regenerated when confirmed fingerprint changes
- **WHEN** the story input or layout version changes and yields a new fingerprint
- **THEN** the system SHALL render the current PDF if that fingerprint has no cached file and SHALL record the resulting file in the cache

### Requirement: Story download SHALL fail safely
The story route SHALL provide a structured error response if reading or rendering the story fails and SHALL leave the journal unchanged.

#### Scenario: Story generation failure returns safe error response
- **WHEN** the journal file is not valid JSON, its top level is neither a list nor an object, its `entries` value is not a list, an entry is invalid, or the PDF cannot be produced
- **THEN** the route SHALL return a structured error response without exposing internal error details or changing the journal

#### Scenario: No confirmed entries yields non-corrupt response
- **WHEN** the user requests a story download and the running journal is empty, absent, or an object with no `entries` key
- **THEN** the system SHALL return a valid PDF with the message `The journal is empty.` if rendering succeeds

## REMOVED Requirements

### Requirement: Story compilation SHALL use confirmed diary entries only
**Reason**: The PDF no longer compiles diary rows or sorts them by checkpoint time.
**Migration**: Export the journal's displayed pages in journal order.
