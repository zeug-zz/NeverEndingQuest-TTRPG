# Narrator P0 Hotspot Seams

Status: cross-track review map; this document records ownership and ordering,
not runtime authorization or owner approval. All reviewer dispositions below
are PENDING.

Source baseline: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`. At audit time,
`HEAD=f77d469ddd4f7142762ff5d6a7f02f184a30e9c7` and
`git merge-base HEAD origin/main` equals the source baseline. The checked
runtime roots have no diff from that baseline, so the current file:line
references below are also the baseline references.

The first nine rows correspond one-for-one to the section 8 table in
`plans/v2-fable-review.md:591-601`. First owners and sequence retain that
review's ownership; the overview supplies the consumer and worktree detail.
This table does not reassign any source-plan owner.

## Hotspot ownership and merge-order table

| Surface | Concrete baseline anchors (file:line) | First owner | Consumers / later block additions | Merge order (source) | Conflict risks / shared functions | Reviewer role | Disposition |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Party-size gates | `main.py:2820-2822,5115-5117,8021-8030,8069-8071`; `core/ai/action_handler.py:1296-1300,1707-1710`; `core/generators/combat_builder.py:164-165,343-349`; `core/combat/multi_pc/sync.py:35-57` (`normalize_multi_pc_roster`) | FR-16 | FR-16 removes the gates; no later owner is assigned to those gates. Narrator P0's Part D baseline is a downstream consumer of the unified runtime. | Wave 1 FR-16 must merge before the FR-12 Part D baseline; Part D also waits for FR-11 preflight. Rebase other worktrees after each merge (`plans/v2-fable-review.md:553-555,603-605`; `tasks.md:20`). | FR-16 changes `main.py`, `action_handler.py`, `combat_builder.py`, and multi-PC sync. Its unmerged diff also touches `conversation_utils.py` and the multi-PC compressor, overlapping prompt/atlas and compression rows below. | FR-16 owner and Narrator P0 integrator; identities not recorded here. | PENDING |
| Prompt assembly | `main.py:4981-4983` (`get_ai_response`); `main.py:4911-4947` (`_sanitize_narrator_payload`); `core/ai/conversation_utils.py:575` (`update_conversation_history`) | FR-23 Step 1 | FR-23 Step 2 context views; Narrator P4 cacheable prefix; Spatial S2 current-state region; Firelight G4-G6 remove migrated rule sections (`plans/v2-narrative-overview.md:442-460`). | Wave 2 Step 1 byte-identical seam precedes Step 2; context views follow SP3 and the P0 baseline. P4 consumes the Spatial S2 packet (`plans/v2-fable-review.md:557-560`; overview `:442-460`). | `get_ai_response` and conversation-history assembly are shared with Spatial S2, Narrator P4, and Firelight prompt cutovers. FR-23 Step 1 is limited to byte-identical extraction (`plans/v2-fable-review.md:614-615`). | FR-23/context-view owner, Narrator P4, Spatial S2, and Firelight cutover owners; identities not recorded here. | PENDING |
| Exits block and atlas | `main.py:6036-6063` (`_resolve_dm_note_connected_ids`); `main.py:7511-7566` connectivity construction and `:7952-8011` DM Note rendering; `core/ai/conversation_utils.py:575,856-883` atlas rebuild/insertion; `main.py:4827-4930` atlas recognition and payload sanitization | Spatial S2a/S2 | Narrator P3/P4 rebase onto the Spatial exits and atlas work. P4 consumes the S2 current-state region (`plans/v2-narrative-overview.md:186,410`). | Spatial S1 precedes S2; S2 owns these seams first, then Narrator P3/P4 rebase onto it (`plans/v2-fable-review.md:595`; overview `:206-210,316-325`). | The DM Note block shares `main.py` with FR-23 and narrator prompt assembly. Atlas insertion is in `conversation_utils.py`; the `main.py` range filters outbound atlas messages, so changes must keep both producer and payload behavior aligned. | Spatial S2 owner and Narrator P3/P4 owners; identities not recorded here. | PENDING |
| Validation prompt | `main.py:1577-1583` (`validate_ai_response`); `main.py:2697-2725` validation-message assembly; `main.py:3082-3087` (`load_validation_prompt`) | FR-23 Step 2 | Firelight G4-G6 remove their migrated rule sections from the prompt and validator at each family cutover (`plans/v2-narrative-overview.md:457-458`). | Wave 2 FR-23 Step 1 then Step 2; Firelight G4-G6 follow G3 in their family order (`plans/v2-fable-review.md:557-560`; overview `:420-460`). | The validation prompt is assembled and loaded in `main.py`, while G4-G6 own rule-section removal. Avoid landing context-view and rule-cutover edits against stale validation text. | FR-23 Step 2 owner and Firelight G4-G6 owners; identities not recorded here. | PENDING |
| Commit and receipts | `core/combat/turn_commit.py:74-111,163-230,374-461`; `updates/update_character_info.py:2134,2681-2690` | FR-20 PR 2 | Firelight G2 bridge consumes the commit/receipt seam; Spatial S1 consumes Narrator event identity; changes in `core/combat/` remain SC-owned (`plans/v2-narrative-overview.md:168,183,188,191`). | FR-20 P1 orders PR1 identity -> PR2 envelope -> PR3 backfill. G2 requires G1, identity, and P1 PR1; SC owns combat-core edits (`plans/v2-fable-review.md:558-560,597`; overview `:188,191`). | Firelight receipt adaptation and SC combat bookkeeping converge on commit data. The `make_legacy_receipt_observer` call in `update_character_info.py:2681-2690` observes an LLM update call; it is not a gameplay commit receipt or event identity source (`event-envelope.md:39-46`). | Narrator P1/FR-20 PR 2, Firelight G2, and SC owners; identities not recorded here. | PENDING |
| Event store | `core/memory/memory_db.py:108-132` migration framework; `:138-235` entities/events/links; `:327-335` provenance; `:486-543` migration SQL and runner | FR-20 | Memory Pilot P1-P3 extend the same migration chain; no second chain. Spatial and Firelight event producers consume the shared event contract (`plans/v2-narrative-overview.md:168,185,194`). | Narrator P1 owns the first event chain. Pilot P1-P2 wait for Narrator P1; Pilot P3 waits for Narrator P2. Serialize changes in the one `memory.db` chain (`plans/v2-fable-review.md:557-560,598`; overview `:194,360-363`). | Parallel migrations conflict in the same `memory_db.py` chain. Pilot, Narrator, and later event producers must extend the one chain rather than introduce competing schema histories. | Narrator P1/FR-20 and Memory Pilot P1-P3 owners; identities not recorded here. | PENDING |
| Compression | `core/ai/conversation_compression.py:101`; `core/ai/chunked_compression_integration.py:26,113`; `core/ai/chunked_compression.py:102`; `core/ai/incremental_compression.py:28`; `core/ai/combat_compression_engine.py:103,211-229`; `utils/compression/agnostic_conglomerator.py:292`; `multi_pc_conversation_compressor.py:568-584`; `conversation_compressor_parallel.py:29`; `location_compressor.py:102`; `character_sheet_conversation_compressor.py:210` | Narrator P4 | FR-23 context views, Spatial S2 atlas, and Narrator P4 change the context/compression path; Firelight G4-G6 remove rule text. P0 logging is a measurement seam, not compression removal. | Overview order is P0 logging -> context views after SP3 and P0 baseline -> S2 atlas -> Narrator P4 stable prefix/Archivist replacement -> G4-G6 rule cutovers (`plans/v2-narrative-overview.md:442-460`). The two unused-module cleanup may be a separate small earlier change (`plans/v2-fable-review.md:599`). | Compression mechanisms share conversation history and prompt inputs. FR-16 also edits `utils/compression/multi_pc_conversation_compressor.py`; rebase before compression work. No removal is authorized by this table. | Narrator P4, context-view owner, Spatial S2, and Firelight cutover owners; identities not recorded here. | PENDING |
| Player web | `web/extensions/player/contracts.py:195-250,297-369,390-442`; `web/extensions/player/app.py:1032-1057`; `web/extensions/player/sync.py:63-139`; `web/frontend/src/player-protocol.ts:6-147`; `web/frontend/src/App.tsx:39`; `web/frontend/src/player-store.ts:25-42` | Network N | Spatial S4 and SC4 consume player-map/combat updates only through the Network protocol (`plans/v2-narrative-overview.md:187-188,410-414`). | Network N2 merges before S4; SC4 is later and consumes the same protocol. The Narrator branch stays out of `web/` until N2 merges (`plans/v2-fable-review.md:600,603-605`; overview `:206-210,316-328`). | Backend envelopes, sync cursors, and frontend protocol types are one versioned boundary. S4/SC4 must not create parallel player messages or bypass Network ownership. | Network N, Spatial S4, and SC4 owners; identities not recorded here. | PENDING |
| Host web | `web/web_interface.py:226` route import; `:474-476` player service state; `:519-523` host transcript publication; `:3558` save action; `:4059-4093` player-sharing service and route registration | Network N until N2 merges | Builder host changes coordinate with N; Spatial S4/SC4 use the Network protocol rather than creating a competing host/player path (`plans/v2-narrative-overview.md:327-341`). | Keep host changes with N through N2; Builder coordinates after/with Network ownership. Rebase other worktrees after each phase merge (`plans/v2-fable-review.md:601,603-605`; overview `:316-341`). | `web/web_interface.py` combines host routes, save actions, and player-sharing integration. Builder and Network changes can collide in this host surface; Narrator stays out of `web/` until N2. | Network N and Builder host owner; identities not recorded here. | PENDING |

## FR-16 rebase hazard

This is a rebase hazard note, not an extra section-8 source row. The local and
remote `feature/fr16-single-runtime-unification` refs exist, and the branch is
not an ancestor of `origin/main` at this audit (`git merge-base --is-ancestor`
exits 1). The FR-16 diff from the source baseline touches `main.py`,
`core/ai/action_handler.py`, `core/generators/combat_builder.py`, and
`core/combat/multi_pc/sync.py`, including the party-size behavior in
`normalize_multi_pc_roster`. It also touches `core/ai/conversation_utils.py`
and `utils/compression/multi_pc_conversation_compressor.py`, which overlap the
prompt/atlas and compression rows. In this checkout, the legacy
`core/managers/combat_state_sync.py:5-9` is a shim; the FR-16 sync change is
`core/combat/multi_pc/sync.py`.

| Hazard owner | Required rebase point | Reviewer role | Disposition |
| --- | --- | --- | --- |
| FR-16 | Merge FR-16 in Wave 1 before the FR-12 Part D baseline; rebase affected worktrees after the merge. | FR-16 owner and owners of the affected prompt/combat/compression seams; identities not recorded here. | PENDING |

## Merge-order sequence

1. **Wave 0:** reconcile the ledger/status/IDs and archive completed pilot
   changes; close Spatial SP4 as ordered. Do not infer approvals beyond those
   recorded in the review (`plans/v2-fable-review.md:551-552`).
2. **Wave 1:** main-checkout FR-10, FR-11, and FR-16 precede the FR-12
   documentation package. FR-12 A/B/C/E/F are documentation; its D baseline
   is after FR-11 and FR-16. Network N2 gate precedes N3
   (`plans/v2-fable-review.md:553-556`).
3. **Wave 2:** FR-23 Step 1 byte-identical seam -> Step 2 context views; FR-24
   atomic writes. Narrator P1 orders PR1 identity -> PR2 envelope -> PR3
   backfill. Spatial S1a follows SP4 and precedes S1b; G2 waits for G1,
   identity, and P1 PR1 (`plans/v2-fable-review.md:557-560`).
4. **Wave 3:** Network N4, Spatial S2a, Firelight G3, Narrator P2a -> P2b,
   and Memory Pilot P1-P2 follow their owning gates
   (`plans/v2-fable-review.md:561-563`).
5. **Wave 4+:** follow the owning plans. Rebase other worktrees after every
   phase merge; keep the Narrator branch out of `web/` until N2 merges; keep
   `core/combat/` changes with SC (`plans/v2-fable-review.md:603-605`;
   `plans/v2-narrative-overview.md:316-328`).

## Drift since the review

- No numeric source-line drift was found between the section-8 citations and
  the current checkout: runtime roots match source SHA
  `ce6fdccde2b5df38cfef94a85e4a1c4d04518189` exactly.
- `main.py:7511` is the start of current-area connected-ID resolution, not the
  final user-facing exits text. The connected-location data continues through
  `main.py:7566` and is rendered at `:7952-8011`.
- `main.py:4827-4930` classifies and removes atlas packets from the outbound
  Narrator payload. Atlas construction/insertion is in
  `core/ai/conversation_utils.py:856-883`.
- The review's `conversation_utils.py:575,856` omits the package prefix; the
  current path is `core/ai/conversation_utils.py`.
- `main.py:1577` is the validation consumer entry point. The prompt is loaded
  at `main.py:3082-3087` and inserted into the validation message list at
  `:2697-2725`.
- The FR-16 "sync" path is `core/combat/multi_pc/sync.py`; the current
  `core/managers/combat_state_sync.py` file is a legacy shim, not that
  implementation.

## Reproduction

Run from the repository root. Source SHA is
`ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.

