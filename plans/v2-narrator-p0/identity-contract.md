# Narrator P0 Shared Identity Contract

Status: accepted by the Overseer as the starting position for Narrator P1,
Spatial S1, and Firelight G2. This is not a final cross-track signature and is
not a runtime schema or implementation authorization.

Source baseline: `ce6fdccde2b5df38cfef94a85e4a1c4d04518189`.

The MUST statements below were accepted as the starting position for Narrator
P1, Spatial S1, and Firelight G2 by the Overseer under the owner's standing
instruction, recorded in ruling
`neq-w1-fr16-control-fr12-inputs-20261130` on 2026-11-29T18:14:42Z. They describe
the recommended position in `plans/v2-fable-review.md:330-343`. This is not a
final cross-track signature: each track's own change MUST re-confirm or amend
this contract at its start.

## 1. Typed identity kinds

The Firelight G0 identity prerequisite explicitly names five host-ID kinds:
characters, items, places, quests, and condition instances. This list is
supported by `plans/v2-firelight-g0/design.md:139-153` and
`adrs/0033-firelight-rules-engine-under-python-host-authority.md:48-51`.
The local gap inventory cites the relevant pinned Firelight v0.1.0 docs:

| ID kind | Firelight source and local citation |
| --- | --- |
| Character | `Firelight docs/GRAMMAR.md`, "M1 grammar and semantics"; `plans/v2-firelight-g0/gap-inventory.md:37-44`. G0 requires IDs on PCs and sheet NPCs at `design.md:145-147`. |
| Item instance | `Firelight docs/DESIGN.md`, "Owner", and `docs/ITEM_CATALOG.md`, "Data contract" and "Host write-back"; `gap-inventory.md:72-88`. G0 requires a stable per-row item ID at `design.md:148-149`. |
| Place | `Firelight docs/WORLD_MAP.md`, "Setting up a world" and "The travel rule", and `docs/LOCATIONS.md`, "Why they left, and coming back"; `gap-inventory.md:163-173`. G0 names world-qualified place IDs at `design.md:150`. |
| Quest | `Firelight docs/QUESTS.md`, "Hosts with their own plot files"; `gap-inventory.md:174-180`. G0 names world-qualified quest IDs at `design.md:150`. |
| Condition instance | `Firelight docs/CHARACTER_STATS.md`, "Effects" and "Conditions", and `docs/TIMED_EFFECTS.md`, "The pieces"; `gap-inventory.md:127-139`. G0 requires world-qualified condition-instance IDs at `design.md:150`. |

Spatial S1 additionally requires module-qualified location and feature IDs;
features are a Spatial identity kind even though they are not a sixth Firelight
kind (`plans/v2-spatial.md:131-156`). Authored NPC and monster definitions
also need module scope under FR-12 B. G0 distinguishes sheetless area
NPCs/creatures, which can be occupants, from a recruited character, which must
become a Character (`plans/v2-firelight-g0/gap-inventory.md:163-173`). No
separate Firelight Monster ID kind is inferred here.

The pinned Firelight documentation is cited by the repository's G0 inventory;
there is no `third_party/firelight/docs/` tree in this checkout. The kind list
above is limited to the five kinds explicitly enumerated by G0/ADR-0033 and the
additional Spatial feature kind.

## 2. Proposed identity contract

### Contract layer (proposed MUSTs)

1. A canonical identity MUST be a typed, scoped identifier. Its logical key is
   `(kind, owner_scope, opaque_id)`. The exact serialized spelling is not
   selected by this draft.
2. An ID MUST be minted once by the Python-owned canonical writer, stored in
   its canonical owner record, and retained for that entity's lifetime. An ID
   MUST NOT be derived from a display name, filename, role, location, item
   label, or Firelight-local event ID.
3. Authored definitions and places MUST use module-qualified scope. This
   includes authored NPCs, monster definitions, items, locations, features,
   and quests. A PC or item/effect instance created in play MUST use
   campaign-instance scope. Role, name, and holder changes do not change an
   ID.
4. A canonical owner record is the Python-owned record that is authoritative
   for that entity kind. `party_tracker.json`, an encounter projection,
   `memory.db`, caches, and alias rows may reference an ID; they MUST NOT
   independently mint or replace it. This follows `AGENTS.md:100-101` and
   ADR-0033:35-51.
