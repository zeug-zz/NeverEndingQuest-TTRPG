## Context

At baseline `353b7e19`, `main.py:6461-6477,8524-8543` rebuilds, orders and saves history; `main.py:5022-5139` then prepares a separate outbound list, sent at `main.py:5234`. The inventory uses these baseline line numbers. FR-31 later replaces today's exits and atlas presentation.

## Goals / Non-Goals

- MUST preserve history rebuild, save, and send boundaries. Each existing caller keeps passing its history and retry inputs to `get_ai_response`, which uses the new module.
- MUST leave validator evidence and spatial truth with their current owners; this change moves prompt composition only.

## Decisions

Use `core/ai/prompt_assembly.py` with plain functions and one ordered list of named outbound steps: supplied history, hygiene, singularity, milestones, retry correction. Move the bodies and remove the originals; existing imports may re-export a moved helper where needed. History producers call moved helpers at their original points. No registry, plugins, config, or dependency. Leaving assembly inline and only labeling logs is simpler, but would leave subsequent prompt changes spread across the same callers.

### Narrator blocks in outgoing order

For ordinary rebuilt history, other system entries keep their relative order ahead of the non-system tail (`main.py:5385-5407`). Do not sort the outgoing list by this table: legacy variants, compression and callers supplying their own history keep today's order. The atlas row records its original insertion slot even though it is filtered before sending.

| Block | Baseline source | Move / stay |
| --- | --- | --- |
| Canonical system prompt; first | `core/ai/conversation_utils.py:593-609,673-674`; `main.py:5094-5109,5311-5407` | **Move** ordering and singularity helpers and outbound guard; **stay** history prompt loading at rebuild. |
| Campaign milestones; suffix of first matching DM system message, on initial attempt only | `main.py:4873-4902,5111-5128` | **Move** entity resolution and append together; retrieval stays with memory owner. |
| Companion memory packets | `core/ai/conversation_utils.py:484-590,676-725` | **Stay** fresh NPC reads, projection and history injection; part of the history refresh, with active-PC scoping. |
| World state | `core/ai/conversation_utils.py:799-852` | **Stay** history refresh; CampaignManager can also refresh the tracker used by later producers. |
| Campaign summary chronicles | `core/ai/conversation_utils.py:114-172,854-860` | **Move** the self-contained injection body; keep the rebuild call point, file reads, date sort and current-module exclusion. |
| Plot status | `core/ai/conversation_utils.py:864-867`; `main.py:4762-4832,4861-4867` | **Stay** history formatting; **move** outbound compaction verbatim with hygiene. |
| Full atlas; absent outbound | `core/ai/conversation_utils.py:874-901,996-1006`; `main.py:4751-4759,4854-4855` | **Stay** atlas build/dedupe for shared history; **move** outbound exclusion with hygiene. |
| Current location | `core/ai/conversation_utils.py:915-958` | **Stay** area lookup and current location packet in the history rebuild. |
| Character and NPC sheets | `core/ai/conversation_utils.py:1013-1262`; `main.py:6468-6477,8531-8543` | **Stay** reads, formatting and insertion at refresh; preserve legacy insertion after tracker if present, otherwise append before system ordering. |
| Retained turns and transition markers | `core/ai/conversation_utils.py:611-671,731-797,986-994`; `core/ai/action_handler.py:2282-2294`; `main.py:3119-3130,5022-5075,6995-6996` | **Stay** archive/transition handling, pre-turn DM-note truncation and compression (temp I/O, selection and fallback). Supply the resulting list to the composer. |
| Current inventory-enriched DM note, exits and player input; one user message | `main.py:5970-5997,7431-7557,7841-7990`; `utils/multi_pc_dm_note.py` | **Stay** main-loop rendering and save; too intertwined with live topology, layout, module-creation state and inventory to relocate on the outbound proof alone. Adjacency fallback reads the authoritative packet; it is not a separate outbound block. |
| Transient correction; final user message when present | `main.py:5130-5139,8008-8016` | **Move** append; correction generation and retry loop stay, and the note stays out of persisted history. |

The moved hygiene pass (`main.py:4746-4871,5077-5092`) keeps today's filters and `active_pc` removal before singularity and milestone injection. Historical location summaries/chronicles stay in history but are excluded outbound. Authoritative packet serialization for validation (`main.py:2474-2485,2630`) stays out of scope.

### Combat call

Use the real normal-turn `combat_main` call with seeded history from the combat builders. All rows **stay** with the combat owner:

| Block in fresh-history order | Baseline source | Reason to stay |
| --- | --- | --- |
| Combat instructions, encounter ID | `core/combat/bootstrap.py:713-748` | Combat prompt authority and initial history. |
| Player/authoritative party state, monster templates, location | `core/combat/bootstrap.py:755-761,807-820`; `core/combat/session.py:71-109` | Combat-owned state rendering and slot updates. |
| NPC context, encounter details | `core/combat/bootstrap.py:764-777,825-831` | Combat hydration and persistence. |
| Turn history, then optional retry feedback | `core/combat/turn_commit.py:114-131`; `core/combat/turn.py:929-933,945-993` | Preserve private-field projection and retry-local append. |

The existing router binding (`core/combat/combat_manager.py:1449-1451`) is the only production combat touchpoint: use the shared debug measurement for one `combat_prompt` block and forward the completed list verbatim. No narrator filtering or combat startup changes.

### Byte counts

SHOULD pass ordered `(name, utf8_content_bytes)` pairs as optional metadata to `core/ai/prompt_block_metrics.py:46-85` under the existing debug gate. Count surviving content at send time using existing message markers and the known append boundaries; partition the milestone suffix without double counting. Treat the DM-note/player message as one block; count excluded atlas/derived history as zero outbound. Preserve the existing per-message totals and receipt metrics. Never add keys to messages or log content; diagnostics fail open.

## Risks / Trade-offs

- A byte shift from moved code or a changed call order is a failed golden. Leave a block at its documented owner if moving it cannot be proven byte-identical; retain the name in the inventory.
- Existing tests that pin source locations must assert the relocated code or behavior without weakening prompt/validator checks (`scripts/test_narrator_prompt_validation_refactor.py:466,716,726`).
