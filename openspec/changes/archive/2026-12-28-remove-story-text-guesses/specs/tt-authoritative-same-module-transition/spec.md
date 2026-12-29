## REMOVED Requirements

### Requirement: Same-module transition execution SHALL commit canonical location state before narration depends on it
**Reason**: One of its scenarios requires the deleted sublocation inference.
**Migration**: Replaced by 'Same-module transition SHALL commit location before dependent narration'.

## ADDED Requirements

### Requirement: Same-module transition SHALL commit location before dependent narration
For same-module movement, runtime SHALL commit canonical location state successfully before any downstream arrival or scene narration is treated as authoritative history.

#### Scenario: Successful same-module move commits tracker state
- **WHEN** a same-module `transitionLocation` request is validated successfully
- **THEN** runtime SHALL update canonical party location state to the destination before any arrival-dependent scene context is generated

#### Scenario: Failed same-module move leaves canonical location unchanged
- **WHEN** a same-module `transitionLocation` request fails validation or its canonical tracker commit fails
- **THEN** runtime SHALL preserve the prior canonical location state unchanged
