# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

import json
import random
import sys
import os

# Add the project root to the Python path so we can import from utils, core, etc.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import subprocess
from termcolor import colored
import logging
import shutil
from utils.module_path_manager import ModulePathManager
from utils.module_monster_authority import materialize_authorized_monster_file, role_block_for_person
from utils.enhanced_logger import debug, info, warning, error, set_script_name
from utils.authoritative_state_packet import unique_companions

# Set script name for logging
set_script_name("combat_builder")

logging.basicConfig(filename='modules/logs/combat_builder.log', level=logging.DEBUG)

def clear_json_file(file_path):
    try:
        with open(file_path, "w") as f:
            json.dump([], f)
        print(colored(f"Cleared contents of {file_path}", "green"))
    except Exception as e:
        print(colored(f"Error clearing {file_path}: {str(e)}", "red"))

def clear_combat_history_files():
    files_to_clear = [
        "modules/conversation_history/combat_conversation_history.json",
        "modules/conversation_history/second_model_history.json",
        "modules/conversation_history/third_model_history.json"
    ]
    
    for file in files_to_clear:
        clear_json_file(file)

def format_type_name(name):
    from utils.character_identity import normalize_character_name

    return normalize_character_name(name)

def load_json(file_name):
    try:
        with open(file_name, 'r', encoding='utf-8') as file:
            data = json.load(file)
        logging.debug(f"Successfully loaded JSON from {file_name}")
        return data
    except FileNotFoundError:
        logging.error(f"Error: File {file_name} not found.")
        print(colored(f"Error: File {file_name} not found.", "red"))
        return None
    except json.JSONDecodeError:
        logging.error(f"Error: Invalid JSON in {file_name}.")
        print(colored(f"Error: Invalid JSON in {file_name}.", "red"))
        return None

def backup_player_file(player_file):
    backup_file = f"{player_file}.bak"
    try:
        shutil.copy2(player_file, backup_file)
        logging.debug(f"Backed up player file to {backup_file}")
    except Exception as e:
        logging.error(f"Failed to backup player file: {str(e)}")

