## Purpose

Let places the party has left change in discoverable ways, using bounded
Narrator-only possibilities that never alter canon or mechanics.

## ADDED Requirements

### Requirement: Places the party leaves can change
The system SHALL, when the party's location changes, derive in the background at
most three conditional threads from the departed visit and any earlier threads,
and SHALL offer their full away-thread block to the Narrator only while the party is at that location.

#### Scenario: Return to a left place
- **WHEN** a party of one or four leaves a location and later returns
- **THEN** on arrival the Narrator request carries that location's threads, each with who, what they want, a sign, and a way to discover the reason
- **AND** after the first turn ends with the party still there, requests keep who, what they want, and how to discover the reason, but omit the sign
- **AND** leaving and returning makes the signs available again
- **AND** no other location's full away-thread block is included

#### Scenario: Staying put
- **WHEN** the location has not changed, or is observed for the first time
- **THEN** no new departure is recorded; an existing waiting departure may start at turn end

#### Scenario: Departed visit
- **WHEN** a visit contains one-PC or roster notes, combat prompts or transition markers
- **THEN** the bounded visit contains only typed player lines and Narrator narration, not note text or derived context
- **AND** completed fights contribute their historical summary prose and preserved player lines, without their prompt guards
- **AND** plain-text replies told during the visit count as narration; technical and retrospective records do not

### Requirement: Derived and Narrator-only
Threads MUST NOT change canonical state, mechanics, history or spatial facts
(layout, exits, routes, open facts), MUST be marked
as possibilities that yield to player statements and game state, and MUST NOT
be written to player-visible records or cross campaigns or restored timelines.

#### Scenario: Restore or another campaign
- **WHEN** a save is restored, the campaign is reset, or the campaign id differs
- **THEN** threads from the abandoned timeline or other campaign are never offered, including from a job still running

### Requirement: Never in the way
The weaver MUST NOT delay a reply, MUST stop at the per-campaign job cap, MUST
have an off switch, and MUST fail without player-visible effect.

#### Scenario: Provider fails
- **WHEN** the call times out, hits quota or returns invalid output
- **THEN** play continues, earlier threads stay, and no fallback call or provider notice occurs
- **AND** only a timeout gets one retry, unless the timeline was invalidated

#### Scenario: Busy worker
- **WHEN** the party departs while a weave is running
- **THEN** only the latest departure can wait; it starts at a turn end once the worker is free and the cap allows
- **AND** Load, reset and invalidation discard the waiting departure

#### Scenario: Switched off
- **WHEN** the switch is off
- **THEN** no weaver call is made and the Narrator request is byte-identical to one without the weaver

### Requirement: Word travels as unconfirmed hearsay
The system SHALL offer at most one deterministic, undelivered same-module thread
as bounded Narrator-only hearsay on arrival elsewhere, at least one game hour
after departure, with a plausible non-party carrier. It SHALL expire on
leaving, respect campaign/enable/timeline fencing, and create no call, canon,
action, thread or module. Present/dead subjects, dead carriers and unavailable
evidence SHALL yield no word.

#### Scenario: Word arrives later
- **WHEN** a one-PC or four-PC party arrives elsewhere at least one game hour after leaving a woven place and an eligible carrier exists
- **THEN** at most one eligible thread reaches the Narrator as unconfirmed word from elsewhere, even with a busy worker, exhausted cap or empty visit
- **AND** its local away-thread block keeps the signs-once-per-visit behavior
- **AND** only place, carrier, who and sign are included, never wants/discover; someone present who would speak may relay the carrier's hearsay even when the carrier is absent
- **AND** if nobody would speak, the word is left unsaid; player/state precedence and no action still apply

#### Scenario: Word cannot arrive yet
- **WHEN** less than one game hour has elapsed, time is unknown/unparsable, no valid carrier exists, the source is in another module or the party returns to the source
- **THEN** that thread is not picked as travelling word
- **AND** 23:30 to 00:10 the next day is only forty minutes, including month/year rollovers in the twelve-month, 28-day calendar

#### Scenario: Present or dead people
- **WHEN** who names an arrival-room NPC or monster, who or the carrier is recorded dead, or a required lookup fails
- **THEN** no word is offered or marked delivered
- **AND** render-time rechecks suppress newly ineligible word; a living carrier in the room is allowed, but a party member or companion is not

#### Scenario: Once per thread and no restored hearsay
- **WHEN** pending word was offered and a new accepted Narrator reply takes it up in the same room, using distinctive words from the thread rather than incidental narration
- **THEN** its thread index is marked delivered atomically and pending word is cleared, so it is not offered again unless replaced by a new weave
- **AND** system notes after an accepted reply do not prevent delivery
- **AND** ignored or unoffered word, an old reply, or a failed/refused/exhausted turn does not mark delivery; retry on later turns, with at most three offers per room visit
- **AND** leaving before delivery, restart, Load, invalidate or discard drops pending word without marking it, allowing a later pick

#### Scenario: Legacy state and invalid carriers
- **WHEN** an old state lacks a parseable departure time or a carrier names a party member or companion
- **THEN** that record does not travel until re-left or re-woven, and only the invalid carrier is dropped
- **AND** movement counters are neither stored nor used

### Requirement: One piece of news a turn
The Narrator SHALL receive at most one of: weaver signs (a room's away threads not yet noticed), a word from elsewhere, or a weather change, in that priority order. A piece that waits SHALL stay pending for a later turn and SHALL NOT be marked delivered. A held weather change SHALL remain in the saved party tracker.

#### Scenario: Signs hold back the word and the weather
- **WHEN** a room has fresh signs and a pending word for that room, and the weather has just changed, on the same turn
- **THEN** only the signs reach the Narrator; the word is neither offered nor marked delivered, and the weather change stays on disk
- **AND** the word is offered on the next turn after the signs are noticed, and the weather change on a turn with no other news
