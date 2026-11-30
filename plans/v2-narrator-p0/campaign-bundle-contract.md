# Narrator P0 Campaign Bundle and Manifest Contract

Status: P0 documentary contract. This records required bundle content and
compares it with current save/archive behavior; it does not define a final JSON
schema or authorize runtime changes.

Source baseline: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`. The cited source
files were inspected at this baseline. Field labels below are semantic labels
for this inventory, not a selection of final serialized key spellings.

## Contract layer

1. The Narrator campaign bundle MUST extend the existing Save/export manifest
   and archive, not create a separate manual memory-backup workflow
   (`plans/v2-narrator.md:472-483`).
2. The bundle MUST carry the canonical state, memory snapshot, committed-event
   evidence, session timeline/lineage, campaign summaries, identity mappings,
   schema/version stamps, and an integrity hash for every bundled artifact.
   Each entry MUST identify the artifact path and its hash. The exact manifest
   encoding and hash algorithm remain open.
3. The cut MUST be consistent across canonical state and memory/projections.
   It MUST record the evidence high-water marks and lineage needed to identify
   that cut. The implementation must use either a short snapshot barrier or a
   versioned cut; P2 still chooses a verified scoped snapshot/export or
   deterministic replay (`plans/v2-narrator.md:477-498`).
4. A P2a manifest MUST contain bank-registry and ingestion fields that can be
   empty until P2b. Their empty state MUST NOT claim that the P2b service or
   ingestion work has completed (`plans/v2-fable-review.md:526-534`).
5. Export MUST be portable to a clean server: it MUST NOT require developer
   paths, provider secrets, the original Hindsight bank installation, or a
   global database dump containing other campaigns
   (`plans/v2-narrator.md:484-487`).
6. Restore/import MUST establish the active effective timeline generation
   before narration or worker publication and MUST fence work and cached
   projections from discarded generations. Campaign A -> B -> A switching
   MUST preserve independent state and prevent late work from crossing scopes
   (`plans/v2-narrator.md:182-194,212-222,488-509`).
7. A required archive or memory-package failure MUST be reported as failed or
   incomplete, never as a successful campaign export
   (`plans/v2-narrator.md:512-513`; `openspec/specs/campaign-save-zip-portability/spec.md:27-32`).

## Manifest field inventory

`Empty until P2b = No` means the field is not one of the two P2b-deferred
placeholders; the field is required in the P2a bundle. It does not mean that
the current runtime already implements it. The paths in the last column are
the current source or closest existing record, not claims that a standalone
bundle artifact already exists.

| Manifest field (semantic label) | Required bundle content | Where it lives today (file:line) | Empty until P2b |
| --- | --- | --- | --- |
| `campaign_scope` | Stable campaign-instance identity and authored module references, distinct from a module slug or world name. | `core/managers/campaign_manager.py:90-132` stores campaign name/current module/version; `updates/save_game_manager.py:407-465` stamps save/module identity. No stable campaign-instance ID is defined there. The target hierarchy is `plans/v2-narrator.md:180-194`. | No |
| `canonical_state` | Canonical state files and their bundle-relative paths. Include all campaign runtime state required by the existing save inclusion policy and the additional Narrator runtime inventory. | `AGENTS.md:100-101` names character JSON, `party_tracker.json`, and encounter files as canonical owners. Current save inputs are enumerated in `updates/save_game_manager.py:209-272`; campaign-wide archive additions are selected at `:646-735`. | No |
| `memory_snapshot` | A verified, campaign-scoped memory snapshot or source inputs sufficient to reconstruct it, with snapshot/cut identity. Do not export unrelated campaigns from a global DB. | Live DB: `core/memory/memory_db.py:24`. Save package copy and manifest: `core/memory/memory_portability.py:67-121`; save export and post-diary refresh: `updates/save_game_manager.py:543-567,991-1017`. The existing exporter copies the whole supplied DB and is not a campaign-scope selector. | No |
| `event_log` | Recoverable committed source events through the bundle cut, with event identity and a high-water mark. Memory summaries are not a replacement for source events. | The nearest memory record is `memory_events` in `data/memory.db` (`core/memory/memory_db.py:198-235`). Combat turn commit manifests and receipts are validated at `core/combat/turn_commit.py:163-230` and are stored with encounter state. There is no unified standalone campaign `event_log.json` in the current save format. | No |
| `session_timeline` | Session/timeline references, save lineage, effective generation, and transcript/event coverage boundary for the bundle cut. | Current save lineage is in `save_metadata.json` (`updates/save_game_manager.py:407-467`); restore context is `modules/conversation_history/restore_context.json` (`updates/save_game_manager.py:99,891-905`). Session diary state/coverage is in SQLite (`core/memory/memory_db.py:419-459`); live conversation history is `modules/conversation_history/conversation_history.json` (`main.py:228,4786-4813`). No single `session_timeline` artifact exists. | No |
| `campaign_summaries` | Campaign/module summaries, with source and scope references; retain raw histories as source evidence. | `modules/campaign_summaries/` and `modules/campaign_archives/` are managed by `core/managers/campaign_manager.py:90-96,223-242,348-383,633-670`; the save archive includes these directories at `updates/save_game_manager.py:682-735`. | No |
| `identity_maps` | Canonical typed IDs and mappings needed to resolve identities across the bundled campaign and its authored modules. Aliases are lookup data, not identity authority. | Current entity IDs and alias rows are in `data/memory.db` (`core/memory/memory_db.py:138-163`); canonical owners remain character and game-state records (`AGENTS.md:100-101`). No standalone campaign identity-map artifact is implemented. | No |
| `schema_version` | Bundle schema/version plus version stamps for included formats, sufficient to validate before restore. | Save format stamp: `updates/save_game_manager.py:442-465`. Memory package stamp: `core/memory/memory_portability.py:24,107-116`. Combat commit schema version: `core/combat/turn_commit.py:182-230`. These are separate format versions, not one bundle schema. | No |
| `hashes` | Integrity hash for every bundled artifact, indexed by its bundle-relative path. | Current SHA-256 calculation and validation cover the memory DB artifact only (`core/memory/memory_portability.py:31-36,106-116,149-171`). No campaign-wide per-artifact hash manifest is implemented. | No |
| `bank_registry` | Campaign-scoped registry/generation metadata when available. | Planned runtime ownership is `plans/v2-narrator.md:196-208,477-498`; no current bank registry artifact was found in the inspected save, memory, campaign-manager, or route paths. | Yes |
| `ingestion` | Campaign-scoped ingestion progress through the bundle cut when available. | The plan requires progress to be captured with the cut at `plans/v2-narrator.md:477-483`; no current bundle ingestion-progress artifact was found in the inspected save, memory, campaign-manager, or route paths. | Yes |

The plan requires a stable campaign-instance ID and effective memory
generation; the current `modules/campaign.json` record and save `worldline_id`
are not evidence that either identity is already implemented as a campaign
scope (`plans/v2-narrator.md:180-194`; `updates/save_game_manager.py:442-465`).

## Current save, export, load, and switch behavior

### Current behavior

- **Save:** `SaveGameManager.create_save_game` writes a `save_metadata.json`
  record and copies selected global/current-module files to
  `modules/<module>/saved_games/save_<timestamp>/`
  (`updates/save_game_manager.py:907-989`). When memory parity is enabled and
  `data/memory.db` exists, it exports `memory_db_package/` on every save mode.
  It confirms a diary checkpoint afterward and refreshes the package after a
  successful checkpoint (`:991-1025`). The save API takes `description` and
  `save_mode`; it does not expose a `--force-snapshot` argument
  (`:907-916`).
- **Export:** A full save creates a ZIP under the repository-root
  `archive_exports/`; the archive carries the save folder, its memory package,
  campaign-global files, campaign conversation archives, and campaign
  summaries (`updates/save_game_manager.py:101-149,646-860`). The web action
  `saveGame` triggers this ZIP for `save_mode=full` and reports archive
  generation failure instead of false success
  (`web/web_interface.py:3558-3618`). Current metadata consists of
  `save_metadata.json` and the memory package's `manifest.json`; no unified
  Narrator campaign-bundle manifest is generated.
- **Load/restore:** The web actions list module saves/archive ZIPs and route
  folder/archive restore (`web/web_interface.py:3536-3556,3622-3664`).
  Restore validates the memory package before mutation, restores files, imports
  the DB through the managed path, and writes restore lineage context
  (`updates/save_game_manager.py:569-616,1097-1134,1594-1745`). Archive restore
  validates, stages, then delegates to global folder restore
  (`:1483-1539`).
- **Campaign state and module travel:** `modules/campaign.json` is loaded or
  initialized by `CampaignManager`; it stores progression fields such as
  `campaignName`, `currentModule`, completed/available modules, and `version`
  (`core/managers/campaign_manager.py:90-132`). Module transition updates
  `currentModule` and saves that record (`:780-790`). This is module travel
  inside the current campaign, not sequential independent campaign-instance
  switching.

### Required Narrator behavior

The P2 manifest extends the existing save/archive flow. It captures canonical
state, local evidence high-water marks, lineage, agendas, packet revisions,
bank registry/generation, and ingestion progress in one consistent cut
(`plans/v2-narrator.md:477-483`). Restore establishes a new effective
generation immediately, then fences jobs/caches from the discarded generation
(`:487-491`). P2 must choose between verified scoped snapshot/export and
deterministic replay through the saved cut; it must also define resume-versus-
clone semantics, conflict handling, legacy no-future-leak policy, and
clean-server import (`:492-513`).

## Timeline fencing and snapshot rule

The required fence is about campaign and timeline-generation identity, not a
timestamp comparison invented by this document. Every runtime path carries
campaign, timeline-generation, and perspective identity
(`plans/v2-narrator.md:156-157`). A save must capture canonical/local evidence
high-water marks and lineage consistently using a short snapshot barrier or
versioned cut (`:477-483`). A restore/import/reset must establish the effective
generation before narration or worker publication; stale workers, caches, and
projections may not update the restored campaign (`:487-491,507-509`).

Today, `memory_events.event_ts` and `created_at` are stored in SQLite
(`core/memory/memory_db.py:198-215`), session diary rows have source event
bounds (`:419-459`), and save lineage is written to `save_metadata.json`
(`updates/save_game_manager.py:442-465`). Restore context marks a pending
worldline fork, while the new worldline is assigned on the first subsequent
save (`:891-905,469-493`); this is save-lineage behavior, not the required
immediate Narrator generation fence.

The current memory package is a file copy of `data/memory.db`, exported during
save and optionally refreshed after diary confirmation. Existing code does not
define an atomic cross-file snapshot barrier or a forced-snapshot CLI flag. The
campaign-level snapshot method (scoped snapshot/export versus source replay),
exact cut representation, timestamp/order constraints, and high-water-mark
fields remain open. The source plans do not require a snapshot timestamp to be
strictly greater than every event timestamp.

## FR-33 P2a confirmation

**YES.** The proposed P2a manifest can carry both bank-registry and ingestion
fields empty until P2b. `plans/v2-narrator.md:477-483` requires the save cut to
record bank registry/generation and ingestion progress consistently, while
`plans/v2-fable-review.md:526-534` explicitly requires FR-12 to confirm empty
P2a fields before the P2b service exists; the review says to drop the package
only if that confirmation cannot be made. This contract confirms it.

The presence of both semantic fields and the fact that they may be empty are
in scope. Their final JSON property spellings and whether an empty value is
encoded as `[]`, `{}`, `null`, or another representation are not specified by
those sources and remain open. P2a must not claim P2b data, service
availability, or ingestion completion.

| Manifest field | Empty until P2b |
| --- | --- |
| `campaign_scope` | No |
| `canonical_state` | No |
| `memory_snapshot` | No |
| `event_log` | No |
| `session_timeline` | No |
| `campaign_summaries` | No |
| `identity_maps` | No |
| `schema_version` | No |
| `hashes` | No |
| `bank_registry` | Yes |
| `ingestion` | Yes |

## Open decisions and unverifiable items

- Exact campaign-bundle manifest schema, serialized key spellings, manifest
  path/name, and whether it nests or replaces `save_metadata.json`.
- The JSON type/value for empty P2a `bank_registry` and `ingestion`; when and
  how P2b populates them.
- The campaign-level snapshot-versus-replay choice, cut/barrier mechanism,
  high-water-mark representation, and event/session ordering constraints.
- Campaign-instance identity and clone/import mapping, including whether and
  how existing `modules/campaign.json` and save identifiers are extended.
- The portable per-campaign memory representation; current package export
  copies the whole supplied DB and does not select one campaign.
- Event-log, session-timeline, and identity-map standalone formats/locations;
  the closest current sources are spread across SQLite, encounter manifests,
  conversation files, save metadata, and canonical owner files.
- The hash algorithm for the campaign bundle and whether every non-DB artifact
  is hashed. Current SHA-256 evidence applies only to the memory package DB.
- No current campaign-instance switch API, P2 Hindsight bank registry, or
  ingestion-progress artifact was located in the inspected `utils/`,
  `core/managers/`, `web/routes/`, save-manager, and memory paths. Current
  module transition and current save restore are not substitutes for A/B/A
  campaign switching.

## Source contracts consulted

- `adrs/0018-identity-first-role-lifecycle-continuity.md:11-20` requires
  in-place role changes preserving `character_id` and recording role history.
- `adrs/0019-memory-portability-and-source-gated-backfill-safety-contract.md:11-20`
  requires validated memory packages and non-destructive import defaults.
- `adrs/0029-archive-save-restore-portability-and-routing-contract.md:11-20`
  requires portable archive artifacts, preflight validation, staging, and
  delegation to the core restore flow.
- `openspec/specs/memory-save-restore-parity/spec.md:7-39,49-56` requires a
  memory package at the save boundary and rejects corrupt-package restore.
- `openspec/specs/memory-db-portability/spec.md:7-37` requires schema/hash
  validation and safe import behavior.
- `openspec/specs/memory-worldline-branching/spec.md:7-35` defines save
  lineage and first-save-after-restore fork behavior.
- `openspec/specs/campaign-save-zip-portability/spec.md:6-32` defines full-save
  ZIP creation, memory-package inclusion, multi-module coverage, and fail-closed
  archive creation.
- `openspec/specs/campaign-save-global-index/spec.md:6-25` defines global
  discovery and ordering across module save folders.
- `openspec/specs/campaign-archive-root-export/spec.md:6-28` defines the
  repository-root ZIP export location and preserves essential-save behavior.
- `openspec/specs/campaign-zip-import-restore/spec.md:6-35` defines validated
  ZIP staging and compatibility with folder restore.
- `openspec/specs/campaign-restore-routing/spec.md:6-25` defines validated
  cross-module save restore routing.

## Reproduction

Source SHA: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.

Commands used:

```bash
git merge-base HEAD origin/main
git status --short --branch
rg -n 'bank|ingestion|P2a|P2b' plans/v2-narrator.md plans/v2-fable-review.md plans/v2-narrator-p0/campaign-bundle-contract.md
rg -n 'bank|ingestion|P2a|P2b' plans/v2-narrator.md plans/v2-fable-review.md plans/v2-narrator-p0/campaign-bundle-contract.md | awk -F: '{ counts[$1]++; total++ } END { for (file in counts) printf "%s: %d matching lines\n", file, counts[file]; printf "TOTAL: %d matching lines\n", total }'
rg -n 'campaign.?switch|switch.?campaign|export.?campaign|import.?campaign|SaveGameManager|create_save_game|restore_save_game' utils core/managers web/routes --glob '*.py'
rg -n -i 'bank_registry|ingestion_progress|bank registry|ingestion progress' utils core/managers web/routes updates core/memory --glob '*.py' --glob '*.json'
rg --files utils core/managers web/routes updates core/memory modules | rg -i 'event[_-]?log|session[_-]?timeline|identity[_-]?maps?|campaign.*manifest'
```

Results: merge-base was `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`;
`git status` showed five pre-existing untracked relay/watcher paths before
this task's edits. The term search found 27 matching lines in
`plans/v2-narrator.md`, 5 in `plans/v2-fable-review.md`, and 27 in this
deliverable (59 total). The campaign-instance switch API search found 0
matches in the searched Python roots. The deferred-field implementation search
and standalone bundle artifact filename search both returned 0 matches in
their searched roots.

Verification commands and results:

```bash
python3 scripts/check_ascii_compliance.py --summary-only
python3 -c 'from pathlib import Path; roots=[Path("openspec/changes/narrator-p0-contracts"), Path("plans/v2-narrator-p0")]; files=[f for root in roots for f in [*root.glob("*.md"), *root.glob("specs/**/*.md")]]; bad=[f"{f}:{i}" for f in files for i,line in enumerate(f.read_bytes().splitlines(),1) if any(b > 127 for b in line)]; print("\n".join(bad) if bad else "ASCII_OK"); raise SystemExit(bool(bad))'
OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate narrator-p0-contracts --strict
git diff --check
```

Results: ASCII compliance scanned 1,044 source files with 0 violations; the
OpenSpec/planning Markdown scan returned `ASCII_OK`; strict OpenSpec validation
reported that the change is valid; and `git diff --check` reported no
whitespace errors.