5. Authored records reused by multiple campaigns retain their module-scoped
   source ID. Runtime history and access MUST still be campaign-scoped; a
   module ID is not a campaign ID (`plans/v2-narrator.md:180-194`).
6. A campaign-created entity MUST keep the same campaign-scoped ID across
   saves, restores, module travel, and role changes. A campaign clone or
   imported campaign MUST NOT be treated as the original campaign without an
   explicit identity mapping.
7. The full identity key MUST be collision-safe within its kind and scope.
   Equal bare strings in different kinds or scopes are distinct; two records
   with the same complete key are a collision and MUST be rejected for
   explicit repair, never silently merged or overwritten.
8. A display name, legacy name, bare ID, source slug, or alias MUST resolve
   only within explicit kind and scope. Resolution MUST return exactly one
   canonical owner. Zero matches remain unresolved; multiple matches are
   ambiguous and MUST fail closed rather than select a first, newest, or
   "closest" match.
9. An alias index MAY map names and legacy IDs to canonical owner IDs. It
   MUST remain a rebuildable lookup aid, not the source of truth and not an
   authorization mechanism. Alias collisions are allowed in the index but
   MUST be surfaced as ambiguity.
10. A scope change or rename MUST update aliases/references without minting a
    replacement ID. A new ID is minted only for a genuinely new entity or
    where a legacy record has no ID and a unique canonical owner/source has
    first been resolved.

### Recommended canonical owner records

| Kind | Canonical owner record and scope (proposed) | Reference-only records |
| --- | --- | --- |
| Character (PC or sheet NPC) | The live character JSON record at `characters/<current-name>.json` owns `character_id`. An authored NPC begins with its authored ID in its module area record; when a character sheet is materialized, it carries that same ID into the character JSON. Authored NPC ID: module scope. A PC or NPC first created in play: campaign scope. | `party_tracker.json` owns roster/role membership, not character identity. Encounter creatures reference the Character ID; they do not replace it. |
| Item definition and item instance | An authored item definition is owned by its module-authored record and is module-scoped. Each actual item row/instance receives its own campaign-scoped ID in the canonical host item record. A carried item currently resides in a character JSON equipment row; the owner/custody record for shared storage or stock must be selected before G3. The ID follows the instance when it moves. | Display names, loot descriptions, and Firelight's owner/custody/wearer fields are not IDs. |
| Place and feature | The authored location and feature records in `modules/<module>/areas/*.json` own their module-scoped IDs. A map room uses the same place ID as a reference, not a second identity. A place/feature created in play is owned by the campaign spatial overlay/record proposed for S1. | `map_*.json` topology and audience projections reference these IDs. |
| Quest | The authored quest/plot-point record in `module_plot_BU.json` owns its module-scoped ID; the current `module_plot.json` status record carries that same ID. A quest created in play is campaign-scoped in its campaign plot record. | Party-level deprecated `activeQuests` entries are not a second owner. |
| Condition/effect instance | Each applied instance gets a campaign-scoped ID and is stored with the canonical record that owns its mechanical lifetime: character JSON for a persistent character condition, encounter file for an encounter-only condition. The same ID is retained if it moves between those records. A world-level effect needs an explicit campaign owner before implementation. | `modules/effects_tracker.json`, encounter snapshots, and event history may not mint a duplicate identity. The legacy effects tracker requires reconciliation before Firelight cutover. |
| Authored NPC/monster definition | The module area NPC record or `modules/<module>/monsters/<definition>.json` owns the module-scoped authored ID. A sheetless runtime creature remains an occupant unless G2 defines otherwise; promotion to a character follows the in-place rule below. | Spawned combatants and encounter names are references. |

The proposed owner boundaries preserve `character JSON`, `party_tracker`,
encounter files, and module areas as the current host canonical owners
(`AGENTS.md:100-101`; `plans/v2-firelight-g0/gap-inventory.md:8-15`).
`plans/v2-spatial.md:142-146` assigns runtime spatial overlay persistence to
the campaign side, while ADR-0034 is explicitly proposed only and is not
accepted implementation authority (`adrs/0034-spatial-authority-and-projections.md:34-35`).

### Alias index evaluation

