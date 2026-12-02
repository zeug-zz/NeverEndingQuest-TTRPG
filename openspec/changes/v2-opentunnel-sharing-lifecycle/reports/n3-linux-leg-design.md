# Owner-run Linux arm64 N3 live leg design

Status: design recommendation only. No live command, booking, code change, or
platform verdict is authorized by this report. Paths and line references below
are relative to the repository root.

## Ten-line decision and risk summary

1. Run on an owner-controlled native Linux arm64 host; Docker is isolation, not proof of native Linux behavior.
2. Reuse the pinned OpenTunnel v0.6.2 Linux arm64 asset with executable SHA-256 `7876ca698377c11b56781e5577258aa6b73ae763a062fbcdebfa14df2d9edac1`.
3. The preflight accepts Linux, but the live driver rejects it and has Darwin-only companion, preflight-identity, and environment checks.
4. Add fail-closed Linux `/proc` environment identity while retaining bounded process census, executable, ancestry, UID, and port proof.
5. Preserve the exact clean Git checkout and common directory read-only; N0's host identity file cannot replace N3 source hashing.
6. Build a Linux `.venv` from the full pinned project lock; never mount or execute a macOS `.venv`.
7. Keep ports inside a private container network namespace with no published ports, host PID namespace, Docker socket, or extra capabilities.
8. Booking-free work stops at plan, image checks, offline tests, and approved provider-free preflight; a real relay run is never booking-free.
9. Keep N3 rows, order, and resource caps frozen, but revise platform verdict/lock policy and manifest before Linux evidence can count toward PASS.
10. Main risks are secret-bearing `config.py` copy, unverifiable `/proc`, cross-architecture emulation, and a second L03 provider budget.

## 1. Current platform blockers

The product packaging already has a pinned Linux arm64 OpenTunnel asset. The
manifest gives its archive digest, executable digest, and install-relative
runtime path (`packaging/opentunnel-v0.6.2.manifest.json:29-38`); the companion
resolver supports only the approved Darwin/Linux arm64 pairs and maps Linux
`aarch64` to `linux-arm64` (`web/extensions/opentunnel_sharing/companion.py:31-54`).
The process census also has a bounded Linux `/proc` backend scoped to the
current UID (`web/extensions/opentunnel_sharing/native_process_info.py:182-220`).
Linux systemd/user-service observation and a fail-closed proof for a container
without systemd are implemented (`web/extensions/opentunnel_sharing/identity_bootstrap.py:852-914,1612-1640`).

The live N3 path is not Linux-ready:

- `check_workspace_identity()` maps `linux-arm64` but then rejects every key
  except `macos-arm64` (`scripts/n3_live_lifecycle_gate.py:8035-8065`).
- Companion verification rejects non-macOS and hard-codes the Darwin resolver
  and binary path (`scripts/n3_live_lifecycle_gate.py:7996-8032`).
- Live preflight validation requires `identity.platform == "darwin-arm64"`
  (`scripts/n3_live_lifecycle_gate.py:7597-7618`), although the provider-free
  preflight accepts both approved platform keys
  (`scripts/n3_lifecycle_gate.py:58,367-379,1720-1749`).
- The live process-ownership proof checks the companion environment only on
  Darwin using `KERN_PROCARGS2`; Linux falls through without an equivalent
  check (`scripts/n3_live_lifecycle_gate.py:6610-6711,6818-6829`). The shared
  process record contains bounded executable/argv facts but no environment
  field (`web/extensions/opentunnel_sharing/native_process_info.py:54-65`).
- `derive_verdicts()` labels the observed row set as macOS and always emits
  Linux `BLOCKED/owner-run-required`; current tests intentionally assert both
  behaviors (`scripts/n3_live_lifecycle_gate.py:8824-8870`,
  `scripts/test_n3_live_lifecycle_gate.py:7441-7447`). Merely removing the
  platform rejection would therefore misattribute Linux results.
- OD-6's default port inspector is read-only but invokes `lsof` only and
  reports `unknown` if it is missing or inconclusive
  (`scripts/n3_lifecycle_gate.py:527-564`). The existing N0 wrapper does not
  declare `lsof` as an installed dependency (`scripts/network_spike/run_linux_leg.sh:94-105`).

