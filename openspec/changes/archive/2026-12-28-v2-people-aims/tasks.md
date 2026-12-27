# Tasks

The planner owns verification and task closure. The primary orchestrator owns
the live verdict and the owner authorizes booking. Follow senior standards
r0.1.0 and the [release-line guidance](../../../plans/v2-narrative-overview.md#release-line-and-lean-delivery-rules-2026-12-24).

## 1. PR 1 - What the people here have heard

- [ ] 1.1 Add the bounded read-only outbound hearing block and the story-moment audience and portrayal instructions. Keep authored room fields and accepted-moment recording untouched. Start with failing final-message unittest assertions for one and four PCs: reported hearing, a whisper to someone else, later arrival, hearing across rooms, a named monster in the current room, a witness-linked companion and a later joiner, duplicate current-room names, other campaigns and modules, and missing or malformed evidence. Verify the intended instruction-only changes to the no-evidence request goldens and pinned digest; run focused checks serially, git diff --check, ASCII on changed files, and strict OpenSpec validation.
  Superseded by #284: #295 landed the first hearing block, #298 refined duplicate handling and #284 changed the outbound contract and tests; the original checklist is not verification of final behavior.

## 2. PR 2 - Departed room (planned only in PR 1)

- [x] 2.1 After the weaver and PR 1 integrate, add the departed room's hearing block and one knowledge-limited portrayal instruction to the existing weaver request. Preserve its current input, departure triggers and records, including older threads. Verify the addition without a new source reference, record marker or return filter.

## 3. Integration and owner-approved live review

- [ ] 3.1 Planner: verify both merged seams, focused evidence, no measured-file changes, and strict change validation.
  Not run: no consolidated planner close-out for both merged seams, focused evidence, measured-file review and strict validation at the audited code.
- [ ] 3.2 Primary orchestrator: with the existing exact-SHA preflight and owner approval, include the spoken-aloud vs whisper and late-arrival cases in the one live session, not a new gate. Check that companions pursue aims without forcing outcomes, that a villain remembers a plan they heard after moving, and that uninformed people do not act on it.
  Not run: no recorded exact-SHA approved live verdict covering spoken-aloud vs whisper, late arrival and actor portrayal after movement.