`core/memory/memory_db.py:138-163` is structurally a candidate alias index:
`entities` stores an `entity_id`, display name and kind; `entity_aliases`
stores alias name/type/source rows pointing to an entity. Its unique constraint
is only `(entity_id, alias_name)` and its alias-name index is non-unique.
Neither table has a first-class module/campaign scope or canonical-owner path;
generic `metadata_json` does not enforce either.

The current code is not yet compliant with the proposed index-only role.
`core/memory/party_transition_memory.py:55-63,73-103` explicitly uses a
normalized display name as `entity_id`. `core/memory/memory_ingest.py:439-479`
normalizes party/NPC names into the `entity_id` and keys its temporary map by
that normalized name; `_upsert_entity` copies the value into `entities` and
adds the display name to `entity_aliases` (`:483-503`). The inspected core
references to `entity_aliases` are its DDL and these two insert paths; no
alias-resolution read path was found. Therefore these rows cannot be accepted
as canonical IDs. P1 must preserve/remap dependent memory links, roles, and
companion state from owner-record IDs before relying on them as an alias index.

## 3. Worked lifecycle cases

### Rename

Rename a character, place, feature, item, or quest by changing its display
name in the canonical owner record. Preserve the full identity key. Add the
old and new display strings as scoped aliases; do not mint an ID from either
string. A character filename may change because current storage uses a
normalized name (`updates/update_character_info.py:244-266`;
`utils/module_path_manager.py:92-105,205-210`); that path change is a storage
locator update, not an identity change. Update canonical references before the
old path is retired.

### In-place NPC-to-PC promotion

Promote an existing NPC in place, per ADR-0018: preserve `character_id`, append
the transition to `_tabletop_role_history`, and retain actor/witness-linked
leave/return memory (`adrs/0018-identity-first-role-lifecycle-continuity.md:11-20`).
Update role fields and party membership, not the entity identity. No new
character ID is minted. The committed role-transition event has its own event
identity; it is not a replacement character ID. If the legacy NPC has no ID,
resolve its unique authored module record first and mint/store one ID once
before promotion. If the source is ambiguous, stop for repair; do not infer
from the NPC's name.

### Module transition

Changing the active module does not mint new IDs for existing campaign
characters, item instances, applied condition instances, or campaign-created
quests. Authored locations, features, NPC definitions, monster definitions,
and quests in the destination module retain their own module-qualified IDs.
The campaign spatial overlay is keyed by campaign plus authored place ID.
Same-name or same-bare-ID records in different modules are distinct unless an
explicit owner-reviewed mapping says they represent one continuing entity.
That mapping is a reference/alias relation; it does not rewrite either
authored source ID. A module slug, folder name, or world name is not a campaign
identity (`plans/v2-narrator.md:182-194`).

## 4. Collision and legacy resolution rules

- The canonical comparison key is `(kind, scope, opaque_id)`, not the bare
  local string. A module-local `H01` in two modules is not a collision after
  qualification; treating both as global `H01` is an invalid lookup.
- A duplicate complete key in canonical owner records is a data-integrity
  failure. Do not auto-merge, overwrite, regenerate from the display name, or
  choose one by ordering. Preserve both records and require explicit repair.
- Duplicate display names and aliases are not identity collisions. They are
  ambiguous lookup inputs. Filter by the source owner and explicit scope first;
  if more than one target remains, return unresolved and request a canonical
  reference.
- Resolve a legacy bare ID from its authoritative source record and caller
  context first: module ID for authored data, campaign ID for play-created
  data. The alias index can provide candidates but cannot establish scope or
  authority. No match or multiple matches means no state mutation/event link.
- Resolve a legacy name only as a scoped alias, with an explicit kind. Do not
  use case-folded or filename-normalized equality as proof that two records
  are one entity. Historical names may remain aliases after rename.
- If a historic event lacks enough scope to resolve a bare ID/name uniquely,
  retain it as unresolved legacy evidence; do not fabricate a subject link or
  backfill identity from narrative text.
- The current character-combat identity helper case-folds display names
  (`core/combat/turn_commit.py:531-533`). It may detect same-name duplicates
  within one payload, but it is not a canonical ID resolver.

## 5. Current state at the baseline

The citations below are source file:line references at the stated baseline.
Character counts are a read-only scan of `characters/*.json`, excluding
filenames containing `backup` and `_BU.json` files: 26 canonical files, 6 with
a nonblank `character_id`, 20 without, and no duplicate `character_id` values
among those six. This is a repository census, not a migration result. Reproduce
it from the repository root with:

