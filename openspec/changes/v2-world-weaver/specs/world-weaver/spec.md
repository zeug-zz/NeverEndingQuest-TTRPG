## Purpose

Let places the party has left change in discoverable ways, using bounded
Narrator-only possibilities that never alter canon or mechanics.

## ADDED Requirements

### Requirement: Places the party leaves can change
The system SHALL, when the party's location changes, derive in the background at
most three conditional threads from the departed visit and any earlier threads,
and SHALL offer their bounded away-thread block to the Narrator only while the party is at that location.

#### Scenario: Return to a left place
- **WHEN** a party of one or four leaves a location and later returns
- **THEN** the Narrator request can carry that location's threads, each with who, what they want, a sign, and a way to discover the reason
- **AND** after a turn that carried the signs ends with the party still there, requests can keep who, what they want, and how to discover the reason, but omit the sign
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
Apart from the move in "A person may walk to another room" and the held changes in "Places change with game time", threads MUST NOT change canonical state, mechanics, history or spatial facts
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
The Narrator SHALL receive at most one of: a held change not yet told, local away signs not yet shown, a word from elsewhere, or weather, in that order. Deferred news SHALL stay pending, not appear as known, and not be marked told, shown, offered or delivered. Held weather SHALL remain in the saved party tracker.

#### Scenario: The weaver block is full
- **WHEN** news and background together would exceed 2400 characters
- **THEN** the block keeps the news and omits whole background lines or sections to fit, without recording omitted material as shown or offered

#### Scenario: Signs hold back the word and the weather
- **WHEN** a room has fresh signs and a pending word for that room, and the weather has just changed, on the same turn
- **THEN** only the signs reach the Narrator; the word is neither offered nor marked delivered, and the weather change stays on disk
- **AND** the word is offered on the next turn after the signs are noticed, and the weather change on a turn with no other news

### Requirement: A person may walk to another room
The same weaver call MAY add `goes_to` to one thread, naming a room Python
listed (same area, at most twelve, with names). Python SHALL move that person
only when every condition below holds, SHALL write only on the game thread at a
turn boundary with the canonical writer, SHALL try each departure's proposal at
most once, and MUST NOT change authored `*_BU` files. Any doubt means no move.

#### Scenario: The person walks
- **WHEN** one game hour has passed since departure, the party (one or four) is in neither room, and the name matches exactly one person in the room left
- **THEN** that whole record moves unchanged to the listed room in one atomic write
- **AND** the move prompt offers only people allowed to leave, and omits move instructions if none qualify
- **AND** the prompt prioritizes the eligible person the party asked or advised to go to a listed room who agreed or set off; it excludes those who refused, were asked to wait, were promised a meeting, or have a task to do here
- **AND** a proposed sign describes what is visible from the room left; move-thread signs are not surfaced there
- **AND** while the area roster and weaver state confirm the walk, the old room names the departure as standing context, not news
- **AND** in the new room the Narrator is told who came, from where and why, as background that does not count as the turn's news
- **AND** when more than four people qualify for an exit's arrival list, the last eligible roster entry (where a walk appends the new arrival) is named first, followed by the first three
- **AND** a narrative room rewrite cannot re-list that exact name from another room in the same area; an explicit return moves the record

#### Scenario: The person stays
- **WHEN** the person is a party member, companion, follower, monster, dead, hostile, hidden or captive, or a word of their name (trades and ranks aside) is in an authored room plot hook or an unfinished plot point or side quest
- **OR** the name matches none or several, or someone so named is already in the destination
- **OR** who is listed in either room changed since the job started, or required evidence cannot be read
- **THEN** nothing moves and the thread that asked is not shown
- **AND** only live hooks also present in the area's `_BU` room are treated as authored; if the file or room is absent, all live hooks still count

#### Scenario: Waiting or dropped
- **WHEN** under an hour has passed, the party is in the destination or another module, or a departure cleanup of either room is pending
- **THEN** the proposal waits
- **AND** it is dropped if the party returns to or leaves the old room again first

#### Scenario: Missing or bad goes_to
- **WHEN** `goes_to` is absent or is not a listed room
- **THEN** the thread behaves exactly as without the field

#### Scenario: Load and reset undo
- **WHEN** an earlier save of the module is loaded or the campaign is reset
- **THEN** people are where that timeline had them, and no proposal from the abandoned timeline lands

### Requirement: Places change with game time
The same weaver call MAY hold one change on the room just left: a kind
(`threat` or `good`), a short line of state on top of the authored text, who
caused it, a sign, how it could be stopped or turned, and the next two step
lines with their signs. It SHALL live only in the weaver state file, never in an
area file. It MUST NOT concern doors, exits, quests, monster numbers, items,
prices, a player character or a companion (ADR-0035).

#### Scenario: Two steps, then it holds
- **WHEN** a party of one or four is out of the room and a game day has passed
- **THEN** the change takes its next step at turn end with no model call, chance or job
- **AND** at most one step is taken per turn, the next no sooner than a game day later, and after the second it holds

