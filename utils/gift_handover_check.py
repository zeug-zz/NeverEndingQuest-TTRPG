# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
# This software is subject to the terms of the Fair Source License.

"""
NeverEndingQuest Gift Handover Check

A gift moves the item. When the typed line gives an item the speaker really
carries to a named party member, and the reply tells of the handover, the
actions must take it from the giver and add it to the receiver.

This module only judges a reply. It never writes an item and never invents
one. When the reply moves the item under another name, it restores the full
inventory name. It can drop a one-sided item update from a reply that is
accepted after it has been rejected once. When in doubt it does nothing.
"""

import re
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Set, Tuple

from utils.character_identity import normalize_character_name


CharacterLoader = Callable[[str], Optional[Dict[str, Any]]]

_SPEAKER_PREFIX = re.compile(r"^\s*\[([^\]\n]{1,60})\]\s*:\s*")
_QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d')
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]*")

_VERB = r"(?:gives?|hands?|pass(?:es)?|toss(?:es)?)"
_DET = r"(?:(?:one of (?:my|the)|my|the|an|a|this|that|one|two|three)\s+)?"
_OBJECT = r"(?P<obj>[a-z0-9'() \-]+?)"
_OBJECT_END = (
    r"(?=\s*(?:$|[.,;:!]|(?:and|so|then|before|as|for|with|from|to|over|across|"
    r"back|too|now|while|if|unless)\b))"
)
_SUBJECT_ADVERB = r"(?:(?:then|also|now|just|quickly|quietly|simply|\w+ly)\s+)*"

# The whole line is a joke or make-believe.
_LINE_NOT_MEANT = re.compile(r"\b(?:jok\w*|kidding|jk|pretend\w*|not really)\b", re.IGNORECASE)
# Before or inside the gift clause: offers, wishes, conditions, negations.
_CLAUSE_NOT_A_GIFT = re.compile(
    r"\b(?:offer\w*|would|could|should|might|may|can|want\w*|wish\w*|try\w*|ask\w*|"
    r"think\w*|consider\w*|promise\w*|refus\w*|not|never|no|later|tomorrow|"
    r"about to|going to)\b|n't\b",
    re.IGNORECASE,
)
_CONDITION = re.compile(r"\b(?:if|unless|when|until)\b", re.IGNORECASE)

_REFUSAL = re.compile(
    r"\b(?:refus\w*|declin\w*|shakes? (?:his|her|their|your) head|no,? thank\w*|"
    r"keep it|keeps? (?:it|that) yourself|(?:push|hand|pass|toss|give)(?:es|s)? (?:it|the \w+) back|"
    r"waves? (?:it|you) (?:off|away)|(?:does not|doesn't|will not|won't|do not|don't) "
    r"(?:take|accept|want|need))\b",
    re.IGNORECASE,
)
_HANDOVER = re.compile(
    r"(?<!your )(?<!his )(?<!her )(?<!their )(?<!my )(?<!the )(?<!a )"
    r"\b(?:hands|hand|handed)\b|"
    r"\b(?:pass(?:es|ed)?|gives?|gave|toss(?:es|ed)?|takes?|took|accepts?|accepted|"
    r"receives?|received|catch(?:es)?|caught|pockets|slings|shoulders|stows|tucks)\b",
    re.IGNORECASE,
)
_NOT_TOLD = re.compile(
    r"\b(?:offer\w*|would|could|if|unless|not|never|about to|ready to)\b|n't\b",
    re.IGNORECASE,
)

_FILLER_WORDS = frozenset({"spare", "own", "old", "last", "other", "extra", "trusty"})
# Gestures and money: money is checked elsewhere.
_NEVER_ITEMS = frozenset({
    "hand", "look", "word", "nod", "smile", "hug", "shot", "chance", "wink",
    "gold", "silver", "copper", "coin", "piece",
})

_REMOVE_WORDS = re.compile(
    r"\b(?:remov\w*|gives?|gave|given|hand(?:s|ed)?|pass(?:es|ed)?|toss(?:es|ed)?|"
    r"lose[sd]?|lost|drop\w*|transfer\w*)\b",
    re.IGNORECASE,
)
_ADD_WORDS = re.compile(
    r"\b(?:add(?:s|ed)?|receiv\w*|gain\w*|obtain\w*|takes?|took|accept\w*|now (?:has|carries))\b",
    re.IGNORECASE,
)


class Gift(NamedTuple):
    """One declared gift of a carried item to a party member."""

    giver: str
    receiver: str
    item: str


def _singular(word: str) -> str:
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _words(text: str) -> List[str]:
    return [_singular(word.strip("'")) for word in re.findall(r"[a-z0-9']+", text.lower())]