```sh
python3 - <<'PY'
import json
from collections import defaultdict
from pathlib import Path

files = [
    path for path in Path("characters").glob("*.json")
    if "backup" not in path.name.lower() and not path.name.endswith("_BU.json")
]
ids = defaultdict(list)
for path in files:
    data = json.loads(path.read_text())
    value = data.get("character_id")
    if isinstance(value, str) and value.strip():
        ids[value].append(path.as_posix())
with_id = sum(len(paths) for paths in ids.values())
duplicates = {key: paths for key, paths in ids.items() if len(paths) > 1}
print(len(files), with_id, len(files) - with_id, duplicates)
PY
```

| Kind | Current ID and owner evidence | Stable across rename today? | Collisions or gaps observed |
| --- | --- | --- | --- |
| Character | `character_id` is an optional string in `schemas/char_schema.json:455-457`, and is not in the required list at `:552-560`. `characters/blairen.json:358` and `characters/vitreol.json:383` show existing values. Character file paths use the normalized display name: `updates/update_character_info.py:244-266`; `utils/module_path_manager.py:92-105,205-210`. `ensure_stable_character_id` preserves an existing ID and mints a UUID when missing (`utils/pc_manager.py:368-378`); production web routes use it for true returns and promotion preview/apply (`web/routes/tabletop_party_routes.py:651-655,830-833,926-929`). | Not guaranteed. The helper retains or generates the ID in those paths, but filename and party references remain name-based and no rename contract updates them. | No duplicate values among six canonical files with IDs; 20 of 26 lack one. `party_tracker.json:11-30` contains `Scout Kira` and `scout kira`, which collide under case-insensitive name normalization. |
| Item definition/instance | Current character equipment rows use `item_name`, quantity and item traits, not an ID (`schemas/char_schema.json:260-306`); ammunition rows use name and quantity (`:308-318`). The Firelight gap inventory confirms name-based possession and requires stable IDs (`plans/v2-firelight-g0/gap-inventory.md:72-81`). | No stable item ID exists in this representation; rename/relabel is not identity-safe. | The character schema and canonical character-data scan contain no `item_id` or `instance_id` on equipment rows. Duplicate display names are allowed by the Firelight source cited at `gap-inventory.md:79-81`. |
| Place | `modules/Capture_Arena/areas/CTR001.json:2,9-18` has `areaId=CTR001` and `locationId=CA01`; its map carries `mapId=MAP_CTR001` and room `id=CA01` (`modules/Capture_Arena/map_CTR001.json:3-13`). | The IDs are separate from display names, but no rename/identity contract exists today. | IDs are bare/local. `H01` and `MAP_H_3` occur in both `modules/Murder_at_the_Drowning_Lass/map_HG001.json:2,7-22` and `modules/The_Garden_of_Demons/map_BO002.json:2,7-22`. |
| Feature | Area feature records currently have names/descriptions but no feature ID; for example `modules/Capture_Arena/areas/CTR001.json:29-34,69-78`. | No feature ID exists to preserve across rename. | No stable feature IDs are represented in this sample; names are not safe keys. |
| Quest | `module_plot.json` plot points and side quests use local `id` strings. `PP001` is present in both `modules/Capture_Arena/module_plot.json:4-12` and `modules/A_Pottsfield_Burial/module_plot.json:4-14`; `SQ001` appears at `:15-24` in the latter. `schemas/party_schema.json:123-147` marks `activeQuests` deprecated in favor of `module_plot.json`. | The ID is separate from title, but rename stability is not specified. | `PP001` is an observed cross-module bare-ID collision. Module scope is required even though current examples happen to be locally resolvable. |
| Condition/effect instance | Character schema effects are descriptive and have no instance ID (`schemas/char_schema.json:204-218,233-244`). Encounter conditions are strings (`schemas/encounter_schema.json:102-107`). The legacy effect writer creates `id = str(uuid.uuid4())[:8]` and stores it under a normalized character-name key in `modules/effects_tracker.json` (`updates/update_character_effects.py:36,255-301`). | The short effect ID persists only while that tracker row is retained; its parent lookup is name-keyed, so rename stability is not guaranteed. | No Firelight Condition ID is present in current character/encounter schemas. The runtime tracker file is not present in this checkout, so its ID collisions cannot be audited here; the writer does not establish a global scope or collision check. |
| Authored NPC/monster definition | Area NPC/creature entries and monster files are name-based; e.g. Warden Mira at `modules/Capture_Arena/areas/CTR001.json:97-104` and Goblin at `modules/Capture_Arena/monsters/goblin.json:1-8`. Firelight maps sheetless creatures to occupants; a recruited character becomes a Character (`gap-inventory.md:163-173`). | Not guaranteed; source names/filenames can change without a persistent definition ID. | Same names may occur in different modules. No separate Firelight Monster typed-ID requirement is listed by G0. |
| Encounter and party references (not additional Firelight ID kinds) | `party_tracker.json:3-30` stores member names and some source slugs/file refs. Encounter commit metadata has `encounter_id`, `turn_id`, and `applied_id` (`schemas/encounter_schema.json:25-50`); combatant rows use `name`, `type`, and string conditions, not character IDs (`:59-107`). Encounter paths use bare location ID plus encounter number (`utils/module_path_manager.py:245-252`). | Name references are not rename-safe. `encounter_id` is distinct from Character identity. | The duplicate `Scout Kira` entries above are unresolved by name alone. The path pattern has no module component; cross-module encounter filename collisions are possible, but none are claimed from this checkout. |
| Memory entities/aliases (lookup only by this contract) | DDL: `core/memory/memory_db.py:138-163`; name-derived IDs are written by `core/memory/memory_ingest.py:439-503` and `core/memory/party_transition_memory.py:55-103`. | No. Current `entity_id` generation from normalized display names changes on rename and may conflate same names. | The schema has no explicit scope/owner columns, and alias names are non-unique. The current name-derived ID behavior conflicts with this proposed contract and requires a later migration. |