The Linux work must close each gap before any live booking. In particular, add
a bounded `/proc/<pid>/environ` comparator that checks only the fixed expected
companion keys, rejects missing/duplicate/malformed values, returns no raw
values, and fails closed on unreadable or oversized observations. Preserve the
existing exact executable, current-UID, ancestry, process-start, and owned-port
checks. Do not treat a process name or an unavailable `/proc` read as ownership.

## 2. Container and host setup

Use the existing N0 base image as a starting point:
`python:3.13-slim-bookworm@sha256:281d39ff02e3b389401586134ff9e6572954687822a58055ec07a60ded4e0b7f`
(`scripts/network_spike/run_linux_leg.sh:9-14`). Build and pin a separate N3
runner image for `linux/arm64`; the final image must include the full
`requirements-lock.txt`, `git`, and `/usr/bin/lsof`. The 19-line N0 spike lock
is deliberately not the game runtime dependency set
(`scripts/network_spike/requirements-spike.txt:1-19`); the project lock pins 73
packages (`requirements-lock.txt:1-73`). Record the final image digest and
verify the image architecture before booking. Resolve OS package versions
before the live window; do not run an unpinned package install during the
booked leg.

Run that image on a native Linux arm64 owner host. Record host-side `uname -m`
and Docker architecture as well as the in-container architecture; an arm64
container under macOS Docker Desktop or cross-architecture emulation is not
evidence of a native Linux host leg. The N0 wrapper is a useful isolation
pattern, not a complete N3 runner: it uses a private PID namespace, bridge
network, read-only root, dropped capabilities, no-new-privileges, resource
limits, same-UID execution, and no published ports or Docker socket
(`scripts/network_spike/README.md:103-145,159-191`).

Recommended N3 container boundary:

- Run as the owner UID/GID with `--init`, `--read-only`,
  `--cap-drop=ALL`, `--security-opt=no-new-privileges`, bounded PIDs/memory/CPU,
  and the default private PID namespace. Do not use `--privileged`,
  `--network host`, `--pid host`, devices, or the Docker socket.
- Use bridge networking for the live run's necessary outbound relay/provider
  traffic, but publish no container ports. The host and player listeners stay
  on `127.0.0.1:8360` and `127.0.0.1:8370` inside the container; the tunnel
  targets only the player listener. The provider-free preflight must make no
  DNS, relay, provider, or public-network request.
- Mount the exact clean worktree and its Git common directory read-only at
  stable paths. Mount only the per-run `tmp/combat_capture`, evidence output,
  and Linux `.venv` as writable scratch. Keep the capture/evidence mount
  project-relative at the paths expected by the driver.
- Do not mount the host `.venv`. Create a disposable Linux venv at the expected
  `<repo>/.venv` path through a dedicated writable mount, populated from the
  pinned project lock before the live command.
- Put gate state on a short-path, mode-0700 container tmpfs, e.g. a private
  cache base under `/run/n3`; set `XDG_CACHE_HOME` and `HOME` accordingly.
  The driver derives `neq-n3g/<id8>` below that base and enforces the socket
  path limit and safe teardown (`scripts/n3_live_lifecycle_gate.py:558-599`).
  Do not add systemd to the container; Linux identity bootstrap already has a
  fail-closed no-service-manager check.

Secret handling is a pre-run design gate, not an image-build detail. The
Capture_Arena seeder requires and copies `config.py` with `shutil.copy2`
(`scripts/seed_combat_capture.py:84-106,290-311`), then patches its copy
(`scripts/seed_combat_capture.py:347-355`). The managed host's environment
intentionally excludes inherited secrets (`scripts/n3_live_lifecycle_gate.py:7024-7057`).
Therefore, do not mount the owner's full `config.py`, bake it into an image,
put provider keys in Docker arguments/environment, or copy the full local
configuration into retained evidence. Before implementation, define and test
a sandbox-only configuration input containing only the L03-selected provider
credential, delivered through a private ephemeral secret mount and removed
during teardown. If that path cannot be proven not to leak, stop before
booking.

