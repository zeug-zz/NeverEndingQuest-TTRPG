# Frontier Builder Profile

This repository is an independently developed fork (ADR-0031); upstream is
read-only reference material, not a compatibility target.

Purpose: keep OpenSpec artifacts reliable across capability tiers by separating
hard contract from flexible execution guidance. "Frontier" means the planner
tier, not a specific vendor or model: a fast builder tier and a frontier-class
planner tier MUST produce the same artifact contract.

The planner loads `15y-senior-coding-standards` when available. Delegated
builders receive the assigned constraints, not an assumption that they loaded
the global skill; local repository rules remain sufficient to complete the task.

## Scope and Evidence

- Production is the default for product code, services, and libraries. Use
  lightweight mode only for explicitly narrow scripts, prototypes, or docs;
  keep types, safety, bounded work, and nesting limits mandatory in either mode.
- State the task mode. Separate new/touched behavior from legacy baseline:
  require no new violations in touched logic and report known pre-existing debt.
- Keep compact, reusable evidence pointers to caller maps, contracts, and checks;
  identify warnings and missing/unavailable checks with their disposition.
- Reuse project-configured tools. Apply production build, formatter, lint, type,
  and focused-test checks to production work; lightweight work gets only narrow
  relevant checks, without invented gates.
- Warnings from configured code checks are errors. Resolve them or report the
  check as failed/blocked with evidence; do not suppress, downgrade, or relabel
  them as informational without an approved repository policy.
- For coordinated work, record the policy pin, concrete constraints and
  exceptions, interfaces, owners, consumers, and integration order once in the
  design. Preserve the approved standards revision; do not change standards
  retroactively.
- Lightweight scripts and prototypes are explicitly disposable; documentation
  depth should be proportional to the task.

## Two-Layer Contract

- Contract Layer (MUST)
  - Normative, testable, enforceable statements.
  - Uses SHALL/MUST language for requirements and failure semantics.
  - Defines invariants, compatibility boundaries, and verification expectations.

- Guidance Layer (SHOULD)
  - Preferred implementation sequence, hints, and style guidance.
  - Non-normative notes for performance, readability, or maintainability.
  - Never overrides a MUST contract.

Conflict resolution:

- If SHOULD conflicts with MUST, follow MUST.

This profile is the single detailed source for all OpenSpec tiers. `AGENTS.md`
and `openspec/config.yaml` point here rather than duplicating the rules.

## Minimalism Contract

- Default to the smallest change that satisfies the requirement; justify every
  addition and record the simplest alternative considered.
- Non-goals are binding; delete before adding; do not invent risks, edge cases,
  or migration work no requirement names.
- Budget the capability set and create one spec file per capability.

## Artifact Rules

- proposal.md
  - MUST: problem, observable outcome, scope, and non-goals; identify reuse
    considered and affected callers/features.
  - MUST: smallest capability set with exact paths (`skip_specs: true` when no spec-level behavior changes).
  - SHOULD: risks, fallback, compatibility impact, and seeding hints only when that surface exists.

- design.md
  - MUST: architecture boundaries, decisions, and the simplest alternative considered.
  - MUST: trace callers, dynamic references, affected features and tests; identify
    ownership, typed validated boundaries, and pure logic versus I/O.
  - SHOULD: migration, rollback, thread-safety, and observability notes only when that surface exists.
  - MUST specify applicable errors, bounded resources, timeouts, cancellation,
    retries, and idempotence. Use specific errors; loops and recursion MUST be
    bounded. Do not use `Any` or type ignores. Public interfaces need docs.
    Keep nesting at two levels or fewer. Add variants only for genuine
    multi-implementation needs and test them against a shared contract.
    Integrate real adapters only when isolated and authorized; keep UI
    action/state/data concerns in separate components.
  - MUST use UTC for applicable stored/transmitted timestamps and a monotonic
    clock for elapsed durations. Game-world time follows its domain clock and
    rules, not UTC or a monotonic clock.
  - Operational logs MUST be structured and carry correlation IDs where
    applicable. Acquired resources MUST be scoped and cleaned up on success,
    failure, and cancellation.
  - New tools and dependencies require owner approval.