## 6. Open decisions

1. Select the serialized ID format and define whether module scope includes a
   stable module identity, authored asset version, or both. Preserve identity
   when a module revision is an edit to the same entity.
2. Decide how existing character IDs are audited and retained. Several values
   are human-readable/name-like, but their minting history is unverified; the
   proposed rule treats any retained value as opaque and never recreates it
   from a current name. Define one-time minting for missing IDs before P1.
3. Define how a reusable module-authored NPC ID maps to a campaign's runtime
   Character identity, including NPCs represented in multiple modules and
   clone/import semantics. Preserve ADR-0018's in-place role identity without
   allowing campaign histories to leak across instances. Names or matching
   bare IDs alone cannot perform this mapping.
4. Select the canonical host item owner for unheld items, storage, trade stock,
   and item transfers. Keep item definition identity separate from each
   Firelight item instance ID.
5. Select and migrate the canonical owner for character, encounter, and
   world-level condition/effect instances. Reconcile the character schema,
   encounter strings, and legacy name-keyed effects tracker before G5.
6. Specify the authored feature ID field and how area/map records share one
   owner/reference relationship for Spatial S1.
7. Define the scoped alias-index read API and its migration from current
   name-derived `entities.entity_id` values while preserving memory links,
   roles, companion state, and historical event references.
8. Define the operator/user repair path for ambiguous legacy names or bare IDs.
   The contract outcome is fail-closed; presentation and repair tooling remain
   unselected.
9. Confirm with Firelight G2 whether any typed identity beyond the five kinds
   explicitly named by G0 is required for occupants or other families.
10. Define how Firelight's "world-qualified" place, quest, and condition IDs
    map to module-qualified authored IDs and campaign-qualified runtime IDs.
    A world name or module slug alone is not a campaign identity.

## 7. Starting-position acceptance and required track confirmation

The Overseer accepted this contract as the starting position for the three
tracks under the owner's standing instruction. The tracks do not yet have
separate owners. This acceptance is not a final cross-track signature; each
track's own change MUST re-confirm or amend this contract at its start.

