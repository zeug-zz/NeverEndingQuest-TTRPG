# N4 external-client protocol

## Status and scope

This is a provider-free handoff protocol, not a booking or permission to play.
The N4 `--run` path is wired to injected S1-S8 adapters and records one
`row_status` (`RECORDED`, `FAIL`, or `BLOCKED`) with a resumable run part. It
requires `--booking-record` and `--n3-pass-record`. PR-A2 added the controller
and injected-port layer; the R1 bridge now implements guarded host lifecycle,
OpenTunnel lifecycle/recovery, provider identity, and clock ports. PlayerPort
and ExternalClientHandoffPort remain fail-closed, and host snapshot/action/restart
controls remain unimplemented. No real port, server, tunnel, browser, provider,
or network operation was executed. See the [N4 live-adapter
report](../../openspec/changes/v2-internet-gameplay-verification/reports/n4-live-adapters.md)
for remaining integration work and owner decisions. Do not substitute a local
or LAN run.

`--finalize` is a separate provider-free operation for the primary after all
parts have been recorded. It requires the same manifest, booking, N3 PASS, and
preflight identities; verifies the full approved matrix, row/part identities,
booked-window timestamps, provider/tunnel caps, and teardown; assembles the
top-level bundle; seals `SHA256SUMS`; and returns the real collector's
`READY_FOR_PRIMARY_REVIEW`, `FAIL`, or `BLOCKED` verdict. Finalization may occur
after the booking window closes, but every part's start and end timestamps
must be inside that window. FAIL parts are assembled so the collector returns
FAIL; BLOCKED parts and unproven teardown refuse assembly without changing
evidence. Unknown provider costs are omitted from numeric cap totals and are
still evaluated by the collector, which blocks them from PASS.

The N4 matrix is not owner-approved. The draft manifest and its digest are not
frozen. Do not run a preflight or book a window until the primary supplies the
approved, frozen manifest identity and the other prerequisites are satisfied.
The packaging-owned facilitator and player quickstarts describe ordinary play,
not the separately authorized operator-run N4 verification.

`N4_LIVE_ADAPTERS_AUTHORIZED` and `N4_REAL_PORTS_ARMED` must both exactly match
the booking ID, and the factory capability is also required. The real-port
factory refuses in test environments. These code-level guards do not approve a
booking, preflight, or live run; do not set either variable or invoke real
ports unless the primary-orchestrator prerequisites and booking are satisfied.

## Signed operator agent

Only the assigned operator device runs `node agent-main.mjs` (Node.js >= 22)
from the independently verified signed bundle, on a network outside the host
network. The operator manually operates the assigned real browser lane; the
agent is a thin public-HTTPS client, not a browser lane. No launcher-driven
lane counts as N4 evidence.

The primary-signed per-cell `n4-operator-step-script.v1` script is RFC 8785
canonical JSON (UTF-8 bytes) with a detached Ed25519 signature, and the operator
pins the public-key SHA-256. Signed claims bind booking, run,
source SHA, cell, party shape, hostname, enrolled agent key, and UTC validity
windows. The launcher verifies its own packaged-file digests before execution.
The booking names the pre-minted target URL; the tunnel-reported hostname must
equal the `--target-url` hostname exactly or the runner refuses with
`tunnel_target_mismatch`.

Enter the booking-bound one-time token only at the no-echo TTY prompt. It is
consumed before requests and must never appear in argv, environment, logs, or
evidence. The agent pins public DNS answers, validates TLS, refuses redirects
and proxy/TLS-override environment settings, and uses only its fixed player
route table; it never calls `/api/n4` host controls. Its private replay ledger
uses directory mode 0700 and file mode 0600.

For S4, repeated submissions are back-to-back with the same request ID; clients
align races on `not_before_utc`, and the runner waits at most 120 seconds.
The booking requires an operator clock check. R2 host controls are inert by
default and require the process-start flag plus validated copy identity. S6
acknowledgement cutting is one-shot: it drops only an accepted receipt, never
the action; players cannot arm the cut.

