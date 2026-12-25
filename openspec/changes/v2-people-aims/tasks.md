# Tasks

Planning is lightweight and ends with strict OpenSpec validation. The tasks
below are production work for a separately authorized apply. See
[slice 8](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24),
[TITAN P5](../../../plans/v2-titan-game-engine.md#p5---personification-and-narrator-presentation)
and [Narrator P5](../../../plans/v2-narrator.md#p5---conditional-agendas-and-prompt-alignment).
Before apply, read overview section 10, its linked engineering baseline and
the change context; respect current holds. Follow senior standards r0.1.0.
Builders implement each assigned task; the planner checks the caller map,
diff, focused evidence and shared-file integration before closing it. The
primary orchestrator owns the live verdict and the owner authorizes booking.

## 1. PR 1 - Aims and attributable knowledge in the Narrator

Prerequisites: #293 person fields; rebase on #290's lookup contract while
keeping #291's past record. No stream A runtime dependency for this PR.

- [ ] 1.1 **People remember plans they heard aloud.** Characterize current decision place, raw hearers, and typed witness links in `scripts/test_narrator_p1_regression.py`. Start with failing read cases for a no-sheet local hearer, later arrival, a whisper to someone else, same name elsewhere, moved/dead actor, missing place, a companion who heard and traveled, and one who joined later. Build a read-only view and clarify the existing hearer instruction without changing the recorder. Verify positive and negative cases, including incomplete evidence and restore/reset scope, with one and four PCs; confirm no new rows, links or identities are required. Refactor after green evidence.
- [ ] 1.2 **Aims are openings; Separate Narrator history from actor knowledge.** Characterize room and companion rendering and the #291/#290 history paths. First capture failing request cases for present companion/room aims, a known plan on just its reported hearers, the same plan in unscoped history, an unpaired secret and a legacy module. Integrate the read-only view and instructions in the usual prompt path. Verify focused Narrator regression, `scripts/test_prompt_assembly_goldens.py`, `scripts/test_core_chat_request_contracts.py`, and `scripts/test_companion_memory_parser_hardening.py`; confirm #293's raw-field player-facing exclusion and that source room files and history are not rewritten by the outbound projection. Refactor after green evidence.

## 2. PR 2 - A discoverable sign in the existing weaver

Prerequisites: both PR 1 and stream A's `feature/weaver-develop` integrated
before PR 2 starts. Preserve both prompt steps regardless of merge order.

- [ ] 2.1 **Away signs use local actor evidence.** Characterize A's departure, request and return rendering in `scripts/test_world_weaver.py`. Start with failing cases for private raw visit prose, wrong actor/evidence pairing, traveling companions/PCs, and an ordinary sheetless villain who was recorded hearing a plan. Reuse PR 1's local view and A's existing job/records. Verify scoped reply acceptance, unscoped record suppression, absent actors on return, off/failure behavior, destination isolation, restore/reset fencing, and one- and four-PC returns in that suite and the affected request contract suite. Refactor after green evidence.

## 3. Integration and owner-approved live review

- [ ] 3.1 **Planner: all requirements.** Verify the merged request paths and evidence from both PRs, no measured-file changes against the integration base, strict change validation, ASCII compliance and main-spec checks. Run applicable configured build, formatting, lint and type checks and all affected suites; record exact commands/results and unavailable checks or existing debt. If a measured edit is needed, report it for owner review before proceeding.
- [ ] 3.2 **Primary orchestrator: all requirements in live play.** After focused checks, obtain the existing zero-infrastructure-failure preflight for the exact SHA and separate live approval. Use the existing live session path for the two party shapes and the heard/unheard, changed route, discovery, return and reload cases in the design. Preserve scope, prompt/evidence and transcript excerpts, and record the actual player-facing outcome and the orchestrator's verdict. Keep incomplete if evidence is missing, even if provider-free checks are green.
