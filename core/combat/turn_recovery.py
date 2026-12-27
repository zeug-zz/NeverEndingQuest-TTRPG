# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""Put a fight back as it was when a turn fails before it commits."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Dict, List

from utils.encoding_utils import safe_json_load
from utils.file_operations import safe_write_json

# TABLETOP MODE: The one line players see; details go to the log.
TURN_FAILED_LINE = (
    "Dungeon Master: [SYSTEM] That turn did not go through, so nothing changed. "
    "Please enter it again. If it keeps happening, /end_combat leaves the fight."
)
TURN_NOT_RESTORED_LINE = (
    "Dungeon Master: [SYSTEM] That turn did not go through. "
    "Check hit points before going on."
)


@dataclass
class TurnState:
    """Everything one typed line may change before its turn commits."""

    files: Dict[str, Any]
    history: List[Any]
    manager_state: Any


def capture_turn_state(
    encounter_path: str,
    path_manager: Any,
    history: List[Any],
    multi_pc_manager: Any,
) -> TurnState:
    """Read the encounter, its character files and the runtime turn state."""
    encounter = safe_json_load(encounter_path)
    files = {encounter_path: encounter}
    for creature in (encounter or {}).get("creatures", []):
        if creature.get("type") in ("player", "npc"):
            path = path_manager.get_character_path(creature.get("name"))
            files[path] = safe_json_load(path)
    manager_state = None
    if multi_pc_manager is not None:
        # TABLETOP MODE: Do not let a reverted attack survive via the ledger fallback.
        manager_state = copy.deepcopy(
            (multi_pc_manager._state, multi_pc_manager._turns,
             multi_pc_manager.pc_phase_event_ledger, multi_pc_manager.pc_phase_event_keys,
             multi_pc_manager.pc_phase_event_sequence)
        )
    return TurnState(files, copy.deepcopy(history), manager_state)


def restore_turn_state(
    state: TurnState, history_file: str, multi_pc_manager: Any
) -> List[Any]:
    """Undo a failed turn. Returns the conversation history to carry on with."""
    for path, before in state.files.items():
        if before is not None and safe_json_load(path) != before:
            if not safe_write_json(path, before):
                raise OSError("could not restore %s" % path)
    if not safe_write_json(history_file, state.history):
        raise OSError("could not restore combat history")
    if state.manager_state is not None:
        (multi_pc_manager._state, multi_pc_manager._turns,
         multi_pc_manager.pc_phase_event_ledger, multi_pc_manager.pc_phase_event_keys,
         multi_pc_manager.pc_phase_event_sequence) = state.manager_state
    return state.history
