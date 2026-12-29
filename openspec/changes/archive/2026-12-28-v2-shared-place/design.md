# Design

## Context

- `main.py:_resolve_dm_note_connected_ids` and `main_game_loop` assemble adjacency independently of the validator. The 1-PC note formats it inline; the 4-PC branch passes it to `utils/multi_pc_dm_note.py`. The old string also carries transfer and hub hints.
- FR-23 step 1 starts with assembled messages in `core/ai/prompt_assembly.py`; its goldens do not exercise the live DM-note builder. The seam already strips the full atlas from the narrator payload, so the atlas-removal wording in FR-31 requires no work here.
- `LocationGraph._process_external_connections` normalizes legacy `areaConnectivity` entries and writes the area and existing `_BU.json` back during load. Graph maps are keyed by bare IDs/names. The authoritative packet already exposes legacy adjacency and module location data to other callers.
- `validate_ai_response` already serializes authoritative state and separately sends location details and module context. It has deterministic checks, low-risk routing, and an existing correction loop with a five-attempt limit in the host.

## Goals / Non-Goals

One authored source for local exits and landmarks, with a compact narrator view and validator evidence. No parallel navigation model, grid, or discovery store. The duplicate-ID follow-up scopes travel authority to the tracker room and its authored exits without changing saved IDs.

## Decisions

1. **PR1: Read-only topology.** `utils/location_path_finder.py` MUST own the single exits query. Resolve destinations in their module context (never pick one by an ambiguous bare alias), use the authored door or way if supplied, and return an explicit unknown when unresolved. `utils/authoritative_state_packet.py` MUST expose those facts alongside current place and authored landmarks without breaking unrelated legacy consumers. Normalize legacy connectivity in memory; remove load-time area/backup writes without moving them to a new writer in this slice.
2. **PR1: One local place view.** Feed the same packet through a module-level formatter to both live DM-note layouts; keep `main.py` to call-site wiring. Replace the adjacency line while preserving unrelated note content, including transfer and hub hints separately from local exits. Mark unexplored destinations explicitly without inventing details. Capture the existing live-path note first, then update the goldens only for reviewed changes.
3. **PR2: Check and trim in the existing path.** Use the shared place evidence inside `validate_ai_response`; flag only an unambiguous conflict, such as moving an authored landmark or asserting an unsupported destination as fact for an explicitly unknown authored exit. Speculation, colour, and mere mentions of unmapped places pass the place check. Return clear failures through existing correction handling; retain existing travel checks, deterministic authority, low-risk routing, provider failure behavior, and retry cap. No extra model call.
4. **PR2: Send place evidence once.** Validator assembly MUST use the authoritative packet view for overlapping place facts and omit duplicate location detail/module context text, retaining facts needed by unrelated domains and the existing handoff. Verification SHOULD inspect emitted payloads and compare the affected context blocks before and after.
5. **Duplicate-ID follow-up:** Use the same room resolver for travel and note aliases. Keep module and area on in-memory paths and through commit. A cross-area label narrows repeated room IDs; it does not override a unique ID. Use the linked room for an explicit area request before considering its default entry.

The simplest alternative was to reformat existing adjacency strings and add a validator prompt instruction. It leaves two sources for exits, still loses unresolved exits and authored ways, and leaves load-time writes and duplicated evidence in place.

## Risks / Trade-offs

- Bare-ID or name collisions can fabricate adjacency. Verify module-qualified resolution and explicit unknowns while preserving existing path callers.
- Removing old adjacency formatting can accidentally drop non-exit guidance; compare both live DM-note layouts to their baselines and review changes before updating fixtures.
- Each PR touching `main.py` MUST finish with exactly one FR-11 profile re-measurement as its last commit. Use measured declarations and keep the profile test enabled and unedited.