Native Windows Node now has an approved, digest-pinned PowerShell ACL helper
behind one fixed-argument `execFile` call with `shell: false`. The replay ledger
is resolved under OS LocalApplicationData; returned bundles must use a new leaf
on a local, non-OneDrive, ACL-capable volume. Do not repair an unsafe parent.
Before use, run `node agent-main.mjs --check-private-ledger` on native Windows;
continue only on `[PASS]`. WSL2 is not a native Windows substitute and does not
count as a Windows lane. The owner-held live Windows self-check and task 7.8
security review remain outstanding, so Windows lanes remain BLOCKED (Chrome
and Edge). The self-check is not N4 gameplay evidence. Provider identity and
real ports also remain fail-closed/incomplete. An unavailable or unsafe native
Windows ledger still fails closed with `windows_private_ledger_unavailable`.

## Roles and handoff order

1. **Primary** selects the approved host/client cell and sends the operator a
   one-run sheet containing: run ID; host and client lane IDs; scenario ID and
   party shape; full 40-character source SHA; exact 64-character manifest
   SHA-256; booking and preflight digests; and the reviewed manifest version.
   These identities must agree everywhere. The primary separately delivers the
   one-run invitation and credential out of band. Never put either in a file,
   logged chat, screenshot, command history, or returned bundle.
2. **Operator** confirms the device, browser, network, proxy, hosts-file,
   routing, DNS, and TLS conditions below. Record the exact OS/browser versions
   and UTC observation time. Report only the requested redacted or hashed
   evidence; do not copy raw network identity or unrelated host details.
3. **Operator** waits for primary-issued execution instructions. Do not
   improvise gameplay steps. `--run` checks the exact manifest, booking,
   primary-judged N3 PASS, and provider-free preflight before its injected
    adapter boundary. The player and handoff ports remain unavailable, and the
    supported host operations are intentionally incomplete. No public-URL
    gameplay was performed.
4. **Operator**, once a real driver is implemented and authorized, returns one
   bundle for the assigned cell. The primary verifies it before importing it.
5. **Primary** verifies, imports, and seals all returned client rows, then runs
   the host collector verifier. Once all N4 `--run` parts are present, the
   primary invokes `--finalize` to assemble and seal the complete run bundle.
   Automated output can only be
   `READY_FOR_PRIMARY_REVIEW`, `FAIL`, or `BLOCKED`; only the primary judges a
   final gate verdict.

## Matrix identity

The two host lanes are `macos-arm64` and native `linux-arm64`. Each is crossed
with all six client lanes below, for 12 host/client cells. Record exact stable
browser versions for every cell.

| Client lane | Device/browser | Draft scenario set | Approval |
|---|---|---|---|
| `windows-chrome` | Current stable Chrome on Windows | S1-S8 | Primary lanes; approval still required |
| `windows-edge` | Current stable Edge on Windows | S1-S8 | Primary lanes; approval still required |
| `linux-chrome` | Current stable Chrome on Linux | S1, S2, S5, S8 | Proposed set; PENDING owner approval |
| `linux-firefox` | Current stable Firefox on Linux | S1, S2, S5, S8 | Proposed set; PENDING owner approval |
| `macos-safari` | Current stable Safari on macOS | S1, S2, S5, S8 | Proposed set; PENDING owner approval |
| `macos-chrome` | Current stable Chrome on macOS | S1, S2, S5, S8 | Proposed set; PENDING owner approval |

The proposed non-Windows scenario set is not ratified. Use only the scenarios
in the primary's reviewed manifest; any unapproved or unavailable required
cell is BLOCKED, not replaced by localhost or a different network.

| Scenario | Manifest party shape(s) | Expected observable outcome |
|---|---|---|
| S1 | `1pc` | Invalid login rejected; valid invited join accepted; canonical party snapshot and session epoch agree. |
| S2 | `4pc` | Exploration/combat event order, active PC, combat state, and processing state agree with host state. |
| S3 | `1pc`, `4pc` | Both party shapes preserve the exact roster and one shared canonical state. |
| S4 | `1pc`, `4pc` | Request-ID deduplication and busy-input handling cause at most one mutation. |
| S5 | `4pc` | Refresh, disconnect, and approved bounded tunnel interruption restore the authoritative cursor without replay. |
| S6 | `4pc` | Uncertain submission is not replayed; server instance changes; stale identity is refused or reauthenticated. |
| S7 | `4pc` | Revocation removes remote access while host play continues. |
| S8 | `1pc`, `4pc` | Host-only operations are denied; private data and unsafe rendering are rejected. |

