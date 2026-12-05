# N4 release evidence index

This provider-free handoff index binds primary-judged N3/N4 verdict records to
the exact tested source SHA, frozen N4 manifest, sealed N4 evidence bundle,
owner-supplied tag identity, and tester documentation. It summarizes evidence;
it does not perform a live gate or assign a gate verdict.

## Build and verify

Run both commands from the repository root. Supply the primary-authored verdict
record paths, exact frozen manifest, sealed N4 run bundle, and the same owner
tag inputs to both commands. `--out-dir` must be a new or empty directory
strictly inside this repository; the two index files are written atomically.

```sh
PYTHONPATH=. .venv/bin/python -m scripts.n4_gate.release_index build \
  --n3-macos <primary-judged-macos-verdict.json> \
  --n3-linux <primary-judged-linux-verdict.json> \
  --n4 tmp/router-rollout/v2-network/<n4-run-id>/primary-verdict.json \
  --manifest <reviewed-frozen-manifest.json> \
  --run-bundle tmp/router-rollout/v2-network/<n4-run-id> \
  --tag-name v2.0.0 \
  --tag-sha <tested-source-sha-40-hex> \
  --docs-root docs/network \
  --secret-file <private-marker-file> \
  --out-dir tmp/router-rollout/v2-network/release-index
```

When the primary has the private marker file, pass `--secret-file
<private-marker-file>` to both commands so the N4 bundle is leak-scanned.
Without it, the index explicitly says `not leak-checked` and cannot be
`TESTER_READY`.

```sh
PYTHONPATH=. .venv/bin/python -m scripts.n4_gate.release_index verify \
  --index tmp/router-rollout/v2-network/release-index/release-index.json \
  --n3-macos <primary-judged-macos-verdict.json> \
  --n3-linux <primary-judged-linux-verdict.json> \
  --n4 tmp/router-rollout/v2-network/<n4-run-id>/primary-verdict.json \
  --manifest <reviewed-frozen-manifest.json> \
  --run-bundle tmp/router-rollout/v2-network/<n4-run-id> \
  --tag-name v2.0.0 \
  --tag-sha <tested-source-sha-40-hex> \
  --docs-root docs/network \
  --secret-file <private-marker-file>
```

The tag name must match `vMAJOR.MINOR.PATCH` with an optional
`-alphanumeric.or.dot` suffix (for example, `v2.0.0-rc.1`). **The owner creates
an annotated tag that resolves to the tested SHA; this change and its tools
never create or push tags.** The tool compares only the supplied tag SHA and
the primary records' source SHA strings; supply the tag's peeled commit SHA,
not the annotated tag object's ID. It does not look up a tag.

## What the index binds

- N3 macOS arm64 and native Linux arm64 primary verdicts, both at the same full
  source SHA as N4 and the owner-supplied tag SHA. Both N3 records must cite the
  v6 live-manifest and OD-6 preflight digests.
- N4's primary verdict, frozen manifest SHA-256, booking/preflight digests,
  primary-judged matrix rows, and evidence-sums SHA-256. The N4 bundle must pass
  `collector.verify_bundle`; the sums digest is checked against its sealed
  top-level `SHA256SUMS`.
- Every owner-approved `(cell, scenario, party_shape)` declared by the frozen
  manifest. Missing rows appear as `BLOCKED`; primary `FAIL`/`BLOCKED` rows and
  undeclared rows remain visible with their reason.
- Provider attempt/cost totals as recorded in the N4 bundle ledger. An
  `unknown` cost remains `unknown`.
- SHA-256 checksums for the following required handoff documents:

  - [facilitator-quickstart.md](facilitator-quickstart.md)
  - [player-join-reconnect.md](player-join-reconnect.md)
  - [supported-platforms.md](supported-platforms.md)
  - [network-privacy.md](network-privacy.md)
  - [failure-recovery.md](failure-recovery.md)
  - [private-issue-reporting.md](private-issue-reporting.md)
  - [n4-external-client-protocol.md](n4-external-client-protocol.md)
  - [n4-external-client-owner-sheet.md](n4-external-client-owner-sheet.md)

The first six documents are owned by the `v2-network-packaging-release` change.
This index checks their presence and checksums but does not create or judge them;
it is `INCOMPLETE` until they exist. Recovery instructions are in
[failure-recovery.md](failure-recovery.md). Report security issues only through
[private-issue-reporting.md](private-issue-reporting.md).

N3 evidence lives under
`tmp/router-rollout/v2-network/n3/<run-id>/`. The index checks and echoes the
N3 record digests and rationale references, but does not re-verify the N3
evidence directories. The primary and Overseer own that two-run judgment.

## Limitations and incomplete evidence

There is no Windows hosting lane, LAN/direct-LAN or localhost client fallback,
or exposure of host-only/admin surfaces. Narration text and host-local captures
are not external gameplay evidence. The reviewed manifest remains authoritative
for its approved matrix and scenario depth.

Any missing or blocked record, matrix row, sealed-bundle check, marker scan, or
required document keeps `tester_ready` false and the status `INCOMPLETE`.
Missing matrix rows are explicitly shown as `BLOCKED` with
`n4_row_missing`; failed or blocked primary rows are shown with their recorded
verdict. A changed input or hand-edited JSON/Markdown index makes `verify`
return `FAIL`; a consistent but incomplete index returns `BLOCKED`.