## 3. Source and runtime identity

N3 identity is stronger than a commit string. The preflight reader records Git
HEAD, full worktree cleanliness, common Git directory, hashes of an explicit
source set, the dependency lock, route contract, and the combined identity
freeze (`scripts/n3_lifecycle_gate.py:382-422`). The live driver compares the
preflight SHA and identity hashes before side effects, then verifies the
booking lock against the run, SHA, preflight, and platform
(`scripts/n3_live_lifecycle_gate.py:9114-9159`).

Inside the container, require all of the following before the live command:

1. `git rev-parse HEAD` equals the booked full SHA and `git status
   --porcelain --untracked-files=all` is clean.
2. The read-only checkout, Git common directory, preflight report, and lock
   record are the exact objects named by the booking. The `.venv` and scratch
   mounts must be ignored and must not alter the hashed source set.
3. The Linux preflight reports the same SHA, clean state, source-file hash,
   dependency-lock hash, route-contract hash, identity-freeze hash, and frozen
   preflight manifest digest that the Linux live command validates.
4. Evidence records the N3 source identity plus the N3 runner image digest,
   host/container architecture, Python version, and installed companion SHA.
   Do not substitute the N0 `build-identity.txt` fallback: N0 uses it only
   when Git is unavailable (`scripts/network_spike/n0_driver.py:575-589`),
   while N3 must verify live source and lock hashes.

The capture copy's OpenTunnel must be installed and digest-verified inside
`tmp/combat_capture`, not merely in the repository root. For Linux the expected
path is
`runtime/opentunnel/v0.6.2/opentunnel-linux-arm64/opentunnel`, with the pinned
manifest digest above. Do not download/install during the live gate; the
existing primary procedure already separates operator installation from the
driver (`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-procedure.md:71-107`).

## 4. Booking-free boundary

There is no booking-free live mode. `plan` is explicitly side-effect-free and
the `--help`/static image checks and provider-free unit tests may run without a
live booking (`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-procedure.md:42-58`). The OD-6 preflight
uses a stub companion, zero provider attempts, and zero relay connections; it
does not establish a live PASS. It does use ports 8360/8370 and the shared
preflight lock, so the owner must approve and serialize that preflight window
(`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-lifecycle-gate-procedure.md:60-82,84-99`).

The real Linux N3 run is a separately authorized live leg. It requires a fresh
exact-SHA provider-free preflight, a matching live-window booking/lock, a unique
run ID, and the required CLI booking fields before any side effects
(`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-contract.md:22,40-60`;
`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-procedure.md:177-186,242-257`). It may create a real
public tunnel and makes exactly two ordered L03 provider attempts, with no
fallback/retry and a combined per-run cost cap of USD 0.05
(`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-contract.md:9,28-36`). A synthetic or provider-free
container smoke test can validate Linux mechanics but cannot replace this
booking or count as Linux N3 completion. Do not add an `--unbooked-live` switch.

## 5. Linux preflight and gates before booking

Run the provider-free OD-6 preflight in the same pinned Linux arm64 image and
exact clean checkout intended for the live run. Use a fresh run ID and the
same full SHA, repository-root CWD, and `PYTHONPATH=.`. Confirm all declared
preflight rows and teardown checks pass, the infrastructure-failure list is
empty, the Linux port observer can prove 8360 ownership and 8370 availability,
and the report remains `gate_verdict=PENDING` and `is_gate_pass=false`
(`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-lifecycle-gate-procedure.md:34-56,58-99`).

Before this can work, change the live preflight validator to accept the
platform-specific identity for the selected run and still compare every source,
lock, route, and identity hash. A macOS preflight must not authorize Linux, nor
vice versa. The Linux image must provide `lsof` at a path searched by
`SystemPortInspector`; missing, malformed, or incomplete observations remain
unknown/BLOCKED, never "free". Do not replace the frozen read-only port
observation with bind-to-probe logic.