| Reviewer role | Reviewer identity | Disposition | Date | Required track follow-up |
| --- | --- | --- | --- | --- |
| Narrator P1 | reviewer = Overseer (on behalf of the owner; no separate track owner exists yet) | disposition = ACCEPTED as starting position | date = 2026-11-29T18:14:42Z | The Narrator P1 change MUST re-confirm or amend this contract at its start. |
| Spatial S1 | reviewer = Overseer (on behalf of the owner; no separate track owner exists yet) | disposition = ACCEPTED as starting position | date = 2026-11-29T18:14:42Z | The Spatial S1 change MUST re-confirm or amend this contract at its start. |
| Firelight G2 | reviewer = Overseer (on behalf of the owner; no separate track owner exists yet) | disposition = ACCEPTED as starting position | date = 2026-11-29T18:14:42Z | The Firelight G2 change MUST re-confirm or amend this contract at its start. |

## Reproduction

Commands below were rerun from the repository root. The merge base is
`ce6fdccde2b5df38cfef94a85e4a1c4d04518189`, and the tracked identity source
paths used by these scans match that baseline. Counts refer to this baseline
source tree. The Task 1.3 whole-file `rg` ran before this section was appended;
its recorded count is for the identity draft without this reproduction log.

### Character ID census

Command:

```sh
python3 - <<'PY'
import json
from collections import defaultdict
from pathlib import Path
files = [p for p in Path('characters').glob('*.json') if 'backup' not in p.name.lower() and not p.name.endswith('_BU.json')]
ids = defaultdict(list)
for path in files:
    data = json.loads(path.read_text())
    value = data.get('character_id')
    if isinstance(value, str) and value.strip():
        ids[value].append(path.as_posix())
with_id = sum(len(paths) for paths in ids.values())
duplicates = {key: paths for key, paths in ids.items() if len(paths) > 1}
print(len(files), with_id, len(files) - with_id, duplicates)
PY
```

Recorded output:

```text
26 6 20 {}
```

### Cross-module bare-ID search

This reports file occurrences and distinct modules. Backup and `_BU` maps are
excluded; quest IDs are read from live `module_plot.json` files.

Command:

```sh
python3 - <<'PY'
import json
from collections import defaultdict
from pathlib import Path
maps = [p for p in Path('modules').glob('*/map_*.json') if '_BU' not in p.name and 'backup' not in p.name.lower()]
for label, key in [('room_id', 'H01'), ('map_id', 'MAP_H_3')]:
    matches = defaultdict(list)
    for path in maps:
        data = json.loads(path.read_text())
        found = data.get('mapId') == key if label == 'map_id' else any(isinstance(row, dict) and row.get('id') == key for row in data.get('rooms', []))
        if found:
            matches[path.parent.name].append(path.as_posix())
    print(f'{label}={key} files={sum(map(len, matches.values()))} modules={len(matches)}')
    for module, paths in sorted(matches.items()):
        print(f'  {module}: {len(paths)}; {paths[0]}')
plots = defaultdict(list)
for path in Path('modules').glob('*/module_plot.json'):
    data = json.loads(path.read_text())
    if any(isinstance(row, dict) and row.get('id') == 'PP001' for row in data.get('plotPoints', [])):
        plots[path.parent.name].append(path.as_posix())
print(f'plot_id=PP001 files={sum(map(len, plots.values()))} modules={len(plots)}')
for module, paths in sorted(plots.items()):
    print(f'  {module}: {len(paths)}; {paths[0]}')
PY
```

Recorded output:

```text
room_id=H01 files=12 modules=2
  Murder_at_the_Drowning_Lass: 8; modules/Murder_at_the_Drowning_Lass/map_OKR001.json
  The_Garden_of_Demons: 4; modules/The_Garden_of_Demons/map_BO002.json
map_id=MAP_H_3 files=15 modules=3
  Murder_at_the_Drowning_Lass: 8; modules/Murder_at_the_Drowning_Lass/map_OKR001.json
  The_Garden_of_Demons: 4; modules/The_Garden_of_Demons/map_BO002.json
  Xhalruuns_Masquerade: 3; modules/Xhalruuns_Masquerade/map_TSU001.json
plot_id=PP001 files=14 modules=14
  A_Pottsfield_Burial: 1; modules/A_Pottsfield_Burial/module_plot.json
  Capture_Arena: 1; modules/Capture_Arena/module_plot.json
  Into_the_Deepvault: 1; modules/Into_the_Deepvault/module_plot.json
  Keep_of_Doom: 1; modules/Keep_of_Doom/module_plot.json
  Murder_at_the_Drowning_Lass: 1; modules/Murder_at_the_Drowning_Lass/module_plot.json
  Night_of_the_Restless_Dead: 1; modules/Night_of_the_Restless_Dead/module_plot.json
  The_Ancients_Lab: 1; modules/The_Ancients_Lab/module_plot.json
  The_Garden_of_Demons: 1; modules/The_Garden_of_Demons/module_plot.json
  The_Hidden_City_of_Numillian: 1; modules/The_Hidden_City_of_Numillian/module_plot.json
  The_Hidden_City_of_Numillian_v1: 1; modules/The_Hidden_City_of_Numillian_v1/module_plot.json
  The_Pumpkin_Kings_Curse: 1; modules/The_Pumpkin_Kings_Curse/module_plot.json
  The_Thornwood_Watch: 1; modules/The_Thornwood_Watch/module_plot.json
  Well_of_Ruin: 1; modules/Well_of_Ruin/module_plot.json
  Xhalruuns_Masquerade: 1; modules/Xhalruuns_Masquerade/module_plot.json
```

