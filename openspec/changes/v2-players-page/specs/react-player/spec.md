# Spec Delta

## MODIFIED Requirements

### Requirement: Player UI SHALL present a coherent safe gameplay projection

The player page SHALL mirror the host page's arrangement, colors, type, and wording using existing player projections. It SHALL show available place and time, a party strip that becomes initiative in combat, the ordered story with composer below, and the chosen approved sheet in a Character panel on the right (below the composer on narrow screens). Display text SHALL remain non-executable.

#### Scenario: One-PC party is presented
- **WHEN** an authenticated client hydrates a 1-PC snapshot and receives player events
- **THEN** the sole member's approved sheet and the shared story, relevant combat state, and busy state are visible without requiring a second PC

#### Scenario: Four-PC party stays coherent across clients
- **WHEN** the host and two authenticated clients play through a 4-PC party and transcript, runtime actor, sheets, initiative, combat, or busy state changes
- **THEN** clients converge on ordered shared story and gameplay state while each keeps its chosen member's sheet, with no unprojected or host-only fields exposed

#### Scenario: Narrative contains HTML or an unsafe URL
- **WHEN** projected narrative or player text contains raw HTML or an unsafe URL scheme
- **THEN** the display treats it as non-executable text and does not load the unsafe destination

#### Scenario: A new contribution arrives while a player writes
- **WHEN** a shared story contribution arrives while a player is composing during narration
- **THEN** the newest contribution comes into view in story order, with the projected speaker's name or a safe role label if absent, without stealing composer focus or clearing it
- **AND** the player can keep writing while Narrator work prevents sending

#### Scenario: A host control or unavailable feature has no player counterpart
- **WHEN** the player page renders the mirrored layout
- **THEN** it omits missing data, empty tabs, and dead controls; it offers no start, save, load, reset, exit, update, host settings, sharing, debug, cost, repair, or profile tools
- **AND** this slice adds no inventory, spells, companions, journal, dice results, or story pictures

### Requirement: Player selections and input SHALL preserve N1 race and receipt semantics

The client SHALL use only N1-allowlisted routes and events, send its explicit choice with current protocol and instance/session identity, and explain typed receipt outcomes in plain language. It SHALL NOT retarget drafts or automatically replay uncertain input. Shared runtime active-PC fields SHALL NOT change the browser choice or invalidate drafts.

#### Scenario: Another client changes the active PC before input admission
- **WHEN** the host, a combat turn, or another client changes the runtime active PC before the browser sends
- **THEN** the browser's choice and draft remain intact and the submitted character remains the browser's chosen current party member

#### Scenario: Input is busy, rejected, or uncertain
- **WHEN** the server returns a busy, rejected, or uncertain result
- **THEN** the client retains the draft, explains the outcome in plain language without presenting it as accepted, and does not automatically resubmit it

#### Scenario: Client retries or reconnects after an instance change
- **WHEN** a client retries an existing request ID or reconnects with a new server instance
- **THEN** it displays the original or uncertain result as applicable, resynchronizes from an authoritative snapshot, and never causes duplicate enqueue or model work

## ADDED Requirements

### Requirement: Character choice and unsent writing SHALL stay with the browser

The browser SHALL remember the chosen party member locally and validate that choice against the current projection before enabling send. Draft text SHALL stay local to the page and bound to the character the player was writing as. An accepted receipt SHALL clear only the corresponding sent draft if it has not been edited since submission.

#### Scenario: A browser returns and still has a valid choice
- **WHEN** a returning browser obtains an authenticated projection that still includes its remembered member
- **THEN** it restores that choice independently of another browser and the host; the remembered value does not itself authorize any request

#### Scenario: The selected character changes or leaves while a draft exists
- **WHEN** the player explicitly chooses another character, or the server no longer projects the draft's character as a current party member
- **THEN** the draft is retained but cannot be sent as someone else; the player can return to the original member if available or clear the draft and begin another

#### Scenario: The player edits while the previous message awaits confirmation
- **WHEN** an acceptance arrives for an in-flight send after the player has changed the composer text
- **THEN** the receipt does not clear the newer text
