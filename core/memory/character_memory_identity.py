# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Resolve memory identities against live campaign character sheets."""

import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

from core.memory.memory_db import DEFAULT_MEMORY_DB_PATH, resolve_entity_id
from utils.campaign_identity import get_campaign_instance_id, get_or_create_campaign_instance_id
from utils.character_identity import normalize_character_name
from utils.character_state_hygiene import is_mechanically_dead
from utils.enhanced_logger import warning
from utils.file_operations import safe_read_json
from utils.pc_manager import get_or_create_character_id


def party_character_names(tracker: Dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Yield roster labels and roles; the roster does not establish identity."""
    for name in tracker.get("partyMembers", []) or []:
        if isinstance(name, str) and name.strip():
            yield name, "player"
    for entry in tracker.get("partyNPCs", []) or []:
        name = entry.get("name") if isinstance(entry, dict) else entry
        if isinstance(name, str) and name.strip():
            yield name, "npc_companion"


class CharacterOwners:
    """A per-operation inventory of live sheets (not module NPC templates)."""

    def __init__(self) -> None:
        self.names: Dict[str, list[Path]] = defaultdict(list)
        self.ids: Dict[Path, str] = {}
        self.id_counts: Counter[str] = Counter()
        self.display_names_by_id: Dict[str, str] = {}
        self._dead_by_id: Dict[str, bool] = {}
        self.sheet_roles: Dict[Path, str] = {}
        self.scope = get_campaign_instance_id()
        for path in sorted(Path("characters").glob("*.json")):
            if ".backup" in path.name or ".bak" in path.name or path.is_symlink() or not path.is_file():
                continue
            data = safe_read_json(path)
            if not isinstance(data, dict):
                continue
            name, opaque_id = data.get("name"), data.get("character_id")
            label = normalize_character_name(name) if isinstance(name, str) else ""
            if label:
                self.names[label].append(path)
                roles = (data.get(key) for key in ("character_role", "character_type", "type"))
                markers = {value.strip().lower() for value in roles if isinstance(value, str)}
                if markers & {"player", "pc"}:
                    self.sheet_roles[path] = "player"
                elif "npc" in markers:
                    self.sheet_roles[path] = "npc"
            if isinstance(opaque_id, str) and opaque_id.strip():
                self.ids[path] = opaque_id
                self.id_counts[opaque_id] += 1
                self._dead_by_id[opaque_id] = is_mechanically_dead(data)
                if label:
                    self.display_names_by_id[opaque_id] = name

    def current_life_state(self, opaque_id: str) -> str:
        """Read current mechanical life state only from an unambiguous live sheet."""
        if self.id_counts[opaque_id] != 1 or opaque_id not in self._dead_by_id:
            return "unknown"
        return "dead" if self._dead_by_id[opaque_id] else "alive"

    def _identity(self, path: Path, create: bool) -> Optional[tuple[str, str]]:
        opaque_id = self.ids.get(path)
        if create:
            self.scope = self.scope or get_or_create_campaign_instance_id()
            if self.scope and not opaque_id:
                opaque_id = get_or_create_character_id(str(path))
                if opaque_id:
                    self.ids[path] = opaque_id
                    self.id_counts[opaque_id] += 1
        if not self.scope or not opaque_id or self.id_counts[opaque_id] != 1:
            return None
        return self.scope, opaque_id

    def resolve_named_reference(self, name: str) -> tuple[str, str | None] | None:
        """Resolve a full display name or its normalized key to one existing owner."""
        paths = self.names.get(normalize_character_name(name), [])
        if len(paths) != 1:
            return None
        path = paths[0]
        identity = self._identity(path, create=False)
        if identity is None:
            return None
        opaque_id = identity[1]
        return opaque_id, self.sheet_roles.get(path)

    def resolve(self, conn: sqlite3.Connection, name: str, *, create: bool = False) -> Optional[str]:
        """A label must identify exactly one sheet before its typed ID is used."""
        if not isinstance(name, str):
            return None
        paths = self.names.get(normalize_character_name(name), [])
        identity = self._identity(paths[0], create) if len(paths) == 1 else None
        if identity is None:
            return None
        return resolve_entity_id(
            conn, entity_kind="character", owner_scope=identity[0], opaque_id=identity[1],
            display_name=name if create else None,
        )

    def resolve_opaque(self, conn: sqlite3.Connection, owner_scope: str, opaque_id: str) -> Optional[str]:
        """Resolve a canonical character reference, without minting or matching by label."""
        if owner_scope != self.scope or self.id_counts[opaque_id] != 1:
            return None
        return resolve_entity_id(
            conn, entity_kind="character", owner_scope=owner_scope, opaque_id=opaque_id,
            display_name=self.display_names_by_id.get(opaque_id),
        )

    def link_legacy_rows(self, conn: sqlite3.Connection) -> Dict[str, Any]:
        """Attach only one-to-one sheet matches, preserving all local row keys."""
        unresolved: Dict[str, str] = {}
        rows = conn.execute(
            "SELECT entity_id, display_name FROM entities"
            " WHERE entity_kind='character' AND opaque_id IS NULL ORDER BY entity_id"
        ).fetchall()

        linked = 0
        for entity_id, display_name in rows:
            if entity_id != normalize_character_name(display_name):
                unresolved[entity_id] = "not_name_derived"
                continue
            paths = self.names.get(entity_id, [])
            if len(paths) != 1:
                unresolved[entity_id] = "ambiguous_owner" if paths else "missing_owner"
                continue
            identity = self._identity(paths[0], create=True)
            if identity is None:
                unresolved[entity_id] = "unavailable_or_conflicting_identity"
                continue
            result = conn.execute(
                """
                UPDATE OR IGNORE entities SET owner_scope=?, opaque_id=?
                WHERE entity_id=? AND opaque_id IS NULL
                """,
                (*identity, entity_id),
            )
            if result.rowcount == 1:
                linked += 1
            else:
                unresolved[entity_id] = "identity_already_linked"

        if unresolved:
            warning(f"MEMORY_IDENTITY: Unresolved legacy character rows: {unresolved}", category="memory_ingest")
        return {"linked": linked, "unresolved": unresolved}


def link_legacy_character_entities(db_path: str = DEFAULT_MEMORY_DB_PATH) -> Dict[str, Any]:
    """Run the linking pass on an initialized DB; the startup caller handles failure."""
    with closing(sqlite3.connect(db_path)) as conn, conn:
        return CharacterOwners().link_legacy_rows(conn)
