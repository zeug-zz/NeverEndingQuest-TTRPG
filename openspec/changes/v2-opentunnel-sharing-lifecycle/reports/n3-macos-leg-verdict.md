# N3 macOS arm64 live leg verdict (attempt 28)

- Verdict: macOS arm64 live leg PASS. Overall N3 gate: PENDING (`is_gate_pass=false`) because linux-arm64 is BLOCKED owner-run-required per the frozen contract; nothing waived.
- Judged by the primary orchestrator and independently verified by the Overseer (ruling `neq-n3-macos-pass-linux-leg-20261202`, `2026-12-02T10:13:42Z`).

## Run identity and preflight

- Run: `run_id n3-20261202-attempt28`.
- Exact SHA: `5f048e4f9f82e557de9be02f4df4f5ed3b25d1f5` (`origin/main` after PR #216).
- Booking: `N3-live-20261202-attempt28`; window `2026-12-02T10:05:03Z-12:05:03Z`; authorizing ruling `neq-n3-pr216-merged-attempt28-20261202`.
- Manifest: `n3-live-lifecycle-v5`; digest `be40e93f63e05b9a0dc211c7cf46905740478a4e6312133d2c08339a97b05bde`.
- OD-6 preflight manifest digest: `d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648`; result `READY_FOR_PRIMARY_REVIEW` with zero infrastructure failures.
- Seed checks: 5/5. WebSocket client precheck passed.
- Calm window: 1235 s (load 1m<10, 5m<20).

## Platform and evidence

- Platform: macOS arm64; party size 1; host port 8360; player port 8370.
- Evidence path: `tmp/router-rollout/v2-network/n3/n3-20261202-attempt28/capture`.
- SHA256SUMS verified for `run.json`, `rows.jsonl`, `summary.json`, `provider-attempt-ledger.jsonl`, and `managed-host-output.json`.

## Row results

Execution order: L01-L07, L09, L08, L10. All rows PASS:

- L01 `sharing_inactive_no_listener_or_companion`
- L02 `identity_initialized_once_and_cleaned_up`
- L03 `public_player_boundary_verified`
- L04 `duplicate_start_idempotent`
- L05 `relay_loss_recovered_with_fresh_public_auth`
- L06 `credential_rotation_revoked_old_access`
- L07 `sharing_stopped_and_session_revoked` (2 closed-class unreachable observations)
- L09 `access_revoked_without_identity_rebootstrap` (unreachable-after-revoke rule, 2 observations)
- L08 `owned_host_exit_cleanup_and_restart_off` (`host_stop_mode graceful`)
- L10 `gate_profile_identity_and_processes_removed` (identity deleted and absent, ports free, no run processes, state root removed, companion preserved, 2 unreachable observations)

## Budgets and failures

- Provider attempts: 2 (cap 2), with 0 refusals.
- Cost: about USD 0.0014 (cap USD 0.05 combined per run, USD 1.00 total standing cap).
- Companion launches: 4 of 4. Identity up invocations: 1. Relay tunnel creations: at most 2.
- `infrastructure_failures []` and `semantic_failures []`.

## Post-run checks and platform status

- Independent checks: no listeners on 8360/8370; no opentunnel/run_web/gate processes; gate state parent `~/Library/Caches/neq-n3g` absent; booking released and live-window lock removed.
- Platform verdicts reported by the driver: macos-arm64 PASS (all-required-rows-pass); linux-arm64 BLOCKED (owner-run-required).

## Iteration history and remaining scope

- Attempts 17-27 each isolated one gate/contract defect (fixes in PRs #180, #189, #191, #195, #198, #206, #209, #211 (order L09 before L08, manifest v5), #212 (L09 unreachable-after-revoke), #216 (L10 unreachable-after-teardown)); no product defect remained after #198 and #206.
- Not claimed: Linux, x64, Windows.
- Remaining for N3: the owner-run Linux arm64 leg (see `n3-linux-leg-design.md` for the design; a contract revision is needed before Linux evidence can count).
