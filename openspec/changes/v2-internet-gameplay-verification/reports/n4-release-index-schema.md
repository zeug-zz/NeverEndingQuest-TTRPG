# N4 release index and primary verdict record

## Authority

`scripts.n4_gate.release_index` only consumes primary-judged evidence. A
primary verdict record is authored and judged outside the generator. The
generator validates and copies its verdict fields; it never creates or edits a
primary verdict record. `PASS` is accepted only as a value present in one of
those records.

## Primary verdict record

Records are ASCII JSON with duplicate keys and extra fields rejected. All
digests are lowercase 64-character SHA-256 hex strings; `source_sha` is a
lowercase 40-character SHA. The exact common fields are:

```json
{
  "schema": "n4-primary-verdict-1",
  "gate": "N3-macos-arm64",
  "verdict": "PASS",
  "judged_by": "primary-orchestrator",
  "judged_utc": "2026-12-06T12:00:00Z",
  "run_id": "n3-20261206-run",
  "source_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "manifest_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "booking_digest": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
  "preflight_digest": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
  "evidence_sums_sha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
  "rationale_ref": "openspec/changes/example/reports/primary-rationale.md"
}
```

`gate` is exactly `N3-macos-arm64`, `N3-linux-arm64`, or `N4`; `verdict` is
exactly `PASS`, `FAIL`, or `BLOCKED`; `judged_by` is exactly
`primary-orchestrator`. The N4 record adds exactly:

```json
{
  "rows": [
    {
      "cell": "macos-arm64__windows-chrome",
      "scenario": "S1",
      "party_shape": "1pc",
      "verdict": "PASS"
    }
  ]
}
```

The N4 rows must cover every owner-approved cell/scenario/party-shape triple in
the frozen manifest. Missing triples are `BLOCKED`; a recorded `FAIL` or
`BLOCKED` is retained; duplicate or undeclared triples are `FAIL`. Each
`rationale_ref` is an existing ASCII project-relative `.md`, `.txt`, or `.rst`
file.

## Evidence identity checks

- N3 records must use live manifest digest
  `482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9` and
  OD-6 preflight digest
  `d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648`.
- All three records must name the same source SHA, which must equal the
  owner-supplied `--tag-sha` (the annotated tag's peeled commit SHA, not the
  tag object ID). The tag name must match
  `^v[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9.]+)?$`. The owner creates the
  annotated tag separately; this tool does not resolve, create, or push it.
- N4 `manifest_sha256` must equal the hash of the exact `--manifest` bytes.
  Manifest freeze-ready validation and collector verification bind that same
  manifest, booking digest, and preflight digest.
- N4 `evidence_sums_sha256` must equal the SHA-256 of
  `<run-bundle>/SHA256SUMS`; the complete N4 bundle must pass
  `collector.verify_bundle`. `--secret-file` is passed to the collector's
  existing marker scan. Without it, the index says `not leak-checked` and is
  not tester-ready.
- N3 run evidence remains at
  `tmp/router-rollout/v2-network/n3/<run-id>/`. N3 `evidence_sums_sha256` is
  validated as a digest and echoed from the judged record, but the tool does
  not reopen or re-verify the N3 bundle. This is intentionally distinct from
  the N4 checksum check.

## Index output

The JSON and Markdown index are deterministic, ASCII, and written as two
atomic files into a repository-contained empty output directory. The JSON
contains:

- `build_identity`: source SHA, tag name/SHA, and the string-comparison result.
- `manifest`: exact byte digest, manifest ID/version, and freeze-ready state.
- `n3`: macOS and Linux primary verdicts with run/digest/rationale/evidence
  references. A missing record has a null verdict and `record_status: missing`.
- `n4`: primary verdict and record status, bundle-verifier status/reasons,
  every declared matrix row and evidence path, provider/cost totals, and
  leak-check status.
- A missing N3/N4 record or a present record with a missing or invalid
  top-level verdict has a null verdict; the index never fills it with a
  synthetic primary judgment.
- `documents`: presence and SHA-256 for each of the six packaging documents
  and two N4 documents.
- Static non-goal limitations, recovery/private-reporting pointers, sorted
  closed reasons, `tester_ready`, and `status`.

`status` is `TESTER_READY` only if every required check passes; otherwise it is
`INCOMPLETE`, with missing/failing reasons sorted. Build prints only
`TESTER_READY` or `INCOMPLETE` and closed reason codes. Verify recomputes the
complete JSON/Markdown pair: `OK` means matching and ready, `BLOCKED` means
matching but incomplete evidence, and `FAIL` means drift or an observed
mismatch.

All input paths and content must be ASCII, regular, non-symlink, and contained
by their applicable input root. The output directory must be strictly inside
the repository and must be empty before writing. Safe tag names begin with
`v`, so whitespace and option-like names are rejected.
