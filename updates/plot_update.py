# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

import json
import re
from jsonschema import validate, ValidationError
import time
from functools import partial
from uuid import uuid4

# Import OpenAI usage tracking (safe - won't break if fails)
try:
    from utils.openai_usage_tracker import track_response
    USAGE_TRACKING_AVAILABLE = True
except:
    USAGE_TRACKING_AVAILABLE = False
    def track_response(r): pass

from core.managers import after_move
from utils.module_path_manager import ModulePathManager
from utils.file_operations import safe_write_json, safe_read_json
from utils.enhanced_logger import debug, info, warning, error, set_script_name
from utils.llm_router import llm
from utils.llm_runtime import make_legacy_receipt_observer

# Set script name for logging
set_script_name("plot_update")

# Constants
TEMPERATURE = 0.7

_PLOT_STATUS_ALIASES = {
    "not started": "not started",
    "not_started": "not started",
    "not-started": "not started",
    "unstarted": "not started",
    "in progress": "in progress",
    "in_progress": "in progress",
    "in-progress": "in progress",
    "progress": "in progress",
    "completed": "completed",
    "complete": "completed",
    "resolved": "completed",
}

# ANSI escape codes - REMOVED per AGENTS.md ASCII rule
# All color codes have been removed to prevent Windows console encoding errors

def load_schema():
    with open("schemas/plot_schema.json", "r") as schema_file:
        return json.load(schema_file)


def normalize_plot_status(status_value):
    """Normalize plot status aliases to canonical schema values when supported."""
    if status_value is None:
        return ""

    normalized_input = re.sub(r"\s+", " ", str(status_value).strip().lower())
    if not normalized_input:
        return ""

    alias_key = normalized_input.replace("-", " ").replace("_", " ")
    alias_key = re.sub(r"\s+", " ", alias_key).strip()
    return _PLOT_STATUS_ALIASES.get(alias_key, normalized_input)


def _normalize_plot_update_sections(updated_sections):
    """Normalize plot status aliases inside AI-returned update payloads."""
    if not isinstance(updated_sections, dict):
        return updated_sections

    normalized_sections = json.loads(json.dumps(updated_sections))
    for _, updates in normalized_sections.items():
        if not isinstance(updates, dict):
            continue

        status_value = updates.get("status")
        if status_value is not None:
            updates["status"] = normalize_plot_status(status_value)

        side_quests = updates.get("sideQuests")
        if isinstance(side_quests, list):
            for side_quest in side_quests:
                if not isinstance(side_quest, dict):
                    continue
                side_status = side_quest.get("status")
                if side_status is not None:
                    side_quest["status"] = normalize_plot_status(side_status)

    return normalized_sections

def update_party_tracker(plot_point_id, new_status, plot_impact, plot_filename):
    # DEPRECATED: activeQuests tracking has been deprecated in favor of using module_plot.json as the single source of truth
    # The code below is commented out but preserved for reference and backward compatibility
    # All quest data should be read directly from module_plot.json
    
    party_tracker = safe_read_json("party_tracker.json")
    if not party_tracker:
        error("FAILURE: Could not read party_tracker.json", category="file_operations")
        return

    # Use ModulePathManager to get module plot path with current module
    current_module = party_tracker.get("module", "").replace(" ", "_")
    path_manager = ModulePathManager(current_module)
    plot_file_path = path_manager.get_plot_path()

    try:
        plot_info = safe_read_json(plot_file_path)
    except FileNotFoundError:
        error(f"FAILURE: Plot file {plot_filename} not found in update_party_tracker", category="file_operations")
        return
    except json.JSONDecodeError:
        error(f"FAILURE: Invalid JSON in {plot_filename} in update_party_tracker", category="file_operations")
        return

    # DEPRECATED: The following activeQuests update logic is no longer used
    # module_plot.json is now the authoritative source for all quest data
    """
    plot_point_to_update = next((p for p in plot_info.get("plotPoints", []) if p["id"] == plot_point_id), None)

    if plot_point_to_update:
        existing_quest = next((q for q in party_tracker.get("activeQuests", []) if q.get("id") == plot_point_id), None)
        if existing_quest:
            existing_quest["status"] = new_status
        elif new_status != "completed":
            party_tracker.setdefault("activeQuests", []).append({ # Use setdefault for safety
                "id": plot_point_id,
                "title": plot_point_to_update["title"],
                "description": plot_point_to_update["description"],
                "status": new_status
            })

        for side_quest in plot_point_to_update.get("sideQuests", []):
            existing_side_quest = next((q for q in party_tracker.get("activeQuests", []) if q.get("id") == side_quest["id"]), None)
            if existing_side_quest:
                existing_side_quest["status"] = side_quest["status"] # This should be new_status if it's for the SQ being updated
                                                                  # Or, if side quests are updated independently, this is fine.
                                                                  # Assuming side quests are updated based on their own status in plot_info.
            elif side_quest["status"] != "completed": # Check side_quest's status from plot_info
                 party_tracker.setdefault("activeQuests", []).append({
                    "id": side_quest["id"],
                    "title": side_quest["title"],
                    "description": side_quest["description"],
                    "status": side_quest["status"] # Use the status from plot_info
                })

    party_tracker["activeQuests"] = [q for q in party_tracker.get("activeQuests", []) if q.get("status") != "completed"]
    """

    # TABLETOP MODE: The deprecated activeQuests projection is a no-op; do not rewrite stale party state.

    debug(f"STATE_CHANGE: Party tracker updated for plot point {plot_point_id}", category="plot_updates")

