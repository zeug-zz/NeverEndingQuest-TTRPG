# ADR-0035: Story Canon Without Blanket Approval

- Date: 2026-12-29
- Status: Accepted by the owner
- Supersedes: ADR-0027's human-approval step, only within the four limits below
- Superseded by: None

## Context

ADR-0027 requires facilitator approval before any canon apply. The V2 goal is
collaborative storytelling; approving every invented name or rumour interrupts
play. This ADR sets a bounded exception to that step; ADR-0027 remains in force
outside it.

## Decision

ADR-0035 supersedes ADR-0027's human-approval step only within the four limits
below; ADR-0027 otherwise remains in force. Python MAY promote a non-mechanical
story fact to campaign canon without facilitator approval when all conditions
hold.

The Overseer wrote these four limits, and the owner agreed to them on 2026-12-29:

> "It never touches your characters, their belongings, health or finished quests. No named person dies out of your sight. Every change leaves a sign you can discover. Loading an earlier save undoes it."

All promoted facts are played state in one campaign. Python writes them after
its checks, through the existing readers and writers. Authored module files
(`*_BU.json`) and shared assets are never changed. Layout and exits stay with
ADR-0034.

- It came from a player's or Narrator's accepted turn, or from a background
  agent through the validated intervention path.
- It is recorded with its source; loading an earlier save undoes it.
- It does not contradict existing canon or an authored fact.
  For where a person is, the state of a place and who holds it, and weather,
  the authored value is where the story STARTS; played state may move on from
  it, and that is not a contradiction. It never undoes what has been played.
  Layout and exits stay with ADR-0034. The four limits in this ADR still hold.
  This is the Overseer's reading of the owner's yes, dated 2026-12-29.
- It is scoped to one campaign.

Eligible kinds: names, relationships, rumours, minor people, minor places,
where a person outside the party is, the state of a place and who holds it,
weather, and descriptive detail.

Still not automatic: HP, items, coins, XP, conditions, quest completion, death
or resurrection, a player character's actions or beliefs, changes to authored
module facts, changes to shared authored assets, and anything Python cannot
check. These keep their existing owners and approval.

## Consequences

- A list of inventions with an Undo button stays unbuilt; loading an earlier
  save is the undo.
- Contradictions are kept as attributed claims, not canon.

## Sources

- ADR-0007
- ADR-0027
- `plans/v2-narrative-overview.md` s2 and s7
- `a-report-152`
