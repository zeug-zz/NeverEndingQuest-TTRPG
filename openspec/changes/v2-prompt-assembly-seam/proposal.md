## Why

Narrator prompt assembly is spread across the game loop and history helpers. FR-23 Step 1 gives FR-31 and later work a common place to change composition after provider-free goldens establish what the router receives today.

## What Changes

- MUST capture exact outbound lists before extraction for seeded 1-PC and four-PC ordinary, retry, location transition, and combat cases.
- MUST move byte-provable assembly into one module with named, ordered blocks and debug-only byte counts. Preserve prompt wording, order, roles, truncation, layering, compression and caching.
- Out of scope: validation prompts, context views, Spatial S2a behavior, N4, and combat internals beyond the call site.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `narrator-p0-contracts`: extend the existing prompt byte-identity evidence to named block counts and the four paired fixture cases.

## Impact

- Shared Narrator path for 1-PC and multi-PC parties; existing callers keep their call and persistence behavior. Combat prompt output is also pinned.
- Provider outage, quota, terminal recovery and retry handling remain as they are today. No dependency or configuration changes.
- SHOULD use separate golden and extraction reviews if split. At most two PRs; put commands, results and SHA in PR descriptions.