def save_json(file_name, data):
    try:
        with open(file_name, 'w', encoding='utf-8') as file:
            json.dump(data, file, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(colored(f"Error saving to {file_name}: {str(e)}", "red"))
        return False

def get_current_area_id():
    # TABLETOP MODE: Read canonical party state through the shared loader.
    from utils.encoding_utils import safe_json_load

    party_tracker = safe_json_load("party_tracker.json")
    return party_tracker["worldConditions"]["currentAreaId"]

def get_current_location():
    party_tracker = load_json("party_tracker.json")
    if not party_tracker:
        print(colored("Error: Failed to load party tracker.", "red"))
        return None
    return party_tracker.get("worldConditions", {}).get("currentLocationId")

def get_next_encounter_number(location):
    """Get the next available encounter number by scanning existing encounter files"""
    import glob
    
    # Look for all encounter files matching this location's pattern
    encounter_pattern = f"modules/encounters/encounter_{location}-E*.json"
    existing_files = glob.glob(encounter_pattern)
    
    if not existing_files:
        debug(f"No existing encounters found for location {location}", category="encounter_creation")
        return 1
    
    # Extract the numbers from existing encounter files
    numbers = []
    for file_path in existing_files:
        # Extract the number from filenames like "encounter_NC01-E1.json"
        try:
            filename = os.path.basename(file_path)
            # Split by '-E' and then by '.json' to get the number
            number_part = filename.split(f"{location}-E")[1].split(".json")[0]
            numbers.append(int(number_part))
        except (IndexError, ValueError) as e:
            warning(f"Could not parse encounter number from {file_path}: {e}", category="encounter_creation")
            continue
    
    if numbers:
        next_number = max(numbers) + 1
        info(f"Found {len(numbers)} existing encounters for {location}, next number: {next_number}", category="encounter_creation")
        return next_number
    else:
        return 1

def update_party_tracker(encounter_id):
    from utils.pc_manager import update_party_tracker as update_fresh_party_tracker

    def update_combat_encounter(party_tracker):
        party_tracker.setdefault("worldConditions", {})[
            "activeCombatEncounter"
        ] = encounter_id

    # TABLETOP MODE: Combat-builder updates only its field on fresh canonical state.
    if update_fresh_party_tracker(update_combat_encounter) is not None:
        return encounter_id
    return False

def load_or_create_monster(monster_type):
    requested_label = str(monster_type or "").strip()
    formatted_monster_type = format_type_name(monster_type)
    print(f"[COMBAT_BUILDER] Monster load/create: '{requested_label}' -> '{formatted_monster_type}'")

    canonical_monster_type = formatted_monster_type
    canonical_name = requested_label

    # Get current module from party tracker for consistent path resolution
    current_module = ""
    try:
        from utils.encoding_utils import safe_json_load
        party_tracker = safe_json_load("party_tracker.json")
        current_module = party_tracker.get("module", "").replace(" ", "_") if party_tracker else ""
        path_manager = ModulePathManager(current_module)
    except:
        path_manager = ModulePathManager()  # Fallback to reading from file

    monster_file = path_manager.get_monster_path(monster_type)
    monster_data = load_json(monster_file)

    if not monster_data:
        # TABLETOP MODE: Unprepared foes can borrow a block or use existing generation.
        current_dir = os.path.dirname(os.path.abspath(__file__))
        monster_builder_path = os.path.join(current_dir, "monster_builder.py")
        resolution_result = materialize_authorized_monster_file(
            current_module,
            monster_type,
            monster_builder_path,
            stand_in=True,
        )

        if not resolution_result.get("ok"):
            error_class = resolution_result.get("error_class", "authorized_monster_hydration_failed")
            error_message = resolution_result.get("error_message", "Monster resolution failed.")
            print(f"[COMBAT_BUILDER] {error_class}: {error_message}")
            if resolution_result.get("builder_error"):
                print(f"[COMBAT_BUILDER] Builder error: {resolution_result.get('builder_error')}")
            error(f"TABLETOP MODE: {error_message}", category="combat_builder")
            return None

        canonical_monster_type = resolution_result.get("canonical_slug") or canonical_monster_type
        canonical_name = resolution_result.get("canonical_name") or canonical_name or requested_label
        resolved_path = resolution_result.get("target_path") or path_manager.get_monster_path(canonical_name)

        monster_data = load_json(resolved_path)
        if not monster_data:
            print(colored(f"Error: Failed to load materialized monster data for {requested_label}", "red"))
            return None
    else:
        print(f"[COMBAT_BUILDER] Monster loaded from file: {requested_label}")

    display_name = requested_label or str(monster_data.get("name") or "Unknown")
    return {
        "monster_data": monster_data,
        "canonical_monster_type": canonical_monster_type,
        "display_name": display_name,
        "requested_monster_type": formatted_monster_type,
    }

def _descriptor_free_npc_path(formatted_npc_name, path_manager):
    """Return the NPC sheet behind leading status words, or None."""
    # TABLETOP MODE: npc_builder saves 'corrupted_ranger_thane' as 'ranger_thane'.
    # Require two remaining words so 'bandit_captain' never matches 'captain'.
    words = formatted_npc_name.split("_")
    for start in range(1, len(words) - 1):
        candidate = path_manager.get_character_path("_".join(words[start:]))
        if not os.path.exists(candidate):
            continue
        sheet = load_json(candidate)
        role = (sheet or {}).get("character_role") or (sheet or {}).get("characterType")
        if sheet and role != "player":
            return candidate
    return None

def load_or_create_npc(npc_name):
    formatted_npc_name = format_type_name(npc_name)
    print(f"[COMBAT_BUILDER] NPC name normalization: '{npc_name}' -> '{formatted_npc_name}'")
    # Get current module from party tracker for consistent path resolution
    try:
        from utils.encoding_utils import safe_json_load
        party_tracker = safe_json_load("party_tracker.json")
        current_module = party_tracker.get("module", "").replace(" ", "_") if party_tracker else None
        path_manager = ModulePathManager(current_module)
    except:
        path_manager = ModulePathManager()  # Fallback to reading from file
    # Use the formatted/normalized name for file path
    npc_file = path_manager.get_character_path(formatted_npc_name)
    npc_data = load_json(npc_file)

    # TABLETOP MODE: Reuse an existing sheet named without the status words.
    if not npc_data:
        existing_file = _descriptor_free_npc_path(formatted_npc_name, path_manager)
        if existing_file:
            npc_file = existing_file
            npc_data = load_json(npc_file)
    
    # If exact match fails, try fuzzy matching for NPCs
    if not npc_data:
        print(f"[COMBAT_BUILDER] Exact match failed for {formatted_npc_name}, trying fuzzy match")
        # Get all character files in the module
        import glob
        # Use the unified characters directory
        character_dir = "characters"
        character_files = glob.glob(os.path.join(character_dir, "*.json"))
        
        # Try to find a matching NPC file using fuzzy logic
        best_match = None
        best_score = 0
        
        for char_file in character_files:
            # Skip backup files
            if char_file.endswith(".bak") or char_file.endswith("_BU.json"):
                continue
                
            # Load the character data to check if it's an NPC
            char_data = load_json(char_file)
            if char_data and char_data.get("characterType") == "npc":
                char_name = char_data.get("name", "")
                # Simple fuzzy matching - check if key words from requested name are in character name
                requested_words = set(formatted_npc_name.lower().split())
                char_words = set(char_name.lower().split())
                
                # Calculate match score based on word overlap
                common_words = requested_words.intersection(char_words)
                if common_words:
                    score = len(common_words) / max(len(requested_words), len(char_words))
                    print(f"[COMBAT_BUILDER] Fuzzy match candidate: {char_name} (score: {score:.2f})")
                    
                    if score > best_score:
                        best_score = score
                        best_match = (char_file, char_data)
        
        # Use best match if score is high enough (threshold: 0.5)
        if best_match and best_score >= 0.5:
            npc_file, npc_data = best_match
            print(f"[COMBAT_BUILDER] Using fuzzy match: {npc_data['name']} (score: {best_score:.2f})")
            info(f"FUZZY_MATCH: NPC fuzzy match successful - requested '{npc_name}' matched to '{npc_data['name']}' (score: {best_score:.2f})", category="combat_builder")
        else:
            print(f"[COMBAT_BUILDER] No suitable fuzzy match found (best score: {best_score:.2f})")
            warning(f"FUZZY_MATCH: NPC fuzzy match failed for '{npc_name}' (best score: {best_score:.2f})", category="combat_builder")
    
    if not npc_data:
        print(f"[COMBAT_BUILDER] NPC file not found, creating: {npc_file}")
        warning(f"NPC_LOADING: NPC loading ({npc_name}) - attempting creation", category="combat_builder")
        # Pass the normalized name to npc_builder.py
        # Get the path to npc_builder.py relative to the current file
        current_dir = os.path.dirname(os.path.abspath(__file__))
        npc_builder_path = os.path.join(current_dir, "npc_builder.py")
        result = subprocess.run([sys.executable, npc_builder_path, formatted_npc_name], capture_output=True, text=True)
        if result.returncode == 0:
            print(f"[COMBAT_BUILDER] NPC creation successful: {npc_name}")
            info(f"SUCCESS: NPC builder ({npc_name}) - PASS", category="combat_builder")
            # TABLETOP MODE: The builder may save under the NPC's base name.
            for line in str(result.stdout or "").splitlines():
                if line.startswith("NPC_SHEET: "):
                    npc_file = line[len("NPC_SHEET: "):].strip()
            if os.path.exists(npc_file):
                npc_data = load_json(npc_file)
                if not npc_data:
                    print(colored(f"Error: Failed to load newly created NPC data for {npc_name}", "red"))
                    return None
            else:
                print(colored(f"Error: NPC file {npc_file} was not created", "red"))
                return None
        else:
            print(f"[COMBAT_BUILDER] NPC creation failed: {npc_name}")
            print(f"[COMBAT_BUILDER] Error output: {result.stderr}")
            error(f"FAILURE: NPC builder ({npc_name}) - FAIL", category="combat_builder")
            return None
    else:
        print(f"[COMBAT_BUILDER] NPC loaded from file: {npc_name}")
    return npc_data

def _split_enemy_label(label):
    """'one-eyed veteran|Commoner' -> ('One-eyed veteran', 'Commoner')."""
    # TABLETOP MODE: A named person fights under their own name with a stat block.
    own_name, separator, stat_block = str(label or "").rpartition("|")
    own_name, stat_block = own_name.strip(), stat_block.strip()
    if not separator or not own_name:
        return None, stat_block or label
    return own_name[0].upper() + own_name[1:], stat_block

def _same_person(name, full_name):
    """True for the same name, or the closing words of it ('Kira', 'Scout Kira')."""
    words = format_type_name(name).split("_")
    full_words = format_type_name(full_name).split("_")
    return bool(words[0]) and full_words[-len(words):] == words

def _missing_companions(party_tracker, path_manager, present, enemy_names):
    """Sheets of party companions who belong in the fight and are not in it yet."""
    # TABLETOP MODE: partyNPCs is the presence record; leaving removes the entry.
    # A missing sheet is skipped: adding a companion never calls a model.
    sheets = []
    entries = (party_tracker or {}).get("partyNPCs", [])
    for entry in unique_companions(entries):
        entry = entry if isinstance(entry, dict) else {"name": entry}
        name = str(entry.get("name") or "").strip()
        if not name or any(_same_person(enemy, name) for enemy in enemy_names):
            continue
        reference = entry.get("character_file_ref") or name
        path = path_manager.get_character_path(format_type_name(reference))
        # TABLETOP MODE: a sheet saved without the status words ('ranger_thane') still belongs.
        if not os.path.exists(path):
            path = _descriptor_free_npc_path(format_type_name(reference), path_manager) or path
        sheet = load_json(path) if os.path.exists(path) else None
        if not sheet:
            warning(f"ROSTER_BACKFILL: No sheet for companion '{name}'", category="combat_builder")
            continue
        sheet_name = format_type_name(sheet.get("name"))
        if sheet.get("status") == "dead" or sheet_name in present:
            continue
        present.add(sheet_name)
        sheets.append((format_type_name(name), sheet))
    return sheets

def generate_encounter(encounter_data):
    print(f"[COMBAT_BUILDER] Starting encounter generation with data: player={encounter_data.get('player')}, npcs={encounter_data.get('npcs', [])}, monsters={encounter_data.get('monsters', [])}")
    location = get_current_location()
    if not location:
        return None
    
    encounter_number = get_next_encounter_number(location)
    encounter_id = f"{location}-E{encounter_number}"
    
    encounter = {
        "encounterId": encounter_id,
        "creatures": []
    }

    if "encounterSummary" in encounter_data:
        encounter["encounterSummary"] = encounter_data["encounterSummary"]

    # Add player(s)
    # Get current module from party tracker for consistent path resolution
    party_tracker = None
    try:
        from utils.encoding_utils import safe_json_load
        party_tracker = safe_json_load("party_tracker.json")
        current_module = party_tracker.get("module", "").replace(" ", "_") if party_tracker else None
        path_manager = ModulePathManager(current_module)
    except:
        path_manager = ModulePathManager()  # Fallback to reading from file

    # TABLETOP MODE: Hydrate the canonical roster at every party size.
    # Keep the triggering player first for compatibility and deduplicate it.
    from utils.character_identity import normalize_character_name

    triggering_player = encounter_data["player"]
    player_names = [triggering_player]
    seen_players = {
        normalize_character_name(str(triggering_player or ""))
    }
    party_members = party_tracker.get("partyMembers", []) if isinstance(party_tracker, dict) else []
    for member in party_members:
        member_name = member.get("name", "") if isinstance(member, dict) else str(member)
        member_name = str(member_name or "").strip()
        normalized_member = normalize_character_name(member_name)
        if not normalized_member or normalized_member in seen_players:
            continue
        seen_players.add(normalized_member)
        player_names.append(member_name)

    for index, player_name in enumerate(player_names):
        player_file = path_manager.get_character_path(player_name)
        logging.debug(f"Attempting to load player data from {player_file}")

        # Preserve existing backup behavior for the primary player entry.
        if index == 0:
            backup_player_file(player_file)

        player_data = load_json(player_file)

        if not player_data:
            if index == 0:
                logging.error(f"Failed to load player data from {player_file}")
                print(colored(f"Error: Failed to load player data from {player_file}", "red"))
                backup_file = f"{player_file}.bak"
                player_data = load_json(backup_file)
                if player_data:
                    logging.info(f"Loaded player data from backup file {backup_file}")
                    print(colored(f"Loaded player data from backup file {backup_file}", "yellow"))
                else:
                    return None
            else:
                # TABLETOP MODE: Section 2.4 fail-open for non-primary roster hydration.
                warning(
                    f"ROSTER_BACKFILL: Could not load optional party member '{player_name}'",
                    category="combat_builder"
                )
                continue

        logging.debug(f"Loaded player data: {json.dumps(player_data, indent=2)}")

        player = {
            "name": player_data["name"],
            "type": "player",
            "initiative": random.randint(1, 20),
            "status": player_data.get("status", "alive"),
            "conditions": player_data.get("condition_affected", []),
            "actions": {"actionType": "", "target": ""},
            "currentHitPoints": player_data["hitPoints"],
            "maxHitPoints": player_data["maxHitPoints"],
            "armorClass": player_data["armorClass"]
        }
        encounter["creatures"].append(player)

    # Add monsters
    monster_counts = {}
    enemy_names = []
    for monster_label in encounter_data["monsters"]:
        own_name, monster_type = _split_enemy_label(monster_label)
        # TABLETOP MODE: A named person with a role takes that role's block.
        if own_name and format_type_name(monster_type) == "commoner":
            module_name = (party_tracker or {}).get("module", "")
            monster_type = role_block_for_person(module_name, own_name) or monster_type
        print(f"[COMBAT_BUILDER] Loading/creating monster: {monster_type} -> {format_type_name(monster_type)}")
        monster_resolution = load_or_create_monster(monster_type)
        if not monster_resolution:
            return None

        monster_data = monster_resolution["monster_data"]
        canonical_monster_type = str(monster_resolution.get("canonical_monster_type") or format_type_name(monster_type))
        display_name = str(monster_resolution.get("display_name") or monster_data.get("name") or monster_type)
        if own_name:
            display_name = own_name
            enemy_names.append(own_name)
        display_slug = format_type_name(display_name)

        monster_counts[display_slug] = monster_counts.get(display_slug, 0) + 1

        if monster_counts[display_slug] > 1:
            monster_name = f"{display_name}_{monster_counts[display_slug]}"
        else:
            monster_name = display_name

        monster = {
            "name": monster_name,
            "type": "enemy",
            "monsterType": canonical_monster_type,
            "initiative": random.randint(1, 20),
            "status": "alive",
            "conditions": [],
            "actions": {"actionType": "", "target": ""},
            "currentHitPoints": monster_data["hitPoints"],
            "maxHitPoints": monster_data["hitPoints"],
            # TABLETOP MODE: Added armorClass for deterministic /att hit/miss resolution
            "armorClass": monster_data.get("armorClass", 10)
        }
        encounter["creatures"].append(monster)

    # Add NPCs
    npc_counts = {}
    companion_names = {
        format_type_name(entry.get("name") if isinstance(entry, dict) else entry)
        for entry in (party_tracker or {}).get("partyNPCs", [])
    }
    present_companions = set()
    allies = []
    for npc_name in encounter_data.get("npcs", []):
        # TABLETOP MODE: One person, one side; the enemy list wins.
        if any(_same_person(enemy, npc_name) for enemy in enemy_names):
            continue
        npc_data = load_or_create_npc(npc_name)
        if not npc_data:
            return None
        sheet_name = format_type_name(npc_data.get("name"))
        if any(_same_person(enemy, npc_data.get("name")) for enemy in enemy_names):
            continue
        if sheet_name in companion_names or format_type_name(npc_name) in companion_names:
            # TABLETOP MODE: A companion is listed once and never when dead.
            if npc_data.get("status") == "dead" or sheet_name in present_companions:
                continue
            present_companions.add(sheet_name)
        allies.append((format_type_name(npc_name), npc_data))

    # TABLETOP MODE: Companions travelling with the party fight too.
    allies += _missing_companions(party_tracker, path_manager, present_companions, enemy_names)

    for formatted_npc_type, npc_data in allies:
        npc_counts[formatted_npc_type] = npc_counts.get(formatted_npc_type, 0) + 1
        
        if npc_counts[formatted_npc_type] > 1:
            npc_full_name = f"{npc_data['name']}_{npc_counts[formatted_npc_type]}"
        else:
            npc_full_name = npc_data['name']

        npc = {
            "name": npc_full_name,
            "type": "npc",
            "npcType": formatted_npc_type,
            "initiative": random.randint(1, 20),
            "status": npc_data.get("status", "alive"),
            "conditions": npc_data.get("condition_affected", []),
            "actions": {"actionType": "", "target": ""},
            "currentHitPoints": npc_data.get("hitPoints", 10),
            "maxHitPoints": npc_data.get("maxHitPoints", 10),
            "armorClass": npc_data.get("armorClass", 10)
        }
        # Add the NPC to the encounter's creatures array
        encounter["creatures"].append(npc)

    return encounter

def main():
    logging.debug("Starting combat encounter creation")
    clear_combat_history_files()
    
    # Read input from stdin
    storyteller_input = sys.stdin.read()

    try:
        # Parse the JSON input
        input_data = json.loads(storyteller_input)

        # Extract the encounter data directly from the input
        encounter_data = input_data["parameters"]

        if "player" not in encounter_data or "monsters" not in encounter_data:
            print(colored("Error: Invalid encounter data format. 'player' and 'monsters' are required.", "red"))
            return

        # NPCs are optional, so we don't check for their presence

    except json.JSONDecodeError:
        print(colored("Error: Invalid JSON format in storyteller input.", "red"))
        return
    except KeyError as e:
        print(colored(f"Error: Missing key in JSON structure: {e}", "red"))
        return

    encounter = generate_encounter(encounter_data)
    
    if encounter:
        print(f"[COMBAT_BUILDER] Encounter generated successfully: {encounter['encounterId']}")
        print(f"[COMBAT_BUILDER] Total creatures in encounter: {len(encounter['creatures'])}")
        # Ensure centralized encounters directory exists
        os.makedirs("modules/encounters", exist_ok=True)
        encounter_file = f"modules/encounters/encounter_{encounter['encounterId']}.json"
        logging.debug(f"Saving encounter data: {json.dumps(encounter, indent=2)}")
        if save_json(encounter_file, encounter):
            logging.info(f"Encounter successfully built and saved to {encounter_file}")
            print(colored(f"Encounter successfully built and saved to {encounter_file}", "green"))
            
            print(f"[COMBAT_BUILDER] Updating party tracker with encounter ID: {encounter['encounterId']}")
            updated_encounter_id = update_party_tracker(encounter['encounterId'])
            if updated_encounter_id:
                print(f"[COMBAT_BUILDER] Party tracker update successful")
                logging.info(f"Party tracker updated with new combat encounter ID: {updated_encounter_id}")
                print(colored(f"Party tracker updated with new combat encounter ID: {updated_encounter_id}", "green"))
            else:
                print(f"[COMBAT_BUILDER] Party tracker update failed")
                logging.error("Failed to update party tracker.")
                print(colored("Failed to update party tracker.", "red"))
        else:
            logging.error(f"Failed to save encounter to {encounter_file}")
            print(colored(f"Error: Failed to save encounter to {encounter_file}", "red"))
    else:
        print(f"[COMBAT_BUILDER] Encounter generation failed")
        logging.error("Failed to generate encounter due to previous errors.")
        print(colored("Error: Failed to generate encounter due to previous errors.", "red"))

if __name__ == "__main__":
    main()