def _head_noun(item_name: str) -> str:
    """Return the word that says what the item is: 'Hempen Rope (50 feet)' -> rope."""
    core = re.sub(r"\(.*?\)", " ", item_name.lower())
    core = re.split(r",| of ", core)[0]
    words = _words(core)
    return words[-1] if words else ""


def _match_item(phrase: str, item_names: List[str]) -> str:
    """Return the one carried item the phrase names, or an empty string."""
    stripped = re.sub(r"^(?:coil|length|bundle) of ", "", phrase.strip())
    for candidate in (phrase, stripped):
        wanted = [word for word in _words(candidate) if word not in _FILLER_WORDS]
        if not wanted:
            continue
        matches = {
            name for name in item_names
            if _head_noun(name) in wanted
            and _head_noun(name) not in _NEVER_ITEMS
            and set(wanted) <= set(_words(name))
        }
        if not matches:
            continue
        exact = [name for name in matches if _words(name) == wanted]
        if len(exact) == 1:
            return exact[0]
        return matches.pop() if len(matches) == 1 else ""
    return ""


def _party_names(party_tracker_data: Dict[str, Any]) -> List[str]:
    names: List[str] = []
    entries = list(party_tracker_data.get("partyMembers") or [])
    entries += list(party_tracker_data.get("partyNPCs") or [])
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else entry
        if not isinstance(name, str) or not name.strip():
            continue
        known = {normalize_character_name(other) for other in names}
        if normalize_character_name(name) not in known:
            names.append(name.strip())
    return names


def _aliases(names: List[str]) -> Dict[str, str]:
    """Map full names, and unshared first words, to the party name."""
    aliases = {name.lower().replace("_", " "): name for name in names}
    first_words = [name.lower().replace("_", " ").split()[0] for name in names]
    for name, first in zip(names, first_words):
        if first_words.count(first) == 1 and len(first) > 2:
            aliases.setdefault(first, name)
    return aliases


def _name_pattern(aliases: List[str]) -> str:
    return "(?:" + "|".join(re.escape(a) for a in sorted(aliases, key=len, reverse=True)) + ")"


def _speaker(line: str, party_tracker_data: Dict[str, Any], aliases: Dict[str, str]) -> Tuple[str, str]:
    """Return the speaking party member and the line without its speaker tag."""
    match = _SPEAKER_PREFIX.match(line)
    if match:
        label = match.group(1).strip().lower()
        return aliases.get(label, ""), line[match.end():]
    active = str(party_tracker_data.get("active_character") or "").strip().lower()
    if active:
        return aliases.get(active.replace("_", " "), ""), line
    members = party_tracker_data.get("partyMembers") or []
    return (str(members[0]), line) if len(members) == 1 else ("", line)


def _carried_items(sheet: Optional[Dict[str, Any]]) -> List[str]:
    equipment = sheet.get("equipment") if isinstance(sheet, dict) else None
    if not isinstance(equipment, list):
        return []
    names = [
        str(entry.get("item_name") or entry.get("name") or "").strip()
        for entry in equipment if isinstance(entry, dict)
    ]
    return [name for name in names if name]


def _load_sheet(character_name: str) -> Optional[Dict[str, Any]]:
    from utils.pc_manager import get_character_state

    return get_character_state(character_name)


def find_declared_gift(
    user_input: str,
    party_tracker_data: Dict[str, Any],
    character_loader: CharacterLoader = _load_sheet,
) -> Optional[Gift]:
    """Return the gift the typed line declares, on strong evidence only."""
    if not isinstance(user_input, str) or not isinstance(party_tracker_data, dict):
        return None
    aliases = _aliases(_party_names(party_tracker_data))
    giver, line = _speaker(user_input, party_tracker_data, aliases)
    if not giver or _LINE_NOT_MEANT.search(line):
        return None
    others = [alias for alias, name in aliases.items() if name != giver]
    if not others:
        return None
    items = _carried_items(character_loader(giver))
    if not items:
        return None

    receiver = rf"(?P<receiver>{_name_pattern(others)})\b(?!')"
    patterns = (
        rf"\b{_VERB}\s+(?:over\s+)?{receiver}\s+(?:over\s+)?{_DET}{_OBJECT}{_OBJECT_END}",
        rf"\b{_VERB}\s+(?:over\s+)?{_DET}{_OBJECT}\s+(?:(?:over|across|back)\s+)?to\s+{receiver}",
    )
    own = _name_pattern([alias for alias, name in aliases.items() if name == giver])
    subject = rf"(?:i(?:'ll| will)?|{own})"
    # The giver is the subject, or the clause continues the giver's own sentence.
    lead = re.compile(
        rf"^\W*(?:(?:{subject}\s+)?{_SUBJECT_ADVERB}|{subject}\b.*(?:\band\b|\bthen\b|,)\s*{_SUBJECT_ADVERB})$"
    )
    spoken = _QUOTED.sub(" ", line.replace("\u2019", "'")).lower()
    for sentence_match in _SENTENCE.finditer(spoken):
        sentence = sentence_match.group(0).strip()
        if sentence.endswith("?") or _CONDITION.search(sentence):
            continue
        for pattern in patterns:
            for match in re.finditer(pattern, sentence):
                if not lead.match(sentence[:match.start()]):
                    continue
                if _CLAUSE_NOT_A_GIFT.search(sentence[:match.end()]):
                    continue
                item = _match_item(match.group("obj"), items)
                if item:
                    return Gift(giver, aliases[match.group("receiver")], item)
    return None