#### Scenario: The party is there
- **WHEN** the party is in the room
- **THEN** no step happens, the day starts again, and the Narrator is told the line, sign, cause and way to stop it on top of the authored text

#### Scenario: Neighbour sign and one piece of news
- **WHEN** the party is in a connected room of the same area
- **THEN** the Narrator gets only the sign
- **AND** a new or stepped change is news for one turn and background after, at most one held change is news a turn, and another neighbour's unheard sign waits

#### Scenario: Stopped or eased by a deed
- **WHEN** the weaver, reading a visit to any room of the area, answers `stopped` or `eased` for a listed change and names the deed
- **THEN** it takes no further step, shows the outcome in its own room for three game days and then no longer
- **AND** `holds`, a missing or empty deed, or a bad answer leaves it unchanged

#### Scenario: Limits
- **WHEN** an area already holds two changes, or a second threat, an unlisted kind, a party or companion name, a named resident's death or a malformed step is proposed
- **THEN** that proposal is refused and nothing else changes
- **AND** no change is proposed onto a room the party is back in

#### Scenario: Load, reset and abandoned timelines
- **WHEN** an earlier save is loaded or the campaign is reset
- **THEN** held changes are as that timeline had them and no answer from the abandoned one lands

### Requirement: Private forces follow the party's deeds
Good, Evil, Order, Chaos and Balance SHALL be private tendencies, not
characters. After a departure weave finishes, its background worker MAY make
one assessment for the departed area, using the visit, places and held changes.

#### Scenario: At most one assessment per day
- **WHEN** a one-PC or four-PC party leaves a room and the departure weave finishes
- **THEN** a parseable departure day can be assessed at most once per campaign timeline, across all areas
- **AND** the worker persists the attempt and charges the existing campaign job cap before calling, even if the assessment fails
- **AND** the assessment has no retry, fallback or turn-path wait

#### Scenario: A bounded answer or no update
- **WHEN** a reply gives each force a short one-line local want of at most 200 characters and an integer for how the party's deeds moved it
- **THEN** Python clamps each movement to -2 through 2 and each resulting standing to 0 through 10, starting at 5
- **AND** malformed answers and failed calls leave previous wants and standings unchanged
- **AND** Save and Load include the wants, standings, day and attribution history in the weaver file, reset clears them, and stale workers cannot publish
- **AND** assessment context preserves earlier area wants and standings and held kind/status/deed, dropping whole rooms or held changes to stay valid JSON within its limit

### Requirement: The weaver may use unnamed leanings
The next weave for an area SHALL receive at most its two highest-standing
eligible wants, named only leaning A and leaning B. They MAY inform proposed
threads, walks or held changes, but MUST NOT override any existing limit.

#### Scenario: Players see consequences, not axes
- **WHEN** later weaves follow a tendency across rooms and days
- **THEN** only the private assessment request identifies the five forces by name; the weave request supplies wants only as leaning A and B
- **AND** the Narrator receives ordinary signs and reasons, not the private force names, leaning labels, or want fields
- **AND** prose is not rejected for ordinary uses of words that also name a force or leaning
- **AND** no wants in the area means an unchanged weaver request
- **AND** the four safety limits, one news item per turn, two held changes per area with at most one threat, and the ability to stop a change by a deed still apply

#### Scenario: Give another tendency a turn
- **WHEN** the same force is credited for two consecutive new held changes in one area
- **THEN** it is excluded from that area's leanings until a different force is credited
- **AND** only a newly accepted held change counts, using leaning A as the attribution proxy without requiring a model-supplied tag

### Requirement: The road between adventures
The system SHALL offer a short optional road when `updatePartyTracker` requests
a new module and the enabled weaver can accept a job. The road SHALL live in
the existing weaver state as origin, destination, one optional stop and whether
it was shown, not as
a room, and SHALL NOT introduce combat.

#### Scenario: Setting out
- **WHEN** a one-PC or four-PC party requests an available adventure
- **THEN** the party sets out without switching modules or waiting for the weaver
- **AND** one background job is charged to the existing campaign cap and uses the party's deeds and both adventures' objectives
- **AND** it may return one optional stop, written from a promise or loose end of the party's in recent play or its location summaries, failing that a deed of theirs seen from outside, and from the next adventure's objective only if neither gives anything; the writer is told they have just left the origin for the destination

#### Scenario: Passing through or arriving
- **WHEN** the party goes on using the same module-change action
- **THEN** Python uses the same scene snapshot the Narrator received: a ready, unseen stop holds the party on the road; otherwise the note tells the Narrator to narrate arrival at the destination's starting place, with its name and one line of what is seen, and Python commits that place
- **AND** the Narrator alone tells the stop; Python marks it shown only after accepting a reply that received it and did not end the road
- **AND** a reply without a new player line cannot start a road, advance it, or arrive, and Load or resume on the road asks for no opening scene
- **AND** Python adds four hours for the entire journey once through the existing world clock without also applying model-authored travel time
- **AND** a pending, failed or malformed answer, off switch, spent cap on departure, interrupted job on Load or broken road never prevents normal arrival

