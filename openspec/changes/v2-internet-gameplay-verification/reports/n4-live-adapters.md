# N4 R1 live-adapter boundary report

## Status: not a live-run instruction

PR-A2 supplies the adapter controllers, exact injected-port contracts,
deterministic fake ports, and provider-free tests. R1 adds guarded
`createRealPorts()` implementations for the supported local host lifecycle,
OpenTunnel lifecycle/recovery, explicit provider identity, and clock. The
factory requires its private capability, exact matches for both
`N4_LIVE_ADAPTERS_AUTHORIZED` and `N4_REAL_PORTS_ARMED` to the booking ID, and a
non-test runtime. Those code guards are not a booking or permission to run.
`live_adapters_unavailable` remains the stable refusal for missing guards or
required explicit provider identity.

No real port was invoked: no gameplay process, listener/server, tunnel,
browser, provider dispatch, or network request was performed. Adapter tests use
injected spies only. This is not live integration evidence or a primary
readiness judgment.

## Implemented R1 boundary

| Boundary | R1 behavior and remaining limit |
|---|---|
| `HostPort` | Prepares only the project-local `tmp/combat_capture` copy, starts the repository venv with browser opening disabled, tracks and terminates only its own PID, performs sharing/credential/revoke operations, and probes only ports 8360/8370 while recording 8357 untouched. `seedCanaries`, `snapshot`, `submitHostAction`, `cutAckNextSubmission`, and `restartOwnedServer` fail closed with `real_port_method_unimplemented`. |
| `TunnelPort` | Uses the N0-pinned OpenTunnel executable digest for the selected supported arm64 host, stages and re-verifies the exact digest-checked bytes in the private per-run runtime tree before executing that staged path, uses an isolated project-local XDG/runtime profile and argv-only bounded invocations, checks the exact 8370 route, and provides owned-process interruption/recovery/stop plus a public-only DNS-pinned HTTPS teardown observation. No external browser or tunnel execution was performed. |
| `ProviderPort` | Returns only an explicit provider/model identity bound to the manifest route; it does not dispatch provider calls. The N4 route remains deferred and the draft manifest has no frozen route. |
| `ClockPort` | Exposes checked UTC/monotonic values and bounded sleep through the injected system boundary. |
| `PlayerPort` | Every method fails closed with `external_client_agent_unavailable`; public-browser login/gameplay/evidence capture is not implemented. |
| `ExternalClientHandoffPort` | Fails closed with `external_client_agent_unavailable`; no operator invitation or private return channel is implemented. |

The authoritative extracted-binary digests and relative runtime paths are
`packaging/opentunnel-v0.6.2.manifest.json:26-27,37-38`. The Python manifest
reader validates the supported pairs at
`scripts/network_packaging/manifest.py:232-293` and enforces the exact
relative-path derivation at `scripts/network_packaging/manifest.py:271-277`;
the provider-free Node test invokes that reader and compares both values with
the runtime table. A missing platform pin fails closed with
`real_port_method_unimplemented`.

Do not infer a production bridge from N2/N3 scripts, or activate the bridge by
setting either environment variable alone. The checks and spy tests are
provider-free; they do not authorize live execution or establish gameplay
readiness.

## Remaining owner decisions and prerequisites

- Approve the full 12-cell host/client matrix, per-cell scenario depth, and
  supported browser-version policy; the draft matrix is not frozen.
- Select and approve the N4 model/provider route. The D5 numeric caps were
  ratified by `neq-n4-plan-accepted-20261205`, but the route remains deferred.
- Implement or explicitly defer the host-only S5/S6/S8 operations currently
  fail-closed; the tunnel lifecycle alone cannot supply restart, canonical
  snapshot, action, canary, or acknowledgement-cut evidence.
- Implement the external-browser and operator handoff ports, then finish the
  corresponding driver, collector, and remote-client verification work.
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
