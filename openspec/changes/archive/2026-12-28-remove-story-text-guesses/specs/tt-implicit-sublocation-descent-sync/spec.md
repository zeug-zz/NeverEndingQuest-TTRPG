## REMOVED Requirements

### Requirement: Runtime SHALL reconcile implicit same-module sublocation descent when one adjacent authored target is uniquely provable
**Reason**: Scene wording moved the party without being asked.
**Migration**: Use a transitionLocation action (or the existing cross-module updatePartyTracker action). Python adds a move only when the player's line asked to go and the reply narrates arriving at one named place.

### Requirement: Inferred sublocation commit SHALL remain narrow and fail open on ambiguity
**Reason**: There is no inferred sublocation commit.
**Migration**: Use a transitionLocation action (or the existing cross-module updatePartyTracker action). Python adds a move only when the player's line asked to go and the reply narrates arriving at one named place.
