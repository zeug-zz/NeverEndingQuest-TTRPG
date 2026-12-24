# ADR-0035: Story Canon Without Blanket Approval

- Date: 2026-12-25
- Status: Proposed (awaiting owner decision)
- Supersedes: None while Proposed
- Superseded by: None

## Context

ADR-0027 requires facilitator approval before any canon apply. The V2 goal is
collaborative storytelling; approving every invented name or rumour interrupts
play. Overview s2 notes the blanket rule needs a successor before automatic
apply ships.

## Decision

Proposed: upon acceptance, this ADR would supersede ADR-0027's human-approval
step only for the eligible facts below. Python MAY promote a non-mechanical
story fact to campaign canon without facilitator approval when all hold:

- It came from a player's or Narrator's accepted turn, or from a background
  agent through the validated intervention path.
- It is recorded with its source and is reversible.
- It does not contradict existing canon or an authored fact.
- It is scoped to one campaign.

Eligible kinds: names, relationships, rumours, minor people, minor places, and
descriptive detail.

Still not automatic: HP, items, coins, XP, conditions, quest completion, death
or resurrection, a player character's actions or beliefs, changes to authored
module facts, changes to shared authored assets, and anything Python cannot
check. These keep their existing owners and approval.

## Consequences

- Facilitators can review and undo promoted facts afterwards.
- Contradictions are kept as attributed claims, not canon.
- Until the owner accepts this ADR, story facts are stored as attributed memory
  only and ADR-0027 stays fully in force.

## Sources

- ADR-0007
- ADR-0027
- `plans/v2-narrative-overview.md` s2 and s7
- `a-report-152`