Judge protocol and Python-owned state, not narration. The values above come
from the current draft manifest and design D9; an approved manifest remains
authoritative.

## External device and network checks

The primary scenario client is a current Windows device running current stable
Chrome or Edge, on a network different from the host LAN. Record the exact
Windows and browser versions. Do not use a proxy or hosts-file override.

- The primary supplies host LAN CIDRs and the host public-egress digest through
  the run sheet. Confirm the client uses a different network. Compare the
  redacted/hashed client and host egress identities, and inspect IPv4 and IPv6
  routes against every supplied host LAN CIDR. A matching or unavailable
  egress identity is not proof of externality by itself.
- Resolve the exact hostname from the out-of-band invitation for A and AAAA
  records. The answers must be public addresses; record the observed addresses
  in the proof fields. The invitation hostname is not to be copied into this
  document or evidence outside the hostname field.
- Open the primary-supplied invitation only after the checks are ready. Confirm
  HTTPS, a valid TLS chain and validity period, and a certificate SAN matching
  the exact hostname. Record the leaf certificate SHA-256 fingerprint using
  the primary-approved local method. If that method is not supplied, stop;
  do not install an unreviewed helper.
- Inspect Windows proxy settings, WinHTTP proxy state, and Chrome/Edge system
  or managed proxy policies. Confirm there is no OS or browser proxy override.
- Inspect the local hosts file privately for an entry for the exact supplied
  hostname. Confirm none exists. Do not export or screenshot the file.
- Capture route evidence with unrelated addresses redacted. Confirm there is
  no route to host LAN ranges and no loopback, RFC1918, or direct-LAN request
  target. The operator attests the network is different; primary-side host
  access evidence must show only the configured tunnel ingress. Forwarded
  client-IP headers are not trusted.

If any check is missing, overridden, private, or mismatched, stop. Do not
repair a proxy/hosts/route mismatch and continue under the same run identity.

## D8 proof mapping

Every row maps to one field in `result.json` at
`external_network_proof`. The primary supplies host-side values and determines
whether the returned proof is complete.

| Check | What to run or observe | `external_network_proof` field |
|---|---|---|
| Client public-egress identity | Obtain the primary-approved redacted/hashed client egress identity; never return the raw identity. | `client_egress_sha256` |
| Host public-egress identity | Primary records and supplies the redacted/hashed host egress identity. | `host_egress_sha256` |
| Host LAN ranges | Use the exact CIDRs supplied by the primary; do not infer them from client data. | `host_lan_cidrs` |
| Client routes avoid host LAN | Inspect IPv4 and IPv6 route tables against every supplied host LAN CIDR. | `client_routes_avoid_host_lan` |
| Route artifact identity | Hash the redacted route evidence using the primary-approved procedure. | `route_evidence_sha256` |
| Different-network attestation | Operator confirms this client network is not the host LAN. | `operator_attests_different_network` |
| Exact invitation hostname | Observe the hostname from the private invitation; record hostname only, not the invitation URL. | `client_target_hostname` |
| Request scheme | Confirm the target uses HTTPS. | `request_scheme` |
| Proof observation time | Record the checks' UTC timestamp. | `observed_at_utc` |
| DNS A answers | Resolve the exact hostname for A; record every answer and confirm each is public. | `dns_a_records` |
| DNS AAAA answers | Resolve the exact hostname for AAAA; record every answer and confirm each is public. | `dns_aaaa_records` |
| TLS chain | Observe successful chain validation in the browser/certificate viewer. | `tls_chain_valid` |
| TLS hostname | Confirm the certificate SAN matches the exact invitation hostname. | `tls_hostname_match` |
| TLS validity | Confirm the leaf certificate is currently valid. | `tls_certificate_valid` |
| Certificate fingerprint | Record the leaf certificate SHA-256 fingerprint. | `certificate_fingerprint_sha256` |
| Hosts-file override | Inspect for an exact-hostname entry; return only whether absent. | `hosts_file_override_absent` |
| OS proxy override | Inspect Windows system and WinHTTP proxy settings. | `os_proxy_override_absent` |
| Browser proxy override | Inspect browser settings and managed policy for an override. | `browser_proxy_override_absent` |
| Local/private target | Confirm the request target is not loopback, RFC1918, or another private/local address. | `request_target_not_local_or_private` |
| Direct route to host LAN | Compare client routes with the primary-supplied CIDRs. | `no_direct_route_to_host_lan` |
| Host ingress boundary | Primary verifies host access shows only the configured tunnel ingress. | `host_access_only_configured_ingress` |
| Host access evidence identity | Primary records the SHA-256 of the relevant host access evidence. | `host_access_record_sha256` |
| Forwarded client IP headers | Primary confirms forwarded client-IP headers are not trusted; expected value is `false`. | `forwarded_client_ip_headers_trusted` |

