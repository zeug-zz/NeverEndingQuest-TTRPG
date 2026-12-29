# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""What the player sees, and what a retry is told, when a reply is rejected."""

import functools
import json
from typing import Callable, Optional

import openai
from termcolor import colored

from core.managers.status_manager import status_ready
from utils.encoding_utils import sanitize_text
from utils.enhanced_logger import error

LOST_THREAD_LINE = "I lost the thread for a moment. Please say that again."
UNREACHABLE_LINE = "The storyteller could not be reached. Type your line to go on."
ENCOUNTER_FAILED_LINE = "The fight did not go ahead as planned."
ROLL_NOTE = (
    "Keep the requestRoll action. Narrate only the attempt, end by asking that "
    "character for the roll, and do not say whether it succeeds."
)
# The only rejections whose action-free narration is still safe to show.
_SHOWABLE_REASONS = (
    "explicit bookkeeping correction claim requires matching "
    "updatecharacterinfo action coverage",
    "npc arrival state sync failed",
)


def _parse(response: Optional[str]) -> dict:
    """Return the reply object, or an empty one when it is not a JSON object."""
    try:
        data = json.loads(response or "")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def showable_narration(response: Optional[str], reason: str) -> Optional[str]:
    """Return the narration of a rejected reply that may still be shown."""
    if not any(check in reason.casefold() for check in _SHOWABLE_REASONS):
        return None
    data = _parse(response)
    narration = data.get("narration")
    if data.get("actions") not in (None, []) or not isinstance(narration, str):
        return None
    return narration if narration.strip() else None


def with_roll_note(correction_note: str, response: Optional[str]) -> str:
    """Tell the retry to keep a dice roll the rejected reply asked for."""
    actions = _parse(response).get("actions")
    if not isinstance(actions, list):
        return correction_note
    if not any(
        isinstance(action, dict) and action.get("action") == "requestRoll"
        for action in actions
    ):
        return correction_note
    return f"{correction_note} {ROLL_NOTE}"


def _print_dm(text: str) -> None:
    print(colored("Dungeon Master:", "blue"), colored(text, "blue"))


def show_lost_thread() -> None:
    """Tell the player, in one plain line, to repeat themselves."""
    _print_dm(LOST_THREAD_LINE)


def show_gift_not_moved(line: str) -> None:
    """Tell the player, in one plain line, where a gifted item still is."""
    _print_dm(line)


def show_failed_action(kind: str, subjects: str, changed: str) -> None:
    """Report the outcome without exposing internal error details."""
    applied = f" Changes were applied to the sheets for {changed}." if changed else ""
    stands = "The changes that went through stand; tell me only what is missing"
    lines = {
        "updateCharacterInfo": f"The sheet was not changed by the failed update for {subjects}.{applied} {stands}, or check the sheet.",
        "transfer": f"The item did not change hands: {subjects}.",
        "createEncounter": ENCOUNTER_FAILED_LINE,
        "transitionLocation": "The attempted move did not happen.",
    }
    _print_dm(lines.get(kind, f"Part of that did not happen. {stands}."))


def show_storyteller_unreachable() -> None:
    """Tell the player, in one plain line, that no reply is coming."""
    _print_dm(UNREACHABLE_LINE)
    status_ready()


def reports_unreachable_storyteller(model_step: Callable) -> Callable:
    """Turn a provider or transport failure into one line and a None result.

    Terminal outcomes and every other exception pass through unchanged.
    """

    @functools.wraps(model_step)
    def wrapper(*args, **kwargs):
        # Imported here so that showing a fallback line never loads the router.
        from utils.llm_router import GameLLMError, GameLLMTerminalError
        from utils.provider_response_recovery import EmptyProviderResponseError

        try:
            return model_step(*args, **kwargs)
        except GameLLMTerminalError:
            raise
        except (openai.APIError, EmptyProviderResponseError, GameLLMError) as exc:
            error(
                f"AI provider unreachable ({type(exc).__name__}); waiting for next player input",
                exception=exc,
                category="ai_provider",
            )
            show_storyteller_unreachable()
            return None

    return wrapper


def show_exhausted_turn(
    response: Optional[str],
    reason: str,
    conversation_history: list,
    save_history: Callable[[list], object],
    system_message: str,
) -> None:
    """Show and record something for a turn whose attempts were all rejected.

    No action in the rejected reply is ever run.
    """
    narration = showable_narration(response, reason)
    if narration is None:
        conversation_history.append({"role": "system", "content": system_message})
        save_history(conversation_history)
        show_lost_thread()
        return
    conversation_history.append({"role": "assistant", "content": response})
    save_history(conversation_history)
    _print_dm(sanitize_text(narration))