- specs/*/spec.md
  - MUST: requirements and scenarios with explicit acceptance outcomes.
  - MUST: `### Requirement:` plus `#### Scenario:` (exactly 4 hashtags); `## Purpose` only for a new capability.
  - SHOULD: non-normative implementation guidance in separate guidance text.

- tasks.md
  - MUST: dependency-ordered, verifiable, requirement-traceable checkbox steps.
  - MUST: `- [ ]` / `- [x]` markers only; each task states its own verification.
  - MUST: state roles, gate owner, and prerequisites without model names. Keep
    task order; each production behavior slice gets its own builder task and
    red-green-refactor evidence. Characterize existing callers first; bug fixes
    first reproduce the bug. Include negative cases and all affected suites.
  - SHOULD: optional execution tips outside checklist items.

## Workflow Alignment

- `openspec/config.yaml` supplies CLI-injected context (required), per-artifact
  rules (additive), and apply/archive guidance (advisory); this profile supplies
  the durable KISS and two-layer contract those rules encode.
- For V2 work, proposals/designs/tasks MUST link the relevant section of the
  owning `plans/v2-*.md` plan and `plans/v2-narrative-overview.md`. Before every
  apply, read the current overview section 10, the linked
  `plans/v2-engineering-baseline.md` snapshot, and the CLI-returned change
  context. These expose dependencies, current
  status, and holds; they do not authorize implementation or live work and do
  not override OpenSpec acceptance criteria or accepted ADRs. Wave 1.5 baseline
  work MUST link the snapshot.
- Build loops implement one task per builder invocation with planner
  verification before the checkbox is marked complete.
- Before any apply, stop on held/blocked CLI state; never bypass it, implicitly
  resume, or skip tasks. Also inspect owner/workflow holds, archived research,
  and superseded work even when CLI reports ready; identify gate ownership and
  stop if unresolved. Follow CLI/profile state and first-unchecked ordering.
  Planner refreshes caller maps and instructions, verifies the diff, and reruns
  focused checks. Security decisions and live gates are non-builder work.
- Completion checks follow configured quality tools: build, formatter, lint,
  type checks, ASCII/strict change validation and main specs, affected suites,
  and mandated gates. Record unavailable checks and known debt explicitly; do
  not invent gates for documentation or weaken safety. Never claim an unrun
  check or gate passed. Never auto-commit, auto-push, or rewrite history.
- Production logic changes MUST leave no dead code, MUST NOT weaken tests, and
  MUST use characterization then failing regression test, minimal green fix,
  and refactor; refactor evidence stays in that behavior slice's task.
- V2 gameplay-facing tasks MUST state the player-visible outcome and preserve
  the boundary between Python-owned world/mechanical facts and LLM
  interpretation. Verify the player outcome, not only technical completion;
  shared-runtime changes include the 1-PC floor and applicable multi-PC
  coverage. Evidence MUST name its source SHA and scope and distinguish
  historical, primary-supplied, and rerun results, including known failures.
- OpenSpec verification uses `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate <change> --strict` and `.venv/bin/python -m py_compile <files>` where applicable, plus configured affected checks. Record warnings and unavailable checks with explicit disposition; never substitute a synthetic PASS.

## Runtime Authority

- `MULTIPLAYER_MODE` is compatibility-only: legacy false is read and warned
  once at startup, with no runtime effect. Do not add party-size gates.
- Python owns the host and canonical state. Pinned Firelight decides legality
  only for migrated rule families through the Python bridge; remaining families
  retain their Python guards.

## Style Targets

- Keep MUST statements specific and unambiguous.
- Keep SHOULD guidance concise so stronger models can optimize without drifting from contract.
- Prefer additive compatibility language where a fork requirement needs it; do not preserve legacy structure without a requirement.
- Do not hard-code change names or model IDs; reference `openspec list` and capability tiers.
