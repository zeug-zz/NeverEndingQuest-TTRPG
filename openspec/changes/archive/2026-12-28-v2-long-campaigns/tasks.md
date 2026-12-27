# Tasks

Evidence goes in PR descriptions. The orchestrator owns the live verdict.
`core/combat/` is read-only throughout.

## 1. PR1 - the talk reaches the Narrator

- [x] 1.1 Owner answers: earlier visits reach the Narrator; 60/40 instead of
      removing compression; instruction is enough for same-visit refusal.
- [x] 1.2 Red then green, 1-PC and four-PC on final outbound messages: 60/40
      trigger; past-record message including retries; older roster notes sent
      as the players' words. Verify:
      `scripts/test_runtime_context_hygiene_stabilization.py`.
- [x] 1.3 Update the block-metrics name, goldens and pinned assembly digest on
      purpose. Verify: `scripts/test_prompt_assembly_goldens.py`,
      `scripts/test_core_chat_request_contracts.py`,
      `scripts/test_narrator_p1_regression.py`, ASCII check,
      `openspec validate v2-long-campaigns --strict`.

## 2. PR2 - hooks follow the players

- [x] 2.1 Red then green in `core/ai/conversation_utils.py`: departure check
      from journal checkpoints; keep `plotHooks` after departure, marked as
      already offered on an earlier visit; list this place's unstarted side
      quests, marked the same way on a return. Confirm save and restore carry
      `journal.json`. Tests: first visit, return, no journal, other module,
      module files unchanged.
       Evidence: scripts/test_narrator_story_hooks.py red then 7 OK (1-PC and four);
       journal.json is in the save essential files and restore copies the save back.
       Side quests tie by location or area ID. Owner review: marked quests send
       title and mark only; unmarked quests still include the description.
- [x] 2.2 Red then green in `core/ai/prompt_assembly.py`: upcoming objectives
      mismatch fixed, later beats labelled as not a route, hooks-are-offers
       line. Verify: goldens, ASCII check, strict validate.
       Owner review: filter to active, eligible next and local beats. Evidence:
       outbound story hooks red then 14 OK (1-PC and four); goldens 4 OK with an
       authored link in the fixture and unchanged golden bytes; contracts 19 OK
       after re-pinning the Narrator assembly digest; context hygiene 12 OK.

## 3. Live verdict

- [ ] 3.1 Orchestrator isolated capture after preflight, 1-PC and four-PC, one
  Not run: no isolated 1-PC and four-PC long-session verdict with pending roll, earlier chronicle, declined-hook return and payload sizes; #291/#292 have provider-free coverage only.
      long session: an early promise in a long room talk; a pending roll; a fact
      from two rooms back after enough visits to form a chronicle; a refused
      hook, leave, return. Human judges: nothing lost or contradicted, past not
      narrated as present, refused hook not repeated, players not steered.
      Record payload sizes. Verify: expected-versus-observed; unobserved is not
      a pass.
