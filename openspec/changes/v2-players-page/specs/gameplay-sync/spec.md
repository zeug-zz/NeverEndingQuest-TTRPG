# Spec Delta

## MODIFIED Requirements

### Requirement: Player snapshots and events SHALL use a versioned typed envelope

Every player snapshot, event, command, and receipt SHALL use an explicit schema version and validated fields. Snapshots SHALL identify the server instance, session epoch, snapshot revision, and event cursor, and SHALL contain only bounded projections for transcript, runtime active PC, approved sheets, relevant combat, safe media references, and busy state. Runtime active-PC fields SHALL NOT represent a browser's choice.

#### Scenario: A supported client requests a snapshot
- **WHEN** an authenticated client requests a snapshot using the supported protocol version
- **THEN** the server returns a schema-valid bounded snapshot with its server-instance, session-epoch, revision, and cursor identities

#### Scenario: A client submits an unsupported or malformed schema
- **WHEN** a client sends the old protocol version, unknown field, invalid type, or out-of-bounds value
- **THEN** the command is rejected before runtime queue insertion or state mutation
- **AND** the new protocol excludes `active_character_revision` from input and `expected_revision` from selection requests; neither field is optional or silently ignored on those requests

### Requirement: Player input SHALL receive a typed idempotent receipt

Each input SHALL include a bounded request ID, server-instance and session-epoch identity, explicit character name, and validated text. The server SHALL distinguish accepted/queued, duplicate, busy, stale, rejected, and uncertain outcomes. A repeated ID with identical payload SHALL NOT enqueue again; an ID reused with different payload SHALL be rejected. Receipts SHALL confirm admission, with no guarantee of mechanical completion or exactly-once execution.

#### Scenario: A valid input is accepted and retried
- **WHEN** the same authenticated client repeats an accepted request ID and identical payload in the same instance and session epoch
- **THEN** the server returns the original receipt and inserts the input into the runtime queue no more than once

#### Scenario: A request ID is reused with changed content
- **WHEN** a player reuses a retained request ID with a different character or input text
- **THEN** the server rejects the conflicting request and leaves the queue and game state unchanged

#### Scenario: The server restarts after an uncertain submission
- **WHEN** a client reconnects after the server instance changes and cannot determine whether its previous input was processed
- **THEN** the submission is uncertain, authoritative resynchronization is required before further sending, and the client never automatically replays it

#### Scenario: Input carries stale identity
- **WHEN** a session has expired or been revoked, or an otherwise authenticated input names a previous server instance or session epoch
- **THEN** the boundary refuses the operation with the existing authorization or identity outcome; no actor, transcript, queue, or game state changes result

### Requirement: Player commands SHALL enter the existing validated runtime

Accepted player input SHALL enter the existing validated game-input flow through a typed in-process gateway. For the Mac proof, only ordinary gameplay text (narrative speech and actions) SHALL be eligible. Player input SHALL NOT invoke local commands or other facilitator-only operations, or answer host-owned prompts, including interactive level-up. The listener SHALL NOT directly invoke mechanics, narration, arbitrary action dispatch, persistence, or another runtime.

#### Scenario: A player submits a valid gameplay command
- **WHEN** ordinary gameplay text passes session, schema, rate, single-flight, startup, and exact party membership checks
- **THEN** one explicitly character-bound input enters the authoritative game loop, with Python retaining subsequent validation and state mutation authority

#### Scenario: The runtime is busy or its bounded queue is full
- **WHEN** trusted host work owns or is waiting for the slot, the admission-critical lock is held, a prior input is pending or processing, or two players compete for the one available slot
- **THEN** an otherwise valid send that cannot take the slot returns busy without waiting on a lock, enqueueing, changing the runtime actor, echoing input, or starting parallel work

#### Scenario: Trusted host work follows an admitted player input
- **WHEN** player input is admitted first and trusted host work is waiting as that input is dequeued and consumed
- **THEN** the admitted input retains the slot through consumption, and later player sends remain busy through the handoff to trusted host work

#### Scenario: The game is not ready
- **WHEN** startup is incomplete or current admission state is invalid
- **THEN** the server refuses the input without changing the runtime actor, echoing input, or entering the game loop

#### Scenario: Player input is outside the player capability set
- **WHEN** authenticated player input requests a local command or another facilitator-only operation
- **THEN** it is refused before enqueue or side effects; the facilitator's own controls retain their existing authority

#### Scenario: The host owns an interactive prompt
- **WHEN** trusted host work is handling an interactive prompt such as level-up
- **THEN** a thin-client send cannot supply its answer and otherwise admissible gameplay text returns busy without waiting
- **AND** trusted host controls and CLI input retain their existing behavior, including answering host-owned prompts; lifecycle narration continues as before

#### Scenario: An accepted speaker is not the current combat actor
- **WHEN** a player sends as a different current party member during combat
- **THEN** the existing combat turn and phase rules determine the disposition; the chosen speaker does not grant an extra turn, skip initiative, or retarget the input

### Requirement: Host-originated gameplay changes SHALL use player-only projected events

After a canonical host-side transcript, active-PC, or initiative/combat change is committed, the server SHALL build a bounded player-safe projection and publish it through the existing ordered `player.event` contract. It SHALL NOT forward host-global emissions or attach player sockets to host broadcasts.

#### Scenario: Host transcript output is committed
- **WHEN** the host runtime commits new transcript output
- **THEN** authenticated player clients receive the projected transcript update once, in monotonic event order, with no host-only payload fields

#### Scenario: Host changes the active PC
- **WHEN** the host selects a PC through the canonical revisioned writer
- **THEN** players receive the committed runtime active PC and revision as ordered projection data, with no change to their choices or drafts; a stale or rejected write publishes no selection change

#### Scenario: Initiative or combat state changes
- **WHEN** the host runtime commits an initiative or combat update
- **THEN** player clients receive the current bounded player projection from canonical state, not a copied host event payload

#### Scenario: Host update races with snapshot hydration
- **WHEN** a canonical host update is committed while a snapshot is captured or delivered
- **THEN** the existing cursor and replay boundary delivers it in the snapshot or as a contiguous event without a missed or double-applied change

## REMOVED Requirements

### Requirement: Active-PC selection SHALL be revisioned and race-safe

**Reason**: A remote browser's choice is no longer a write to a shared selection. A host-side active-PC change is not a stale-input condition for another browser.

**Migration**: Use the explicitly named character in the new protocol and the authority rules below. The host's canonical writer, revision and ordered projection remain intact.

## ADDED Requirements

### Requirement: Player input SHALL bind to the named current party member

Python SHALL validate exact current party membership at admission and preserve the named speaker through consumption. Browser choice confers no ownership or runtime authority. A host selection, combat actor change, or another browser's choice SHALL NOT invalidate or substitute that speaker.

#### Scenario: Another browser or the host chooses a different PC
- **WHEN** two browsers choose different members and the host changes selection before admission or before consumption
- **THEN** each otherwise admissible input keeps its named member through the game loop, independent of client-observed runtime revision

#### Scenario: A named character is not in the current party
- **WHEN** a player sends or requests selection validation for a nonmember, an NPC outside `partyMembers`, or a member who has since left
- **THEN** the request is rejected without changing the runtime actor, adding a transcript line, or entering the game loop

#### Scenario: An authenticated client uses the allowlisted selection event
- **WHEN** a client sends an exact, valid `player.active_pc.select` request for a current member with current instance and session identity
- **THEN** the server may refresh only that requester via the existing bounded snapshot response; the event SHALL NOT change host state, reserve the PC, enqueue input, broadcast a selection, or affect another browser
