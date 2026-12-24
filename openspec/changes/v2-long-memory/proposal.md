# Proposal

## Why

The committed continuity block keeps events by kind and age, so in a long campaign an old promise or a player's old invention drops out exactly when the party walks back to it. Restoring or resetting a game can also leave the Narrator reading a later or earlier campaign's memory.

## What Changes

- PR1: when the current scene or the player's latest words name someone or something recorded earlier, or the party is back where it happened, the continuity block includes it ahead of newer unrelated events. Selection is Python text matching; no model call, embedding or service.
- PR2: restore returns companion memories (when the save carries them) and module chronicles to the saved point and changes nothing if memory cannot be restored; reset removes campaign memory after backing it up.
- PR3: an explicit `lookupMemory` request also answers from this campaign's committed events, including invented names that have no character sheet.

**Already on main, so not built here:** saves and archives already carry `data/memory.db` and restore replaces it; committed events carry campaign scope, hearers and correction links; the continuity block is already bounded, read-only and fail-open; ranked timeline retrieval exists.

**Deferred until after the release line, not cancelled (owner ruling):** Hindsight service (P2b, Gate P2), hybrid retrieval, P2a bank registry and bank fencing.

**Non-goals:** ingestion marks and generation fencing (no background memory worker exists to fence), Archivist, agendas, new event kinds, recording NPC meetings, canon promotion (ADR-0035 is Proposed), and restoring other modules' live world files.

## Capabilities

### New Capabilities

- `narrator-scene-relevant-recall`: Chooses which committed events reach the Narrator for the present scene.

### Modified Capabilities

- `memory-save-restore-parity`: Restore leaves no later-timeline memory behind.
- `campaign-reset-memory-backup-parity`: Reset backs up and then removes campaign memory.
- `narrator-memory-lookup-retrieval`: Lookup includes this campaign's committed events.

Four capabilities because the three behaviours already have three separate owners.

## Impact

`core/memory/narrator_continuity.py`, `core/memory/story_moments.py`, `core/ai/prompt_assembly.py`, `core/ai/action_handler.py`, `updates/save_game_manager.py`, `utils/reset_campaign.py`. No new dependency, table or migration. One-PC and multi-PC parties use one path. The block stays within 24 events and 4096 characters; with no scene match, outbound bytes are unchanged. PR1 and PR2 are independent; PR3 follows PR1.

This narrows `plans/v2-narrator.md` P2 and P3 under the owner ruling above; it does not claim Gate P2 or Gate P3.