#### Scenario: Playing or turning back on the road
- **WHEN** either DM note builder renders an on-road turn
- **THEN** it identifies the origin, destination, current road stage, and how to go on or turn back
- **AND** companions and followers remain present, but the origin room's exits, residents, changes, signs and hearsay are not presented as current
- **AND** the note names the room left and its ID; returning to it clears the road without moving or adding time, while a valid move to another origin-module room follows existing travel behavior
- **AND** no roadside stop is shown on a turn that cancels the road
- **AND** road replies require no stop ID and belong to the outgoing adventure's history and chronicle; they do not cause a rewrite of the room left behind

#### Scenario: Save, Load and reset
- **WHEN** play is saved on the road and restored
- **THEN** completed stop data and progress return with the weaver file, but an abandoned job cannot publish into the restored timeline
- **AND** reset clears the road with the weaver file

### Requirement: People have private aims of their own
The existing once-per-game-day forces assessment SHALL also be able to return
up to two local aims, each with `who`, `wants`, `next` and boolean `over`.
The aim belongs to the person; a force may colour it but cannot own it.
Python SHALL supply the exact eligible names and persist aims beside the forces
in the existing weaver file. No new call, task or store is needed.

#### Scenario: The party knows the person
- **WHEN** the visit mentions named area NPCs
- **THEN** only eligible NPCs mentioned by their full names may own aims
- **AND** hostile NPCs, people with hidden identities, party members, companions, followers and dead people are ineligible
- **AND** authored foes are omitted entirely: a full name listed as a monster or found as a whole phrase in an unfinished plot point, unfinished side quest or authored hook is not offered

#### Scenario: Gareth's axle over three game days
- **WHEN** Gareth starts the axle work, the party helps, and later the party finishes it before him
- **THEN** the assessment sees the earlier aim intact in valid JSON, carries it forward, turns it to reflect the help, and marks it over when the party gets there first
- **AND** no aim advances more than one step per game day and that person rests for at least two game days after it ends
- **AND** context trimming drops other material before dropping or truncating any earlier aim

#### Scenario: Consequences without revealing a private aim
- **WHEN** a later departure weave reads the area's aims
- **THEN** it may make ordinary signs through existing changes, threads and walks, without changing walk rules
- **AND** signs attribute the hand only when the party could know it, and the Narrator receives no aim
- **AND** existing limits still apply: no death, property, quest or rules effect; the party's deed can stop the change

#### Scenario: Bad output and timeline isolation
- **WHEN** an aim answer is missing or malformed
- **THEN** old aims remain unchanged
- **AND** independently valid force fields still update as before; invalid force fields leave earlier forces unchanged
- **WHEN** a one-PC or four-PC campaign loads or resets while a worker is in flight
- **THEN** aims follow the restored or cleared weaver file and the stale worker publishes nothing

### Requirement: The adventure's enemy takes one step a day
Python SHALL name the current adventure's foe, never the model: among authored
module monster names of at least two words found verbatim in the plot's points,
the one named in the latest point. The same daily assessment call SHALL then
also ask for `foe` with `want`, `step` (100 characters each) and boolean `over`,
kept per module in the existing weaver file. No new call, task or store.

#### Scenario: Played history outranks authored text
- **WHEN** that point is completed, or a fight recorded in the module's areas has the creature dead, defeated, unconscious or surrendered, or it is a party NPC or follower, or a reply marked it over, or the evidence is unreadable
- **THEN** there is no foe, no other name is promoted, and no foe or step is sent
- **AND** `over` stays for that module until the weaver state is restored or cleared

#### Scenario: One step, told once
- **WHEN** a step is stored
- **THEN** departure weaves receive the step, never the want, until one proposal that carried it is published
- **AND** a skipped, failed, empty or unpublished proposal does not use it up, and after publication no weave receives it until a new daily reply replaces it
- **AND** the next assessment still sees the earlier want and step
- **AND** it may lean one change of places left behind through a discoverable sign, without touching characters, belongings, health or finished quests, and no named person dies out of sight
- **AND** the foe never appears, moves, speaks, learns a party secret without cause, wins or changes a plot point

#### Scenario: Names and aims stay secret
- **WHEN** a proposal repeats the want or step, or uses a proper word of a foe name that no visit has yet spoken
- **THEN** the whole proposal is skipped and the Narrator receives neither want nor step
- **AND** once a visit speaks the name, later proposals may use it

#### Scenario: Bad output and older state
- **WHEN** the `foe` answer is missing or malformed
- **THEN** the stored foe is unchanged and valid forces and aims still update
- **AND** a state file without `foes` loads, and restoring a save restores the foe's step, for one and four player characters