The character census matches the count already recorded above. The earlier
collision notes gave example files but no totals; this rerun finds 12 H01 map
files in 2 modules, 15 MAP_H_3 map files in 3 modules, and PP001 in 14 live
module plots. The examples cited in the baseline table remain present.

### `entities` and `entity_aliases` schema greps

Commands:

```sh
rg -n -A12 'CREATE TABLE IF NOT EXISTS entities' core/memory/memory_db.py
rg -n -A12 'CREATE TABLE IF NOT EXISTS entity_aliases' core/memory/memory_db.py
```

Recorded output for `entities`:

```text
138:CREATE TABLE IF NOT EXISTS entities (
139-    entity_id TEXT PRIMARY KEY,
140-    display_name TEXT NOT NULL,
141-    entity_kind TEXT NOT NULL,
142-    is_retired INTEGER NOT NULL DEFAULT 0,
143-    created_at TEXT NOT NULL,
144-    updated_at TEXT NOT NULL,
145-    metadata_json TEXT
146-);
147-
148-CREATE INDEX IF NOT EXISTS idx_entities_kind_name
149-    ON entities(entity_kind, display_name);
150-
```

Recorded output for `entity_aliases`:

```text
151:CREATE TABLE IF NOT EXISTS entity_aliases (
152-    alias_id INTEGER PRIMARY KEY AUTOINCREMENT,
153-    entity_id TEXT NOT NULL,
154-    alias_name TEXT NOT NULL,
155-    alias_type TEXT NOT NULL DEFAULT 'name',
156-    source TEXT NOT NULL DEFAULT 'system',
157-    created_at TEXT NOT NULL,
158-    UNIQUE(entity_id, alias_name),
159-    FOREIGN KEY(entity_id) REFERENCES entities(entity_id) ON DELETE CASCADE
160-);
161-
162-CREATE INDEX IF NOT EXISTS idx_entity_alias_name
163-    ON entity_aliases(alias_name);
```

### Stable character ID call-site grep

Command:

```sh
rg -n 'ensure_stable_character_id' --glob '*.py' .
```

Recorded output (6 matches):

```text
./web/routes/tabletop_party_routes.py:655:                    pc_manager.ensure_stable_character_id(char_data)
./web/routes/tabletop_party_routes.py:832:            pc_manager.ensure_stable_character_id(preview_data)
./web/routes/tabletop_party_routes.py:928:            pc_manager.ensure_stable_character_id(updated_data)
./utils/pc_manager.py:368:def ensure_stable_character_id(character_data: Dict[str, Any]) -> Dict[str, Any]:
./scripts/test_pc_image_create_mvp.py:2137:        from utils.pc_manager import ensure_stable_character_id, normalize_character_role_fields
./scripts/test_pc_image_create_mvp.py:2153:        ensure_stable_character_id(updated)
```

### Task 1.3 required-case grep

Command:

```sh
rg -n 'character|item|place|quest|condition|rename|promotion|module|Narrator P1|Spatial S1|Firelight G2|disposition' plans/v2-narrator-p0/identity-contract.md
```

The command returned 88 matching lines in the draft before this Reproduction
section was appended. The same expression counted those lines with:

```sh
rg -c 'character|item|place|quest|condition|rename|promotion|module|Narrator P1|Spatial S1|Firelight G2|disposition' plans/v2-narrator-p0/identity-contract.md
```

Recorded output:

```text
88
```