## Bundle and private return

When a real client driver exists, it must produce this directory layout. Do not
hand-author result JSON or fabricate proof.

```text
client-bundle/
  client.json
  results/<scenario>/<party_shape>/result.json
  artifacts/<scenario>/<party_shape>/<artifact-file>
  SHA256SUMS
```

`client.json` binds the run ID, exact SHA, manifest/booking/preflight digests,
host/client cell, attempted scenario/shape rows, OS/browser versions, UTC
times, and a non-sensitive operator label. Each result binds the same cell,
scenario, party shape, client identity, assertions, and the complete D8 proof.
Artifacts are row-scoped. Use only ASCII path components made of letters,
digits, `.`, `_`, or `-`; paths in `SHA256SUMS` use `/`. Never include the
invitation, credential, cookies, authorization headers, browser profile,
unredacted screenshots, or unrelated host data.

## Bundle checksum generation

Generate `SHA256SUMS` at the bundle root, excluding `SHA256SUMS` itself. The
canonical N3 writer sorts POSIX relative paths using ordinal ordering and writes
LF-separated rows with one final LF. N3 `_verify_sums` checks lowercase 64-hex
digests, exactly two spaces, safe relative paths, complete file coverage, and
content hashes; it does not itself enforce ordering or a final newline. The N4
client-bundle format check additionally requires LF-only content and a final
LF. Use the canonical sorted form so client output matches the N3 writer.

### macOS/Linux

At bundle root, exclude `SHA256SUMS`, byte-sort paths, and write lowercase
digests using POSIX paths, two spaces, and a final LF:

```sh
set -e
hash_file() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | awk '{print tolower($1)}'
    else shasum -a 256 "$1" | awk '{print tolower($1)}'
    fi
}
find . -type f ! -path './SHA256SUMS' -print | LC_ALL=C sort | while IFS= read -r file; do
    digest=$(hash_file "$file")
    case "$digest" in ''|*[!0-9a-f]*) exit 1 ;; esac
    [ "${#digest}" -eq 64 ] || exit 1
    printf '%s  %s\n' "$digest" "${file#./}"
done > SHA256SUMS
```

### Windows PowerShell 5.1 and PowerShell 7

Run in the bundle root. The recipe sorts ordinally, uses lowercase hex and `/`
paths, and writes UTF-8 without a BOM.

```powershell
$root = (Get-Location).Path
$sumPath = Join-Path $root 'SHA256SUMS'
$relativePaths = [System.Collections.Generic.List[string]]::new()
Get-ChildItem -LiteralPath $root -File -Recurse -Force | ForEach-Object {
    if ($_.FullName -ne $sumPath) {
        $relativePaths.Add($_.FullName.Substring($root.Length + 1).Replace('\', '/'))
    }
}
$relativePaths.Sort([System.StringComparer]::Ordinal)
$lines = [System.Collections.Generic.List[string]]::new()
foreach ($relative in $relativePaths) {
    $fullPath = Join-Path $root ($relative.Replace('/', '\'))
    $digest = (Get-FileHash -LiteralPath $fullPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $lines.Add("$digest  $relative")
}
$text = ($lines -join "`n") + "`n"
$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllText($sumPath, $text, $utf8NoBom)
```

`ToLowerInvariant()` lowercases the digest; `UTF8Encoding($false)` disables the
BOM; `` `n `` is LF; two spaces separate digest/path; the final `` + "`n" ``
adds one LF. Do not use `Set-Content`, which may alter encoding or line endings.
The concise operator sheet links here for the platform-specific recipes.

