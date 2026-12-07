# N4 PR-2b Real Operator-Agent Boundary

## Scope and design

Task 7.3.6 adds a Node.js 22-or-newer operator launcher and the real client
boundary for the signed D19 step-script contract. `agent-main.mjs` checks the
runtime version, trust-key pin, launcher package, operator input files, and
runtime environment before handing signed script and claims bytes to the
existing CLI and step runner. The launcher uses Node standard-library modules
and local agent modules. It never launches a browser, contacts a host-control
route, or selects a provider.

The CLI verifies the signed script and booking claims, target binding, and
expiry before prompting for the one-time agent token. Authorization consumes
the token through the private replay ledger before the step runner can make a
network request. The runner executes the signed step sequence, collects only
the expected redacted evidence, and returns a checksummed bundle for primary
review.

## Target, DNS, TLS, proxy, and redirect policy

- The accepted target is exactly `https://<booked-hostname>/`: HTTPS, lowercase
  public DNS hostname, port 443, root path, and no query, fragment, or
  user-info. IP literals and reserved/local hostnames are rejected.
- DNS resolution requests all answers, accepts at most 32, and rejects the
  entire resolution if any answer is not public unicast. The client pins the
  first distinct validated address and supplies it through a hostname-checking
  lookup callback; the HTTP host and TLS server name remain the booked
  hostname.
- TLS certificate verification stays enabled, SNI is the booked hostname, and
  TLS is restricted to 1.2 or newer. Presence of any listed proxy environment
  setting or TLS override setting causes refusal; this includes proxy variables,
  `NODE_OPTIONS`, extra CA settings, and OpenSSL override variables.
- HTTP and WebSocket redirects are refused. No redirect target is followed.
- HTTP and WebSocket connection requests are capped at 30 seconds; the HTTP
  transport enforces a 20-minute elapsed-time budget across its operations.
  HTTP bodies, request bodies, headers, header count, and WebSocket
  frames/messages/queues have explicit size or count bounds.

The implementation chooses the more restrictive reading: any non-public DNS
answer, even alongside public answers, blocks the run; only the exact booked
origin is allowed; proxy/TLS override settings are refused rather than
interpreted; and redirects are never accepted.

## HTTP paths, cookies, and signed step mapping

The HTTP transport has a fixed endpoint table and does not accept caller-supplied
paths:

| Logical endpoint | Method and path |
| --- | --- |
| `shell` | `GET /` |
| `login` | `POST /api/player/login` |
| `snapshot` | `GET /api/player/snapshot` |
| `logout` | `POST /api/player/logout` |

The step-to-client mapping is fixed in `step-runner.mjs`. `login` performs the
shell challenge, login POST, snapshot GET, and player-socket handshake.
`snapshot` uses the snapshot GET. `select_pc` and `submit` use only the
corresponding Socket.IO player events. `await_condition` uses local session or
receipt state, the shell, or the snapshot according to the signed condition.
`reconnect` reads a snapshot and reconnects the player socket.
`stale_session_probe` and `stale_asset_probe` issue only the snapshot GET, with
the latter using a deliberately stale client-build identifier.
`disconnect` uses the logout POST. `host_surface_probe` and `canary_scan`
refuse closed; no host-control path or canary-disclosure path is implemented.

Cookies are held only in an in-memory jar. It accepts only
`neq_player_prelogin` and `neq_player_session`, requires Secure, HttpOnly,
SameSite=Strict, Path=/, and a bounded Max-Age, and refuses domain-scoped
attributes. The prelogin cookie is sent only for login; the session cookie is
sent only for snapshot, logout, and the socket handshake. Client cleanup
forgets cookies and closes the socket.

## WebSocket and Socket.IO player layer

The transport opens only
`/socket.io/?EIO=4&transport=websocket` on the booked TLS origin. It validates
the RFC 6455 upgrade response, disallows extensions/subprotocols and response
framing, and parses bounded WebSocket text frames. The Socket.IO session uses
only the `/player` namespace and the fixed client events
`player.snapshot.request`, `player.active_pc.select`, and
`player.input.submit`. Server messages are limited to player snapshot, event,
input receipt, and error messages.

Engine.IO open parameters, session identifiers, heartbeat ranges, Socket.IO
packet shapes, event payload keys, queue sizes, waiter counts, message history,
and timeouts are validated and bounded. Ping/pong is handled by the client;
unexpected packets, namespaces, binary frames, malformed UTF-8, overflow, and
timeouts fail closed.