def reply_tells_handover(narration: str, gift: Gift) -> bool:
    """Return True when the narration shows the item changing hands, unrefused."""
    if not isinstance(narration, str):
        return False
    text = narration.replace("\u2019", "'")
    if _REFUSAL.search(text):
        return False
    head = _head_noun(gift.item)
    receiver = gift.receiver.lower().replace("_", " ").split()[0]
    item_mentioned = head in _words(text)
    named = receiver in text.lower()
    for match in _SENTENCE.finditer(_QUOTED.sub(" ", text)):
        sentence = match.group(0).strip()
        lowered = sentence.lower()
        if sentence.endswith("?") or _NOT_TOLD.search(sentence) or not _HANDOVER.search(sentence):
            continue
        if head in _words(sentence) and (named or re.search(r"\b(?:her|him|them)\b", lowered)):
            return True
        if item_mentioned and receiver in lowered and re.search(r"\bit\b", lowered):
            return True
    return False


def _same_character(first: Any, second: str) -> bool:
    left = normalize_character_name(str(first or ""))
    right = normalize_character_name(second)
    if not left or not right:
        return False
    # A first name stands for the full name; two shared first words do not match.
    return left == right or left == right.split("_")[0] or right == left.split("_")[0]


def _is_about(text: str, item: str) -> bool:
    return _head_noun(item) in _words(text)


def _op_parts(op: Any) -> Tuple[str, str]:
    if not isinstance(op, dict):
        return "", ""
    kind = str(op.get("op") or op.get("type") or "").strip().lower()
    name = str(op.get("item_name") or op.get("name") or op.get("item") or "").strip()
    return kind, name


def _updates(response: Dict[str, Any]) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    actions = response.get("actions")
    if not isinstance(actions, list):
        return []
    return [
        (action, action["parameters"])
        for action in actions
        if isinstance(action, dict)
        and action.get("action") == "updateCharacterInfo"
        and isinstance(action.get("parameters"), dict)
    ]


_MONEY_TEXT = re.compile(r"\b(?:gold|silver|copper|coins?|[gsc]p)\b", re.IGNORECASE)
_PACK_TEXT = re.compile(r"\b(?:inventory|equipment|pack)\b", re.IGNORECASE)