The current Linux provider-free preflight already checks exact SHA, clean
worktree, approved platform, CWD, `PYTHONPATH`, and frozen manifest
(`scripts/n3_lifecycle_gate.py:1720-1749`). The issue is the live driver's
Darwin-only preflight identity predicate, not an absence of Linux mapping in
OD-6. Require a fresh Linux preflight after that validator and the container
image are frozen; do not reuse the macOS preflight or lock.

## 6. Evidence return and review

Give the container a single private writable host mount for the exact
run-specific evidence path; keep source and Git metadata read-only. Preserve
the contract layout under
`tmp/router-rollout/v2-network/n3/<run-id>/capture/`, including `run.json`,
`rows.jsonl`, `summary.json`, provider-ledger copy, managed-host output
counters, and `SHA256SUMS` (`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-contract.md:155-196`).
Add a host-side postcheck containing container exit status, exact container
removal, pinned image digest, host/container architecture, and UTC completion
time, following the N0 wrapper's post-run checks
(`scripts/network_spike/run_linux_leg.sh:109-144`).

Return the original redacted files; do not reconstruct a PASS from Docker's
exit code or stdout. Review the row order and all ten rows, expected versus
observed checks, provider ledger and both priced L03 receipts, their order and
combined cost, companion counters, ports/process ownership, state-root
teardown, and every checksum. Evidence must omit raw host output, invitation
URL/host, tunnel ID, credential, cookie, CSRF token, and raw cache path; only
the contract-approved state-root ID and path hash may be present
(`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-contract.md:178-196`). Preserve FAIL/BLOCKED evidence
and teardown failures for owner review; do not retry automatically.

Use a distinct run ID and evidence directory for the Linux platform leg. The
reviewed contract must define a separate, deterministic cross-run roll-up that
binds the macOS and Linux run IDs, full SHA, source/route/lock hashes, and
manifest revisions. Never overwrite a prior `capture` directory.

## 7. Focused verification

Add/extend provider-free tests before owner execution:

- `scripts.test_n3_live_lifecycle_gate`: Linux acceptance, wrong-platform
  preflight rejection, Linux companion path/digest, Linux lock platform,
  correctly attributed Linux verdicts, aggregate verdict rules, and fail-closed
  refusal before side effects.
- Linux environment-identity tests: exact required keys, missing/duplicate
  keys, malformed/oversized/unreadable `/proc/<pid>/environ`, wrong values,
  process-exit races, no secret values in diagnostics, and Linux process
  ancestry/UID/executable mismatch.
- `scripts.test_n3_lifecycle_gate`: Linux `lsof` available/free/occupied/error
  behavior, no bind probe, incomplete port observations, and exact Linux
  preflight identity.
- `scripts.test_opentunnel_process_info` and
  `scripts.test_opentunnel_identity_bootstrap`: Linux `/proc` census bounds,
  systemd-present/absent/unknown behavior, and current-user ownership.
- `scripts.test_network_package_manifest` and
  `scripts.test_opentunnel_companion`: preserve the exact Linux arm64 asset
  pin and reject an altered digest or path.
- Container-level provider-free smoke: execute plan and OD-6 with a stub
  companion, confirm no public ports, relay/provider/DNS access, unexpected
  process, secret-bearing output, or leftover container/state.

Run the focused tests with the Linux runner's `.venv` and repository path, for
example:

```sh
PYTHONPATH=. .venv/bin/python -m unittest -q \
  scripts.test_n3_live_lifecycle_gate \
  scripts.test_n3_lifecycle_gate \
  scripts.test_opentunnel_process_info \
  scripts.test_opentunnel_identity_bootstrap \
  scripts.test_network_package_manifest \
  scripts.test_opentunnel_companion
python3 scripts/check_ascii_compliance.py --summary-only
OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate --specs
```

The design task itself must run only documentation/ASCII/status checks. It must
not run the live driver, Docker, public tunnel, provider, or booking.

## 8. Recommended implementation increments

1. **Owner/Overseer freeze:** approve whether the Linux result will participate
   in overall N3 PASS; approve the platform evidence roll-up and macOS evidence
   carry-forward rule before changing the frozen manifest.