Return only the bundle directory through the primary-approved private channel.
A ZIP may be used only as a transport container. The primary must extract it
into a fresh directory and run the directory-based verifier; do not ask the
verifier to read a ZIP.

## Primary secret file and verification

The PRIMARY (host) holds the one-run invitation credential it issued and owns
the marker scan. The operator types the credential only into the browser login
form; the operator never writes it to a file or notes, screenshots, logs, or
the returned bundle.

Without `--secret-file`, `client_bundle verify` is **"format and structural
checks only, not leak-checked."** It is a valid operator dry-run check, never
an accepted handoff. The PRIMARY calls a handoff leak-checked only after
`client_bundle verify`, `client_bundle import`, and host `collector verify`
were each run **with `--secret-file`** and each returned
`READY_FOR_PRIMARY_REVIEW`.

The PRIMARY creates one private marker file outside the repository and outside
every client, evidence, or run-bundle directory. Follow the N3 secret-file
rules: regular non-symlink file, owned by the current user, exact mode `0600`,
16-512 bytes, and every byte printable ASCII 33-126. This means one line with
no spaces, newline, trailing whitespace, or other trailing bytes. Do not
enable xtrace or echo/cat the credential. Never copy, log, or commit the file.
It is temporary and is deleted after verification; the trap below also cleans
it up on shell exit.

From the PRIMARY host, in a Bash subshell at the repository root. Confirm the
chosen `$HOME/.local/share/neq-n4` path is outside the repository and every
evidence/bundle directory before proceeding:

```bash
(
  set +x
  set -e
  umask 077
  REPO_ROOT=$(pwd -P)
  SECRET_DIR="$HOME/.local/share/neq-n4"
  mkdir -m 700 -p "$SECRET_DIR" || exit 1
  test ! -L "$SECRET_DIR" || exit 1
  chmod 700 "$SECRET_DIR" || exit 1
  SECRET_DIR=$(cd "$SECRET_DIR" && pwd -P)
  case "$SECRET_DIR/" in "$REPO_ROOT/"*) exit 1 ;; esac
  case "$REPO_ROOT/" in "$SECRET_DIR/"*) exit 1 ;; esac
  SECRET_FILE="$SECRET_DIR/one-run-credential"
  (set -o noclobber; : > "$SECRET_FILE") || exit 1
  cleanup_secret() { rm -f "$SECRET_FILE"; unset N4_SECRET; }
  trap cleanup_secret EXIT
  chmod 600 "$SECRET_FILE" || exit 1
  read -r -s -p 'One-run invitation credential: ' N4_SECRET || exit 1
  printf '\n'
  printf '%s' "$N4_SECRET" > "$SECRET_FILE"
  unset N4_SECRET
  case "$(uname -s)" in
    Linux) SECRET_META=$(stat -c '%a %u' "$SECRET_FILE") ;;
    Darwin) SECRET_META=$(stat -f '%Lp %u' "$SECRET_FILE") ;;
    *) exit 1 ;;
  esac
  printf 'Secret-file mode and owner UID: %s\n' "$SECRET_META"
  [ "$SECRET_META" = "600 $(id -u)" ] || exit 1
  SECRET_BYTES=$(wc -c < "$SECRET_FILE" | tr -d '[:space:]')
  case "$SECRET_BYTES" in ''|*[!0-9]*) exit 1 ;; esac
  [ "$SECRET_BYTES" -ge 16 ] && [ "$SECRET_BYTES" -le 512 ] || exit 1

  PYTHONPATH=. .venv/bin/python -m scripts.n4_gate.client_bundle verify "<client-bundle-dir>" --manifest "<reviewed-manifest>" --booking-digest "<booking-digest-64-hex>" --preflight-digest "<preflight-digest-64-hex>" --run-id "<run-id>" --cell "<host>__<client>" --sha "<source-sha-40-hex>" --secret-file "$SECRET_FILE"
  PYTHONPATH=. .venv/bin/python -m scripts.n4_gate.client_bundle import "<client-bundle-dir>" --into "<run-bundle-dir>" --manifest "<reviewed-manifest>" --booking-digest "<booking-digest-64-hex>" --preflight-digest "<preflight-digest-64-hex>" --run-id "<run-id>" --cell "<host>__<client>" --sha "<source-sha-40-hex>" --secret-file "$SECRET_FILE"
  PYTHONPATH=. .venv/bin/python -m scripts.n4_gate.client_bundle seal "<run-bundle-dir>"
  PYTHONPATH=. .venv/bin/python -m scripts.n4_gate.collector verify "<run-bundle-dir>" --manifest "<reviewed-manifest>" --booking-digest "<booking-digest-64-hex>" --preflight-digest "<preflight-digest-64-hex>" --secret-file "$SECRET_FILE"

  rm -f "$SECRET_FILE"
  test ! -e "$SECRET_FILE"
  trap - EXIT
)
```

