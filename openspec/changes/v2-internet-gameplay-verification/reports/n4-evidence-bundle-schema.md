# N4 Evidence Bundle Schema

One run directory contains:

- `run.json`: `run_id`, 40-character lowercase `source_sha`, `clean_tree`,
  `manifest_sha256`, `booking_digest`, `preflight_digest`, UTC `started_utc`
  and `ended_utc`, both host IDs in `host_lanes`, and
  `tunnel_creations` mapping each host ID to its count.
- `SHA256SUMS`: N3 two-space SHA-256 format covering
  every regular file except `SHA256SUMS`.
- `preflight/n4-preflight-report.json`: the N4 runner report, bound to the run
  and digests, with zero provider attempts, tunnel creations, and network
  contacts. It includes ready results for run-id format, manifest binding,
  manifest freeze readiness, and evidence-directory checks.
- `cells/<host>__<client>/<scenario>/<party_shape>/result.json`: one result
  for each approved cell/scenario/manifest-declared party shape. It records
  `cell`, `scenario`, `party_shape` (`1pc` or `4pc`), seed `fixture_id` and
  SHA-256, client OS and browser names/versions, `external_network_proof`,
  and `assertions`. Each assertion has `id`, `expected`, `observed`, and
  `verdict` (`ok` is the accepted value). The proof includes hashed
  client/host egress identities, host LAN CIDRs and route-proof hash,
  different-network attestation, UTC observation time, public HTTPS hostname
  and public DNS A/AAAA answers, valid hostname-matched TLS and certificate
  fingerprint, absent hosts/proxy overrides, no local/private target or
  host-LAN route, and configured-ingress-only host access evidence.
- `provider/ledger.json`: an `attempts` array. Each record has `host`,
  `scenario`, `task`, positive `attempt`, `model`, `provider`,
  `retry_or_fallback`, and nonnegative integer `cost_cents` or the exact value
  `unknown`.
- `teardown.json`: `owned_processes_stopped`, `port_8360_free`,
  `port_8370_free`, `public_url_unreachable` and its SHA-256 proof,
  `port_8357_touched`, `gate_identity_revoked_or_deleted`, and
  `redacted_evidence_retained`.

The manifest's `party_shapes` list is authoritative: every listed shape is a
required result row for each approved cell/scenario. S3 therefore requires
both `1pc` and `4pc` rows. Missing rows are BLOCKED; undeclared shapes,
duplicate identities, and path/field disagreements are FAIL. Every bundle
path must be regular, contained, ASCII, and checksummed. The collector binds
run and preflight metadata to the exact supplied manifest bytes and reports
only READY_FOR_PRIMARY_REVIEW, FAIL, or BLOCKED with closed reason codes.
