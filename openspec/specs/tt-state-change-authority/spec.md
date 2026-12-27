# tt-state-change-authority Specification

## Purpose

Keeps story text from changing game state by guesswork, so what is stored follows from an action, a command or a die.

## Requirements

### Requirement: Game state SHALL change only through an action, a command or a die
Place, items, HP, gold and party SHALL change only through an action, a command or a die. Story text alone SHALL NOT change them. The one permitted exception: when the player's typed line asks to go (recognized cues, including bare assent) and the reply narrates arriving at one named place, Python SHALL add a move proposal to that place, committed only if the ordinary transition resolves and validates, because it is the player's command.

#### Scenario: Story text describes a change nobody asked for
- **WHEN** a reply narrates the party elsewhere, a gift changing hands or an NPC tagging along
- **AND** there is no action, command or die, and the player did not ask to go
- **THEN** runtime SHALL NOT change place, items, HP, gold or party

#### Scenario: The player asks to go and the reply arrives
- **WHEN** the player's typed line asks to go
- **AND** the reply narrates arriving at one named place with no explicit location action
- **THEN** runtime SHALL add a move proposal to that place, committed only if the ordinary transition resolves and validates
