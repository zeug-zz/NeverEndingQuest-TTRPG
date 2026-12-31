# Tasks

Evidence goes in PR descriptions. The orchestrator owns the live verdict.

## 1. PR1 - gate, then threads reach the Narrator

- [x] 1.1 Owner/Overseer confirms: start slice 6 now; this cache is not the
      Narrator P5 agenda contract; default on; job cap; stream B coordination
      for `main.py` and save/restore. Verify: ruling recorded in PR1.
      Ruling `neq-a-pr280-people-weaver-20261225`: approved with changes. Start
      now; a disposable thread file, not the P5 agenda contract; on by default;
      job cap 500; two PRs (PR1 is tasks 1.2-2.2, PR2 is section 3); skip the
      router option if a plain skip does the job with less code.
- [x] 1.2 Red then green: `core/managers/world_weaver.py` store and block, the
      compose step and its block-metrics name, switch, `.gitignore`. Tests:
      no record or switch off is byte-identical; wrong campaign id, wrong
      module or location, bad file show nothing; 1-PC and four-PC. Verify:
      `scripts/test_world_weaver.py` (registered core), prompt assembly golden
      tests pass unchanged.
- [x] 1.3 Save includes the file; restore and reset delete it first and bump
      the generation. Tests: restore without the file leaves none; stale job
      cannot publish. Verify: `scripts/test_world_weaver.py`.

## 2. PR1 - places change while away (players notice)

- [x] 2.1 Red then green: router `allow_fallback`. Tests: False makes one
      provider, no notification; default unchanged. Verify:
      `scripts/test_llm_router.py`.
- [x] 2.2 Red then green: departure detection, worker, task policy, validation,
      job cap, one `main.py` call, preflight stub response. Tests: returns
      without waiting on a blocked fake call; first observation and same place
      make no call; timeout, quota, bad JSON and cap change nothing visible;
      party-member thread dropped. Verify: `scripts/test_world_weaver.py`,
      `scripts/test_task_policy_sampling.py`,
      `scripts/test_core_chat_request_contracts.py`, preflight stub tests.

## 3. PR2 - threads develop across returns (players notice)

- [x] 3.1 Red then green: earlier threads feed the next weave; player-invented
      details are carried, not revised. Tests with a fake provider: prior
      threads and player lines are in the request; invalid reply keeps the old
      record. Verify: `scripts/test_world_weaver.py`.
- [x] 3.2 Run the core tier, ASCII check and
      `openspec validate v2-world-weaver --strict`. Verify: results in PR2.
- [ ] 3.3 Orchestrator live session, 1-PC and four-PC (isolated capture, after
      preflight re-characterisation): invent a detail, leave, return. Human
      judges: change noticed, reason discoverable, nothing overwritten, no
      mechanics moved, no hidden reason blurted, no added reply delay. Verify:
      expected-versus-observed recorded; unobserved is not a pass.

## 4. Word travels

- [x] 4.1 Add optional non-party carriers to the existing weave and deterministic,
      once-delivered, room-scoped unconfirmed hearsay after at least one game
      hour (including correct midnight/month/year rollover), independent of
      job availability. No movement counters. Pick without marking; offer on up
      to three turns per room visit. Only a new accepted same-room Narrator reply
      that takes up the news atomically marks it delivered. Other turns do not
      consume the word; leaving,
      restart, Load and discard drop pending without delivery. Skip present/dead
      who and dead/party carriers; fail closed and recheck at render. Keep
      signsShown once per room visit. Ruling:
      `neq-a-frozen-word-travels-20261228`. Verify: stubbed 1-PC/four-PC tests in
      `scripts/test_world_weaver.py`, importing test modules, ASCII, diff check
      and `openspec validate v2-world-weaver --strict`; no live/model call.

## 5. People walk

- [x] 5.1 Optional `goes_to` on one thread, the stay rule, the game-thread move,
      and Save/Load/reset undo (ADR-0035; ruling
      `neq-a-people-move-reading-20261229`). Verify:
      `scripts/test_weaver_moves.py` (core, real Thornwood copies, 1-PC and
      four-PC), `scripts/test_world_weaver.py`, ASCII, diff check and
      `openspec validate v2-world-weaver --strict`; no live/model call.

## 6. Places change (TITAN step 4)

- [x] 6.1 Held room changes: two per area with one threat, two game-day steps,
      deed to ease or stop, neighbour sign, news once, Save/Load/reset undo, no
      area write. Verify: `scripts/test_weaver_places.py` (core, real Thornwood
      copies, 1-PC and four-PC), `scripts/test_weaver_moves.py`,
      `scripts/test_world_weaver.py`, ASCII, diff check and
      `openspec validate v2-world-weaver --strict`; no live/model call.

## 7. The enemy has a plan

- [x] 7.1 Python-picked foe in the daily assessment, one step told until one
      published proposal carries it, name and aim secrecy, Load/reset undo
      (rulings `neq-b-the-foe-has-a-plan-20261231`,
      `neq-b-foe-as-played-20261231`,
      `neq-b-arrival-by-meaning-20261231` point 2). Verify:
      `scripts/test_weaver_forces.py` (1-PC and four-PC), the other weaver test
      files, ASCII, diff check and `openspec validate v2-world-weaver`; no
      live/model call.