def _moved_ops(
    response: Dict[str, Any], character: str, kind: str, item: str, others: Set[str]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return (ops naming this item, all of this character's ops of the kind)."""
    every = [
        op
        for _action, parameters in _updates(response)
        if _same_character(parameters.get("characterName"), character)
        and isinstance(parameters.get("ops"), list)
        for op in parameters["ops"]
        if _op_parts(op)[0] == kind and _op_parts(op)[1].casefold() not in others
    ]
    return [op for op in every if _is_about(_op_parts(op)[1], item)], every


def _moved_texts(
    response: Dict[str, Any], character: str, other: str, words: "re.Pattern[str]", item: str
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return (text updates naming this item, reworded ones that may mean it)."""
    partner = other.lower().replace("_", " ").split()[0]
    named: List[Dict[str, Any]] = []
    reworded: List[Dict[str, Any]] = []
    for _action, parameters in _updates(response):
        if not _same_character(parameters.get("characterName"), character) or parameters.get("ops"):
            continue
        changes = str(parameters.get("changes") or "")
        from_partner = f"from {partner}" in changes.lower()
        if not (words.search(changes) or (words is _ADD_WORDS and from_partner)):
            continue
        if _is_about(changes, item):
            named.append(parameters)
        elif not _MONEY_TEXT.search(changes) and (
            partner in changes.lower() or _PACK_TEXT.search(changes)
        ):
            reworded.append(parameters)
    return named, reworded


def _reworded_op(every: List[Dict[str, Any]], partner: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """A lone op of the same quantity is the other side of a named transfer."""
    if len(every) != 1 or not partner:
        return []
    if _head_noun(_op_parts(every[0])[1]) in _NEVER_ITEMS:
        return []
    same = str(every[0].get("quantity", 1)) == str(partner[0].get("quantity", 1))
    return every if same else []


def _settle_transfer(
    response: Dict[str, Any], gift: Gift, receiver_has_sheet: bool, carried: List[str]
) -> Tuple[bool, bool]:
    """Return (moved, changed). A moved item is given its full inventory name."""
    others = {name.casefold() for name in carried} - {gift.item.casefold()}
    removes, all_removes = _moved_ops(response, gift.giver, "inventory_remove", gift.item, others)
    adds, all_adds = _moved_ops(response, gift.receiver, "inventory_add", gift.item, others)
    remove_texts, loose_removes = _moved_texts(
        response, gift.giver, gift.receiver, _REMOVE_WORDS, gift.item
    )
    add_texts, loose_adds = _moved_texts(
        response, gift.receiver, gift.giver, _ADD_WORDS, gift.item
    )
    removed = bool(removes or remove_texts)
    added = bool(adds or add_texts)
    # An unrelated name may be the other side: accept it as it came, never rename it.
    if added and not removed:
        removed = bool(_reworded_op(all_removes, adds or [{}]) or loose_removes)
    elif removed and not added:
        added = bool(_reworded_op(all_adds, removes or [{}]) or loose_adds)
    if not removed or (receiver_has_sheet and not added):
        return False, False

    changed = False
    exact = any(_op_parts(op)[1].casefold() == gift.item.casefold() for op in adds)
    for op in removes + ([] if exact else adds):
        if _op_parts(op)[1] == gift.item:
            continue
        for key in ("item_name", "name", "item"):
            if key in op:
                op[key] = gift.item
        changed = True
    for parameters in add_texts:
        changes = str(parameters.get("changes") or "")
        if gift.item.casefold() not in changes.casefold():
            parameters["changes"] = f"{changes.rstrip()} The item is named exactly '{gift.item}'."
            changed = True
    return True, changed


def _drop_item_updates(response: Dict[str, Any], item: str) -> bool:
    """Drop every update of this item from the reply; keep all other changes."""
    dropped: List[Dict[str, Any]] = []
    changed = False
    for action, parameters in _updates(response):
        ops = parameters.get("ops")
        if isinstance(ops, list) and ops:
            kept = [
                op for op in ops
                if not (_op_parts(op)[0].startswith("inventory_") and _is_about(_op_parts(op)[1], item))
            ]
            if len(kept) == len(ops):
                continue
            parameters["ops"] = kept
            empty = not kept
        else:
            changes = str(parameters.get("changes") or "")
            if not _is_about(changes, item):
                continue
            sentences = re.split(r"(?<=[.;])\s+", changes)
            parameters["changes"] = " ".join(s for s in sentences if not _is_about(s, item))
            empty = not parameters["changes"]
        changed = True
        if empty:
            dropped.append(action)
    if dropped:
        response["actions"] = [a for a in response["actions"] if a not in dropped]
    return changed


class GiftVerdict(NamedTuple):
    """The judgement of one reply."""

    reason: str = ""  # set when the reply must be rejected
    stands: bool = False  # failed again and is accepted
    changed: bool = False  # the actions were corrected or an update dropped


class GiftTurn:
    """One typed line: a failing reply is rejected once, then stands."""

    def __init__(self, character_loader: CharacterLoader = _load_sheet) -> None:
        self._load = character_loader
        self._rejected = False
        self.notice = ""

    def judge(
        self,
        response: Dict[str, Any],
        user_input: str,
        party_tracker_data: Dict[str, Any],
    ) -> GiftVerdict:
        self.notice = ""
        gift = find_declared_gift(user_input, party_tracker_data, self._load)
        if gift is None or not reply_tells_handover(response.get("narration", ""), gift):
            return GiftVerdict()
        receiver_has_sheet = isinstance(self._load(gift.receiver), dict)
        moved, changed = _settle_transfer(
            response, gift, receiver_has_sheet, _carried_items(self._load(gift.giver))
        )
        if moved:
            return GiftVerdict(changed=changed)
        if self._rejected:
            self.notice = f"The {gift.item} is still with {gift.giver}."
            return GiftVerdict(stands=True, changed=_drop_item_updates(response, gift.item))
        self._rejected = True
        reason = (
            f"The player gives '{gift.item}' from {gift.giver} to {gift.receiver} and the "
            f"narration tells of the handover, but the actions do not move it. Send "
            f"updateCharacterInfo for {gift.giver} with op inventory_remove"
        )
        if receiver_has_sheet:
            reason += f" AND updateCharacterInfo for {gift.receiver} with op inventory_add"
        reason += f", using the exact item name '{gift.item}'"
        return GiftVerdict(reason=reason + ".")