```bash
git merge-base HEAD origin/main
git diff --quiet ce6fdccde2b5df38cfef94a85e4a1c4d04518189 HEAD -- core updates utils web main.py scripts

sed -n '591,601p' plans/v2-fable-review.md | rg -c '^\| (Party-size gates|Prompt assembly|Exits block and atlas|Validation prompt|Commit and receipts|Event store|Compression|Player web|Host web) \|'
rg -n 'owner|merge|review|disposition' plans/v2-narrator-p0/hotspot-seams.md

rg -n '^def get_ai_response|^def update_conversation_history|^def validate_ai_response|^def load_validation_prompt|^def _resolve_dm_note_connected_ids|connected_locations_str|Adjacent locations in this area' main.py core/ai/conversation_utils.py
rg -n '^def (new_turn_id|compute_applied_id|validate_combat_turn_commit_manifest|build_turn_receipt)|^def update_character_info|CREATE TABLE IF NOT EXISTS memory_events|CREATE TABLE IF NOT EXISTS memory_event_provenance|^def run_memory_migrations' core/combat/turn_commit.py updates/update_character_info.py core/memory/memory_db.py

git diff --name-only ce6fdccde2b5df38cfef94a85e4a1c4d04518189 feature/fr16-single-runtime-unification
git merge-base --is-ancestor feature/fr16-single-runtime-unification origin/main
```

Observed results: section-8 source check returned **9** rows; the runtime-root
diff was empty (exit 0); `git merge-base HEAD origin/main` returned the source
SHA; and FR-16 ancestry against `origin/main` returned exit 1 (not merged).
The FR-16 changed-file list confirms all four cited paths and the two additional
overlapping prompt/compression paths. The final `rg` command above is the
review-field comparison; it must show owner, merge, review, and disposition
material for the table, with every disposition still PENDING.
