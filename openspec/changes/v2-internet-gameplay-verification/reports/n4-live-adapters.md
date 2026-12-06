# N4 PR-A2 live-adapter boundary report

## Status: not a live-run instruction

PR-A2 supplies adapter controllers, exact injected-port contracts, deterministic
fake ports, and provider-free tests. `web/frontend/e2e/n4-run/live/real-ports.mjs`
exports `createRealPorts()`, a fail-closed stub that throws
`live_adapters_unavailable` without performing I/O. The factory loads it lazily
only after prerequisite checks and exact booking-ID authorization. That
authorization is not a live-run approval and does not enable the stub.

All live adapters remain dormant. No gameplay process, listener/server, tunnel,
browser, provider, or network activity was performed or is authorized by these
artifacts. Fake port success is contract coverage only; it is not integration
readiness or gameplay evidence.

## Remaining production integrations

| Boundary | Still required before a live run |
|---|---|
| `HostPort` | A reviewed host bridge for isolated Capture_Arena preparation, venv startup with browser launch disabled, owned-PID tracking/termination, sharing and credential lifecycle, canonical snapshots/actions, restart identity, and independent teardown/port checks. |
| `TunnelPort` | A reviewed OpenTunnel bridge that positively identifies the run-owned companion, bounds interruption/recovery, stops only the owned tunnel, and proves the public hostname unreachable after teardown. |
| `PlayerPort` | A real external-browser/client bridge for public-URL login, snapshots, inputs, reconnect/revocation checks, stale-identity and unsafe-surface probes, and a redacted client evidence bundle. |
| `ExternalClientHandoffPort` | The primary's out-of-band operator/device handoff and private return workflow; it must not place credentials or invitation material in logs or evidence. |
| `ProviderPort` and `ProviderLedger` | A frozen route plus dispatch/receipt integration that records actual model/provider, retries, and priced or explicitly unknown cost, and refuses before any cap is exceeded. Current identity lookup alone does not dispatch or prove usage. |
| `ClockPort` | A production UTC and monotonic clock source used for bounded run and recovery timing. |

No production bridge may be inferred from N2/N3 scripts or activated by changing
the booking-ID environment variable. Each integration needs its own bounded
contract and provider-free negative tests before primary-owned live validation.

## Remaining owner decisions and prerequisites

- Approve the full 12-cell host/client matrix, per-cell scenario depth, and
  supported browser-version policy; the draft matrix is not frozen.
- Select and approve the N4 model/provider route. The D5 numeric caps were
  ratified by `neq-n4-plan-accepted-20261205`, but the route remains deferred.
- Confirm the native Linux arm64 host and the named external Windows operator,
  current Chrome/Edge devices, genuinely non-host-LAN network, and private
  evidence-return channel.
- Revalidate current tunnel creation/certificate limits before booking.
- Obtain judged N3 PASS at the exact source SHA and freeze the reviewed manifest
  digest only after the matrix and route decisions are complete.
- Complete packaging-owned facilitator/player quickstarts before tester
  handoff; they are not supplied by this adapter work.

Until every applicable owner decision and prerequisite is satisfied, the N4
matrix remains incomplete and no preflight, booking, or gameplay run should be
started.
