# Proposal

## Why

Players help shape the story when they introduce details or decide what the party does. The Narrator should build on those offers, remember them after a reload, and give the characters credit in the saved story.

## What Changes

- PR1 adds `introduction` and `decision` beside `oath` in P1 `story_moments`. Verified player words return in the Narrator's existing bounded continuity block as attributed story memory, without becoming canon (ADR-0027).
- PR2 keeps who added what on confirmed Diary chapters at save/exit and through a journal rebuild.
- PR3 uses the contributions in chapter prose and guarantees Python-written credits under each chapter in Story so far.

**Non-goals:** No new store, harness, dependency, or publishing. Editing and veto wait until after New Year.

## Capabilities

### New Capabilities

- `narrator-player-contributions`: Validates typed player contributions and recalls them in play.

### Modified Capabilities

- `journal-diary-chaptered-confirmed-view`: Preserves contribution credit at confirmation and rebuild.
- `campaign-storyteller-chronicle-generation`: Uses confirmed contributions in prose and renders deterministic chapter credits.

## Impact

PR1 depends on the P1 story_moments PR, P1 PR3's continuity block, and FR-23 named prompt blocks. Both one-PC and multi-PC parties use the same path. Credit follows the active character tab and uses the character name; ambiguous speakers MUST be dropped and logged. Contributions MUST never fail or retry a turn. Provider outages or quota errors use existing handling: no contribution is invented when no response is available, and Story so far retains its deterministic fallback with credits.