2. **Runner and secrets boundary:** build the digest-pinned Linux arm64 image
   with full lock, Git, and `lsof`; define read-only source/Git mounts,
   disposable Linux `.venv`, state tmpfs, evidence mount, and key-minimal
   sandbox configuration. Prove image architecture and cleanup without a
   provider or relay.
3. **Linux fail-closed parity:** add `/proc` environment identity, choose
   companion asset/path by actual platform, make live and preflight identity
   checks platform-specific, bind the lock to the platform, and emit correctly
   attributed platform results. Keep unknown observations BLOCKED.
4. **Offline regressions:** add the tests in section 7; run focused suites and
   the provider-free container preflight. Confirm zero infrastructure failures
   at the exact SHA and that no gate PASS is emitted.
5. **Owner booking and live leg:** after independent review, create a fresh
   Linux preflight and exact-SHA owner booking; execute the frozen rows once,
   preserve evidence, and do not auto-retry.
6. **Evidence reconciliation:** validate checksums, row/receipt/cap evidence,
   teardown, and secret redaction; apply only the reviewed cross-platform
   roll-up. Keep N3 pending if either platform is missing, blocked, or has
   incomplete evidence.

## 9. Risks and trade-offs

- **Container fidelity:** Docker on a macOS host or QEMU can look like Linux
  arm64 while relying on a different host kernel. Require native Linux arm64
  owner-host evidence; container `uname` alone is insufficient.
- **Environment ownership:** Linux currently lacks the Darwin environment
  check. `/proc` can be restricted or disappear during a process race. Unknown
  must block; never weaken ownership to argv/name matching.
- **Secret copy:** the seeder copies `config.py`, while the live host excludes
  inherited secrets. A key-minimal ephemeral config input is a prerequisite;
  full host config in a mounted tree, image layer, command, environment, or
  artifact is not acceptable.
- **Port observations:** lsof availability and process visibility depend on the
  image and PID namespace. Missing lsof or ambiguous ownership must block.
- **Run budget:** a Linux L03 is another live run with exactly two provider
  attempts and up to USD 0.05 combined cost. It needs its own explicit booking;
  no budget from the macOS run is silently reused.
- **Evidence policy:** separate run IDs require explicit cross-run identity and
  manifest reconciliation. A green Linux run cannot override a failed/missing
  macOS run, and an exit code cannot establish PASS.

## Frozen-contract impact

The current v5 contract already names Linux arm64 as an owner-run-required
blocker, but it defines the live run as macOS-only and freezes Linux as
`BLOCKED/owner-run-required`
(`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-contract.md:5-20,38,187-196`). Its live manifest also
hard-codes that Linux verdict (`scripts/n3_live_lifecycle_gate.py:625-635`),
and the booked lock example fixes `frozen_caps.platform` to
`macos-arm64` (`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-contract.md:40-60`). The task list says
the overall gate remains pending until a separate owner-run Linux leg is
complete (`openspec/changes/v2-opentunnel-sharing-lifecycle/tasks.md:46`), but current driver output cannot represent that
completion.

The currently frozen live manifest is
`n3-live-lifecycle-v5` / `be40e93f63e05b9a0dc211c7cf46905740478a4e6312133d2c08339a97b05bde`;
the OD-6 preflight manifest digest is
`d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648`
(`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-live-gate-contract.md:5-7`;
`openspec/changes/v2-opentunnel-sharing-lifecycle/reports/n3-lifecycle-gate-procedure.md:7-16`).

Recommendation: issue a reviewed contract revision and new manifest ID/digest
before implementation or booking. Change only the platform-run policy,
platform-bound lock values, evidence schema/roll-up, and Linux execution
procedure. Keep the frozen L01-L10 definitions/order, per-row and run
deadlines, retry policy, provider/tunnel caps, ports, safety boundaries, and
state-root/redaction policy unchanged. The revision must explicitly decide
whether exact-SHA macOS v5 evidence can be carried forward or whether macOS
must be rerun under the new digest. Without this revision, Linux evidence may
be retained as a diagnostic but must remain BLOCKED and cannot complete N3.