## No-echo prompts and replay ledger

The agent token and player credential are accepted only from an interactive
TTY prompt with terminal echo disabled. The 43-character base64url token is
not accepted from argv or environment. Prompt handling restores terminal mode
and stream state on success, cancellation, EOF, or failure. The CLI does not
include secrets in its result object or status output.

The token is checked against the signed claims and current UTC validity window,
then its SHA-256 is atomically consumed before the first network request. The
default ledger is under the operator's home directory in `.n4-agent/ledger`.
Directories are required to be owned by the current UID with mode 0700;
ledger files are required to be regular, current-user-owned files with mode
0600. The implementation uses `O_NOFOLLOW`, exclusive creation, lstat/open
identity checks, bounded canonical ledger records, fsync, and rename. A
per-token-hash record stores only the hash and consumption timestamp, never the
raw token. Existing or malformed records refuse replay.

Windows does not have the required private-ledger implementation here. The
default launcher fails closed with
`windows_private_ledger_unavailable`; it does not substitute a weaker store.

## Launcher integrity and trust

`agent-integrity.mjs` contains the approved SHA-256 digest for each launcher
dependency. The launcher reads only allowlisted package paths, rejects
symlinks and unsafe file identity/size changes, and verifies file bytes before
entering the CLI flow. The booking-bound instruction sheet prints the
per-file digest list and a separate digest for `agent-integrity.mjs`, so an
operator can check the supplied package against the independently received
sheet before launch. The exact target, signed claims, script digest, public-key
pin, booking/run/cell bindings, and expiry are rechecked by the launcher path.

## Residual risks and unverified work

- The package self-check is invoked by the already-loaded launcher; it is not a
  pre-execution trust mechanism. The operator must independently verify the
  supplied launcher and integrity-module digests against the trusted
  instruction sheet before running it.
- JavaScript strings cannot be guaranteed to be erased from memory. Prompt
  buffers and references are cleared where practical, and secrets are not
  logged or persisted by this boundary, but runtime copies may remain until
  garbage collection.
- Host-surface and canary behavior remains intentionally unavailable and
  fail-closed.
- No live booking or operator run was performed. Actual external routing,
  DNS answers, certificate/SNI validation against the booked host, network and
  lane evidence, interactive TTY behavior, and primary-side review of a
  returned bundle remain unverified until an authorized live operator run.

## Provider-free verification record

- Five focused Node suites: 35/35 passed.
- External-client Node run: 73/75 passed. The only two failures were the known
  N3 leak-scanner handoff cases, which fail locally with an EPERM filesystem
  handoff; the scanner was not bypassed or modified.
- The requested Python wrapper was run from the worktree root using the
  repository venv because the worktree has no local `.venv`:
  `PYTHONPATH=. ../../.venv/bin/python -m unittest -q scripts.test_n4_run_drivers scripts.test_n4_gate_runner scripts.test_n4_gameplay_docs scripts.test_n4_gate_manifest scripts.test_n4_gate_failure_injection`.
  Result: `Ran 57 tests in 8.103s`; `FAILED (failures=2)`.
- One failing method is the nested handoff driver, whose two failing Node cases
  are the known scanner failures. The other is the gameplay-docs registration
  check, which reports the live-adapter test list missing because its source
  regex matches `_REAL_AGENT_NODE_TEST_PATHS` before `_NODE_TEST_PATHS`. No
  code or test fix was made during this bookkeeping-only follow-up; planner
  review is required for that additional check failure.

## Bookkeeping verification

- Strict OpenSpec validation: `Change 'v2-internet-gameplay-verification' is
  valid`.
- ASCII scan: 26 changed/new files scanned, zero non-ASCII bytes; added diff
  lines also contain zero non-ASCII bytes.
- `git diff --check`: exit 0.
- Path scan of `web/frontend/e2e/n4-run/agent`: no developer-specific
  absolute filesystem paths.
- Broad execution-construct scan: the `exec(` matches are regular-expression
  `.exec()` calls; the only other match is an existing
  `node:child_process` import in `agent/client-bundle-cli.mjs`. That utility is
  not in the real launcher import graph, and was not changed. No `eval(`,
  `new Function`, `compile(`, `node:vm`, `createServer`, or `.listen(` match.
- Host/URL substring scan: the only `startsWith`/`endsWith` matches are the
  bracketed-IPv6 rejection checks in `real/pinned-origin.mjs`; no URL suffix or
  substring matching is used to authorize a host.
