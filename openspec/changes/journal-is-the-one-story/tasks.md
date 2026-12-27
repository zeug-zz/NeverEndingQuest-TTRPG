## 1. Reconcile the existing runtime contracts

- [x] 1.1 Planner: compare PR #319 and the branch diff to the main specs; verify the removed writers and tools, retained UI and PDF behavior, and lifecycle history sync against their current call sites.
- [x] 1.2 Planner: reconcile the affected requirements; verify exact delta titles against the main specs, check ASCII, and run `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate journal-is-the-one-story --strict`.
