## REMOVED Requirements

### Requirement: Runtime SHALL auto-commit legal narrated travel on clear travel-intent turns
**Reason**: The travel guard now only validates; the descent path is deleted.
**Migration**: Use a transitionLocation action (or the existing cross-module updatePartyTracker action). Python adds a move only when the player's line asked to go and the reply narrates arriving at one named place.

### Requirement: Runtime SHALL preserve in-transit progress when travel is clear but arrival is not exact
**Reason**: progress_in_transit injected time and state nobody asked for.
**Migration**: Travel without arrival changes nothing.

### Requirement: Committed same-module movement SHALL be reconciled or rejected
**Reason**: A legal resolved destination without arrival is now accepted and moves nobody.
**Migration**: Use a transitionLocation action (or the existing cross-module updatePartyTracker action). Python adds a move only when the player's line asked to go and the reply narrates arriving at one named place.