The `read -r -s` prompt keeps the credential out of shell history and argv.
The `stat` check must show mode `600` and the current UID; stop if it does not.
The size check emits only the byte count. The N3 scanner independently enforces
the 16-512 printable-ASCII-byte rule. Every verifier must return
`READY_FOR_PRIMARY_REVIEW`; otherwise stop. Import refuses existing rows and
does not seal. Seal only after all client imports. Delete the marker file after
the final collector check; the EXIT trap covers early failure.

If `--secret-file` is omitted, verification is format/structure/checksum-only,
not leak-checked. Never accept that as the handoff leak scan.

The JavaScript runner's provider-free preflight writes readiness evidence only.
Its `--run` path accepts only a syntactically public HTTPS hostname, rejects
credentials and local/IP targets, checks the cell/scenario against the
manifest, verifies the booking/N3/preflight records, and invokes the injected
S1-S8 adapter contract. `live/real-ports.mjs` exports `createRealPorts()` as the
production bridge, implementing guarded host,
OpenTunnel, provider-identity, and clock ports, but PlayerPort and
ExternalClientHandoffPort remain unavailable and the host snapshot/action/
restart controls are unimplemented. Before real ports are constructed,
`N4_LIVE_ADAPTERS_AUTHORIZED` and `N4_REAL_PORTS_ARMED` must exactly equal the
verified booking ID, the factory capability must match, and test environments
are refused. These code guards are not booking or live-run approval; real host
and tunnel ports are side-effecting when explicitly armed. The primary must
not set these values or invoke them outside an approved booked run. `RECORDED`
exits 0; `FAIL` and `BLOCKED` exit 2; CLI usage errors exit 64. Run mode never
assigns PASS or finalizes the shared bundle. Provider-free preflight does not
resolve DNS or prove the network path; guarded teardown proof may resolve and
request only the exact public tunnel URL during an approved live run.
Help can be inspected without starting a browser, network request, tunnel,
provider, or gameplay:

```sh
node web/frontend/e2e/n4-gate.mjs --help

# Primary-only, after owner approval and manifest freeze; not run in this task.
node web/frontend/e2e/n4-gate.mjs --preflight --manifest "<reviewed-manifest>" --booking-digest "<booking-digest-64-hex>" --preflight-digest "<preflight-digest-64-hex>" --evidence-dir "tmp/router-rollout/v2-network/<run-id>" --run-id "<run-id>"

# Run-mode argument shape only; do not execute until production adapters and all approvals exist.
node web/frontend/e2e/n4-gate.mjs --run --manifest "<reviewed-manifest>" --booking-digest "<manifest-digest-64-hex>" --preflight-digest "<manifest-digest-64-hex>" --evidence-dir "tmp/router-rollout/v2-network/<run-id>" --cell "<host>:<client>" --scenario "<S1..S8>" --target-url "<public-https-url>" --booking-record "<booking-record-file>" --n3-pass-record "<judged-n3-pass-record-file>" --run-id "<run-id>"

# Primary-only, after all booked run parts are present; may run after the window closes.
node web/frontend/e2e/n4-gate.mjs --finalize --manifest "<reviewed-manifest>" --booking-digest "<manifest-digest-64-hex>" --preflight-digest "<manifest-digest-64-hex>" --evidence-dir "tmp/router-rollout/v2-network/<run-id>" --booking-record "<booking-record-file>" --n3-pass-record "<judged-n3-pass-record-file>" --run-id "<run-id>"
```

Finalization is non-live: it does not invoke adapters, a browser, a tunnel, or
a provider. A successful collector result is `READY_FOR_PRIMARY_REVIEW`, never
N4 PASS. The primary still reviews the sealed bundle and assigns the gate
verdict.

