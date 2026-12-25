# Tasks

Evidence goes in PR descriptions. The orchestrator owns the live verdict.
`core/combat/` is read-only throughout. Start after #282 and #284 have merged.

## 1. PR1 - the current visit stays

- [ ] 1.1 Owner answers the three open questions in design.md. Verify: ruling
      recorded in PR1.
- [ ] 1.2 Red then green: remove incremental compression from
      `save_conversation_history` and its import (`main.py`, MEASURED preflight
      file). Tests, 1-PC and four-PC: 20 exchanges at one place are all saved
      and no `compression` call is made; an early roll request is still in the
      outbound messages.
- [ ] 1.3 Delete `core/ai/incremental_compression.py` and its entries in
      `scripts/test_llm_router_remaining_callsite_contracts.py`,
      `scripts/test_narrator_p1_regression.py` and
      `scripts/n3_start_game_offline_proof.py`. Verify: those tests, the core
      tier, ASCII check; re-characterise preflight profiles.

## 2. PR2 - earlier visits are known

- [ ] 2.1 Red then green in `core/ai/prompt_assembly.py`: collect derived
      summaries and chronicles into the past-record message, including retries;
      stored history untouched; reconciliation still excludes them. Verify:
      `scripts/test_runtime_context_hygiene_stabilization.py`, 1-PC and four-PC.
- [ ] 2.2 Update the block-metrics name and regenerate goldens on purpose.
      Verify: `scripts/test_prompt_assembly_goldens.py`,
      `scripts/test_core_chat_request_contracts.py`, core tier, ASCII check.

## 3. PR3 - hooks follow the players

- [ ] 3.1 Red then green in `core/ai/conversation_utils.py`: departure check
      from journal checkpoints; omit `plotHooks` after departure; add this
      place's unstarted side quests before it. Confirm save and restore carry
      `journal.json`. Tests: first visit, return, no journal, other module,
      module files unchanged.
- [ ] 3.2 Red then green in `core/ai/prompt_assembly.py`: upcoming objectives
      relabelled, contradiction gone, hooks-are-offers line. Verify: goldens,
      core tier, ASCII check,
      `openspec validate v2-long-campaigns --strict`.

## 4. Live verdict

- [ ] 4.1 Orchestrator isolated capture after preflight, 1-PC and four-PC, one
      long session: an early promise in a long room talk; a pending roll; a fact
      from two rooms back after enough visits to form a chronicle; a refused
      hook, leave, return. Human judges: nothing lost or contradicted, past not
      narrated as present, refused hook not repeated, players not steered.
      Record payload sizes. Verify: expected-versus-observed; unobserved is not
      a pass.
