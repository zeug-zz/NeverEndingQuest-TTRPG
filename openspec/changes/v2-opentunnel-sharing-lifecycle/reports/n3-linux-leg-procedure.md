# N3 Linux arm64 owner-run procedure

This is an operator procedure for the separately authorized native-Linux N3
leg. It does not authorize a booking or establish a PASS. The primary
orchestrator owns the live gate; Docker on macOS is rehearsal only.

## Before starting

- Use a native Linux arm64 host and a clean checkout at the exact booked SHA.
- Confirm the pinned runner image is available and record its digest.
- Keep the provider key, Linux companion archive/checksum, and pinned player
  bundle/metadata sidecar in private owner-controlled files. Every file must be
  mode `0600`; the player pin must exist in the exact checkout.
- Use a fresh run ID and unused evidence path. Obtain the separate owner
  authorization, active booking, ruling, and UTC window before `run`.
- Never mount, copy, or expose the owner's `config.py`. The runner stages only
  the selected key and generates a minimal ephemeral config.
- Do not use port 8357, the installed campaign, a real provider during
  preflight, or a public network during rehearsal.

## Build and rehearsal

Build the pinned image from the clean checkout:

```sh
scripts/n3_linux_leg/run_n3_linux_leg.sh build \
  --run-id n3-linux-image-<unique-suffix> --sha <full-sha>
```

On the owner-approved host, a rehearsal uses network isolation and does not
create the owner lock or count as Linux gate evidence:

```sh
scripts/n3_linux_leg/run_n3_linux_leg.sh rehearse \
  --run-id n3-linux-rehearsal-<unique-suffix> --sha <full-sha> \
  --image-id sha256:<64-hex-image-id>
```

## Separately booked run

Run only after the exact-SHA provider-free OD-6 preflight and booking have been
reviewed. Before container creation, the host creates two user-defined bridge
networks with label `neq.n3.run=<run-id>`: an internal
`neq-n3-<run-id>-offline` network and an ordinary egress-enabled
`neq-n3-<run-id>-online` network. The run container starts attached only to the
internal offline network, so preflight has no external route. The container's
full preflight snapshot is copied to the host for leak scanning; the host
approves the report digest before lock creation. Before live access, the host
verifies the owner lock and pauses the container. It connects only the online
network, inspects that the paused container has exactly the offline and online
networks and no published ports, then disconnects the offline network and
verifies that exactly the online network remains. It leak-scans while paused
and unpauses only after all checks pass. Rehearsal is separate: it uses plain
`--network none` and never creates or connects either user-defined network.

On teardown the host removes the container with `docker rm -v`, removes both
networks by the run label, and postchecks that the container and networks are
gone and the pinned image ID is unchanged. Any failed check blocks the run.

```sh
scripts/n3_linux_leg/run_n3_linux_leg.sh run \
  --run-id <unique-linux-run-id> --sha <full-sha> \
  --image-id sha256:<64-hex-image-id> \
  --secret-file <private-provider-key-file> \
  --companion-archive <private-pinned-linux-asset> \
  --companion-sums <private-pinned-SHA256SUMS> \
  --player-bundle <private-pinned-player-bundle.tar.gz> \
  --player-bundle-sidecar <private-pinned-player-metadata.json> \
  --booking-id <approved-booking-id> \
  --authorizing-ruling <approved-ruling-id> \
  --window-start <UTC-ISO8601> --window-end <UTC-ISO8601> \
  --window-hours <1-3> \
  --confirm LINUX-N3-<unique-linux-run-id>-<first-12-sha-hex>
```

The runner fails closed on a dirty or mismatched checkout, reused evidence,
non-native host, invalid booking window, image mismatch, failed preflight,
secret leak, invalid owner lock, failed paused-network checks, or failed
container postcheck. Preserve the original redacted evidence under
`tmp/router-rollout/v2-network/n3/<run-id>/`; the returned tar and sidecar are
checksummed. Do not infer PASS from the container exit code or retry a failed
run automatically.

## Verify and return evidence

The owner may attest the exact installed tree without modifying it; the command
writes only a private, path-free JSON record:

```sh
PYTHONPATH=. .venv/bin/python scripts/network_packaging/installed_attestation.py attest \
  --install-root <exact-installed-tree> --expected-sha <full-sha> \
  --out <private-install-attestation.json>
```

Verify the returned bundle with the same private key file used for the run and,
for primary judgement, the matching install attestation:

```sh
scripts/n3_linux_leg/run_n3_linux_leg.sh verify-evidence \
  --evidence tmp/router-rollout/v2-network/n3/<run-id>.tar \
  --secret-file <same-private-provider-key-file> \
  --install-attestation <private-install-attestation.json>
```

Without `--install-attestation`, verification warns that
`install_attestation_checked=false`; this is not sufficient for primary
judgement. Return the original bundle, checksum sidecar, install attestation,
and verification result to the primary orchestrator. The primary and Overseer judge the Linux evidence together with
the matching macOS v6 evidence under the two-run rule. Linux driver parity
(increment B) and the owner instruction sheet (increment D) remain separate
prerequisites; no Linux live run is authorized until those are reviewed.

For the complete lifecycle contract, handoff details, and evidence layout, see
[`n3-live-gate-procedure.md`](n3-live-gate-procedure.md#linux-leg) and
[`n3-live-gate-contract.md`](n3-live-gate-contract.md).