## Closed failures and stop conditions

| Closed reason | Meaning and response |
|---|---|
| `usage_error` | A command or argument is invalid; stop and ask the primary for corrected instructions. |
| `manifest_digest_mismatch` | Manifest bytes do not match the booking/preflight digest; stop. |
| `manifest_malformed` | The supplied manifest cannot be read or parsed; stop and preserve evidence. |
| `manifest_cell_unapproved` | Cell is not owner-approved; BLOCKED pending owner review. |
| `booking_record_invalid` | Booking record is missing, malformed, unsafe, has duplicate/unknown fields, or fails its exact schema; stop. |
| `booking_not_started` | The approved booking window has not opened; wait for the booked window. |
| `booking_expired` | The approved booking window has ended; obtain a new booking. |
| `booking_sha_mismatch` | Booking SHA differs from the clean current source identity; stop. |
| `booking_manifest_mismatch` | Booking manifest digest differs from the exact manifest bytes or booking digest argument; stop. |
| `booking_cell_not_approved` | The requested cell is not listed in the booking; do not substitute another cell. |
| `preflight_report_missing` | The matching provider-free N4 preflight report is absent; do not run. |
| `preflight_report_invalid` | The preflight report is malformed or its run/source/digest identity is invalid; stop. |
| `preflight_report_mismatch` | The report byte hash does not match the booking's `od6_preflight_report_sha256`; stop. |
| `preflight_report_changed` | The report changed during run validation; preserve evidence and stop. |
| `n3_pass_record_invalid` | The N3 PASS record is malformed, unsafe, has duplicate/unknown fields, placeholders, or fails its exact schema; stop. |
| `n3_pass_single_leg` | The N3 record contains only one required platform leg; both macOS arm64 and native Linux arm64 PASS legs are required. |
| `n3_pass_sha_mismatch` | N3 judged source SHA differs from the current booked SHA; stop. |
| `n3_pass_digest_mismatch` | N3 live-manifest or OD-6 preflight-manifest digest differs from the frozen digest; stop. |
| `n3_pass_not_judged_pass` | N3 verdict, 10/10 row counts, or packaging 6.1 evidence is not a complete PASS; stop. |
| `cell_not_in_manifest` | Cell is absent from the reviewed manifest; do not substitute another cell. |
| `scenario_not_in_cell` | Scenario is not assigned to this cell; do not run it. |
| `target_not_public_https` | Target fails the public-HTTPS syntax policy; stop, never use a local/LAN URL. |
| `live_adapters_unavailable` | A guarded real-port prerequisite or explicit provider identity is unavailable; stop without substituting a fake, local, or LAN path. |
| `duplicate_result_row` | A required row already exists; run mode is append-only and will not overwrite it. |
| `duplicate_run_part` | A run part for this cell/scenario already exists; do not overwrite or retry under the same identity. |
| `bundle_already_sealed` | The shared evidence root has `SHA256SUMS`; use a new approved run identity rather than modifying a sealed bundle. |
| `finalize_already_written` | Finalization output already exists; do not overwrite it or reuse the sealed run. |
| `finalize_part_blocked` | At least one run part is BLOCKED; resolve the missing prerequisite/evidence under a new authorized run rather than assembling it. |
| `finalize_parts_incomplete` | A required approved cell/scenario/party-shape row or run part is missing; do not report readiness. |
| `finalize_identity_drift` | A part's run, source, manifest, booking, preflight, cell, or booked-window identity differs; stop and investigate. |
| `finalize_duplicate_part` | Duplicate logical run-part or result identity exists; preserve the evidence and investigate. |
| `finalize_provider_cap_exceeded` | Recorded provider attempts or priced costs exceed a frozen scenario/host/aggregate cap. |
| `finalize_tunnel_cap_exceeded` | Recorded tunnel creations exceed a frozen host or aggregate cap. |
| `collector_unavailable` | The real Python collector could not return a recognized verdict; the run is not ready for review. |
| `teardown_unproven` | Required teardown evidence was not positively established; the part is BLOCKED. |
| `scenario_assertion_failed` | An observed gameplay assertion failed; the part is FAIL and cannot be waived into PASS. |
| `adapter_contract_invalid` | An injected adapter does not implement the exact closed contract; stop before dispatch. |
| `adapter_failed` | An adapter operation failed; retain the BLOCKED part and stop. |
| `external_client_agent_unavailable` | Public-browser or operator-handoff integration is not implemented; BLOCKED, with no localhost/LAN substitute. |
| `real_port_method_unimplemented` | The requested host-only control method is not implemented; BLOCKED, with no synthetic state or alternate process control. |
| `tunnel_target_mismatch` | Observed tunnel route differs from the exact booked public hostname; stop and do not retarget or continue. |
| `provider_budget_refused` | The next provider reservation would exceed a frozen cap; dispatch is refused. |
| `provider_ledger_invalid` | Provider reservation/receipt accounting is inconsistent; stop. |
| `result_schema_invalid` | A result row does not match the collector schema; do not accept it. |
| `run_schema_invalid` | Run-part identity or schema is invalid; do not accept it. |
| `teardown_schema_invalid` | Teardown evidence does not match its exact schema; do not accept it. |
| `evidence_root_invalid` | Evidence contains an unknown, unsafe, or mismatched entry; preserve and review it. |
| `evidence_path_invalid` | An evidence path is unsafe or contains a symlink/non-regular entry; reject it. |
| `evidence_file_exists` | An immutable evidence destination already exists; do not overwrite it. |
| `evidence_non_ascii` | Evidence contains a non-ASCII path; reject it. |
| `evidence_secret_field` | Evidence contains an invalid sensitive-value contract; stop and inspect privately. |
| `client_source_sha_mismatch` | Returned client identity has the wrong source SHA; reject the bundle. |
| `client_sums_format_invalid` | SHA256SUMS has invalid encoding, separator, path, or line ending; reject and report. |
| `client_sums_invalid` | Checksum coverage or file content does not match; reject the bundle. |
| `external_proof_incomplete` | Required D8 evidence is absent; BLOCKED. |
| `external_proof_invalid` | D8 evidence contradicts the public/external-network contract; FAIL. |
| `bundle_marker_found` | A configured secret-marker scan found a marker; quarantine the bundle and report privately. |
| `bundle_scan_failed` | Bundle scanning could not complete; do not accept it. |
| `evidence_write_failed` | An immutable evidence write failed; retain existing files and stop. |
| `evidence_seal_failed` | Evidence sealing or checksum verification failed; do not claim readiness. |
| `external_lane_unavailable` | The required external operator lane is unavailable; the affected row is BLOCKED. |
| `receipt_invalid` | A gameplay receipt is malformed or inconsistent; stop. |
| `recovery_unproven` | Reconnect/recovery behavior was not positively established; the affected row is BLOCKED. |
| `revoke_unproven` | Gate-owned player access could not be proven revoked; stop and retain BLOCKED status. |
| `unexpected_side_effect` | An operation exceeded the declared side-effect boundary; stop and preserve evidence. |
| `host_only_inventory_missing` | The N1-derived host-only operation inventory is unavailable; S8 is BLOCKED. |
| `scenario_registry_invalid` | Manifest scenario coverage does not match the registered S1-S8 driver contract; stop. |
| `provider_cost_unknown` | A provider attempt has unknown cost; the collector blocks it from PASS even though numeric cap aggregation cannot price it. |
| `python_unavailable` | The configured repository Python executable is unavailable; stop before running. |
| `manifest_validator_failed` | The manifest validator failed without a recognized closed reason; stop. |
| `manifest_validator_timeout` | The manifest validator exceeded its bounded timeout; stop. |
| `manifest_validator_output_exceeded` | The manifest validator exceeded its output limit; stop. |

Stop and escalate privately if any secret appears in a screenshot, log, or
bundle; the target is not public HTTPS; an unexpected host/admin surface is
visible; the SHA or manifest digest is wrong; or any required proof is missing.
Without an external Windows operator, device, and non-host-LAN network, N4 is
BLOCKED. A localhost/LAN substitute is never acceptable.

The docs-sync check is `scripts/test_n4_gameplay_docs.py`, classified as a
provider-free core test in `scripts/test_manifest.json`. It deliberately does
not check packaging quickstarts, which are owned by the packaging change.
