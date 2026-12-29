# tt-scene-plot-location-reconciliation Specification

## Purpose
TBD - created by archiving change tt-runtime-authority-repair. Update Purpose after archive.

## Requirements

### Requirement: Ambiguous or multi-target plot evidence SHALL fail open
Runtime SHALL NOT rewrite the current location from plot or encounter evidence.

#### Scenario: Multiple updated plot points in different locations
- **WHEN** a response updates plot points that resolve to different canonical locations
- **THEN** runtime SHALL inject no location commit

#### Scenario: Unknown plot point location mapping
- **WHEN** a response updates a plot point or encounter, whether or not it maps to a known location
- **THEN** runtime SHALL inject no location commit
- **AND** SHALL preserve existing location state