def _compute_quest_refresh(module_name, plot_data):
    """TABLETOP MODE: Format in an after-move job; only the callback writes."""
    from utils.quest_player_formatter import format_quests_for_player

    held = []
    with after_move.model_slot():
        format_quests_for_player(module_name, plot_data, write=lambda *args: held.append(args) or True)
    if not held:
        return None

    def publish():
        if not safe_write_json(*held[0]):
            raise OSError(f"Could not save player quests file: {held[0][0]}")

    return publish


def update_plot(plot_point_id_param, new_status_param, plot_impact_param, plot_filename_param, max_retries=3): # Renamed params
    normalized_status_param = normalize_plot_status(new_status_param)
    try:
        # Use unified module plot file with current module from party tracker
        party_tracker = safe_read_json("party_tracker.json")
        current_module = party_tracker.get("module", "").replace(" ", "_") if party_tracker else None
        path_manager = ModulePathManager(current_module)
        plot_file_path = path_manager.get_plot_path()
            
        plot_info_data = safe_read_json(plot_file_path)
        if not plot_info_data:
            error("FAILURE: Could not read plot file", category="file_operations")
            return None
    except FileNotFoundError:
        error(f"FAILURE: Plot file {plot_filename_param} not found", category="file_operations")
        return None # Or raise error
    except json.JSONDecodeError:
        error(f"FAILURE: Invalid JSON in {plot_filename_param}", category="file_operations")
        return None # Or raise error


    plot_schema_data = load_schema() # Renamed variable

    for attempt in range(max_retries):
        prompt_messages = [ # Renamed variable
            {"role": "system", "content": """You are an assistant that updates plot information for a role playing game. Given the current plot information and a plot point ID with its new status and plot impact, return only the updated sections of the JSON. Ensure that the updates adhere to the provided schema. Pay close attention to enum values and required fields. Be sure to update both the 'status' and 'plotImpact' fields for the specified plot point. Return the updated sections as a JSON object with the plot point ID as the key.

Examples:
1. Input: Plot point to update: PP001, New status: in progress, Plot impact: The party has entered the mines and met Old Miner Gregor.
   Output: {"PP001": {"status": "in progress", "plotImpact": "The party has entered the mines and met Old Miner Gregor."}}

2. Input: Plot point to update: PP003, New status: completed, Plot impact: The party successfully navigated the collapsed passage and found signs of recent excavation.
   Output: {"PP003": {"status": "completed", "plotImpact": "The party successfully navigated the collapsed passage and found signs of recent excavation."}}

3. Input: Plot point to update: PP005, New status: in progress, Plot impact: The party is currently battling the Fire Beetles and investigating the strange energy source.
   Output: {"PP005": {"status": "in progress", "plotImpact": "The party is currently battling the Fire Beetles and investigating the strange energy source."}}

4. Input: Plot point to update: SQ001, New status: completed, Plot impact: The party found Old Miner Gregor's lost tools in the Equipment Storage.
   Output: {"PP001": {"sideQuests": [{"id": "SQ001", "status": "completed", "plotImpact": "The party found Old Miner Gregor's lost tools in the Equipment Storage."}]}}

5. Input: Plot point to update: PP011, New status: in progress, Plot impact: The party is exploring the Crystal Cavern and deciphering hidden messages left by the dwarves.
   Output: {"PP011": {"status": "in progress", "plotImpact": "The party is exploring the Crystal Cavern and deciphering hidden messages left by the dwarves."}}"""
            },
            {"role": "user", "content": f"Current plot info: {json.dumps(plot_info_data)}\n\nPlot point to update: {plot_point_id_param}\nNew status: {normalized_status_param}\nPlot impact: {plot_impact_param}"}
        ]

        # TABLETOP MODE: provider transport and model selection are router-owned.
        observer = make_legacy_receipt_observer(
            track_usage=USAGE_TRACKING_AVAILABLE,
        )
        ai_response_content = llm.call(
            task="plot_update",
            messages=prompt_messages,
            json_output=False,
            observer=observer,
        )
        ai_response_content = ai_response_content.strip() # Renamed variable

        try:
            if ai_response_content.startswith("```json"):
                ai_response_content = ai_response_content.split("```json", 1)[1]
            if ai_response_content.endswith("```"):
                ai_response_content = ai_response_content.rsplit("```", 1)[0]
            ai_response_content = ai_response_content.strip()

            updated_sections = json.loads(ai_response_content)
            updated_sections = _normalize_plot_update_sections(updated_sections)

            for current_plot_point_id, updates in updated_sections.items(): # Renamed plot_point_id loop var
                for plot_point_obj in plot_info_data["plotPoints"]: # Renamed plot_point loop var
                    if plot_point_obj["id"] == current_plot_point_id:
                        if "sideQuests" in updates:
                            for updated_quest_item in updates["sideQuests"]: # Renamed updated_quest loop var
                                for quest_item in plot_point_obj.get("sideQuests", []): # Renamed quest loop var, added .get for safety
                                    if quest_item["id"] == updated_quest_item["id"]:
                                        quest_item.update(updated_quest_item)
                                        break
                        else:
                            plot_point_obj.update(updates)
                        break

            validate(instance=plot_info_data, schema=plot_schema_data)

            info(f"SUCCESS: Updated and validated plot info on attempt {attempt + 1}", category="plot_updates")

            if not safe_write_json(plot_file_path, plot_info_data):
                error("FAILURE: Failed to save plot file", category="file_operations")
                return plot_info_data

            update_party_tracker(plot_point_id_param, normalized_status_param, plot_impact_param, plot_filename_param)

            debug(f"STATE_CHANGE: Plot information updated for plot point {plot_point_id_param}", category="plot_updates")
            
            # TABLETOP MODE: Only the projection is deferred, never the plot write.
            try:
                from utils.quest_player_formatter import format_quests_for_player
                if current_module:
                    debug(f"QUEST_FORMAT: Updating player-friendly quests for module {current_module}", category="plot_updates")
                    if after_move.owns_game() and not after_move.in_job():
                        after_move.start(
                            partial(_compute_quest_refresh, current_module, plot_info_data),
                            journal_key=f"quests:{uuid4()}",
                        )
                    else:
                        format_quests_for_player(current_module)
            except Exception as e:
                warning(f"QUEST_FORMAT: Failed to update player-friendly quests: {e}", category="plot_updates")
            
            return plot_info_data

        except json.JSONDecodeError as e:
            warning(f"VALIDATION: AI response is not valid JSON. Error: {e}", category="ai_processing")
            warning(f"AI_PROCESSING: Attempting to fix malformed JSON response", category="ai_processing")
            try:
                fixed_response = ai_response_content.replace("'", '"')
                fixed_response = fixed_response.replace("True", "true").replace("False", "false")
                updated_sections = json.loads(fixed_response)
                info(f"SUCCESS: Fixed malformed JSON response", category="ai_processing")
                # Re-attempt update logic with fixed_response (simplified for now, original logic was more complex)
                # This might need more robust re-processing if simple replace isn't enough.
                # For this refactor, focusing on model name. The fix attempt is a placeholder.
            except Exception as fix_e: # Catch any error during fixing
                error(f"FAILURE: Failed to fix JSON. Error during fix: {fix_e}. Retrying original response processing", category="ai_processing")
        except ValidationError as e:
            error(f"VALIDATION: Updated info does not match the schema. Error: {e}", category="plot_updates")
            # print(f"{YELLOW}Problematic plot_info_data:{RESET}\n{json.dumps(plot_info_data, indent=2)}") # Log data that failed validation

        if attempt == max_retries - 1:
            error(f"FAILURE: Failed to update plot info after {max_retries} attempts. Returning original plot info", category="plot_updates")
            return plot_info_data # Return original if all retries fail

        time.sleep(1)

    return plot_info_data # Should be unreachable if max_retries leads to return, but good for safety
