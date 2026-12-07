# N4 external-client owner sheet

## Stop: not a live-run instruction

`--run` uses injected S1-S8 adapters, requires `--booking-record` and `--n3-pass-record`, and records `row_status` (`RECORDED`, `FAIL`, or `BLOCKED`). PR-A2 added controllers; R1 adds guarded host, OpenTunnel lifecycle/recovery, explicit provider-identity, and clock support. `live/real-ports.mjs` exports `createRealPorts()`.
PlayerPort and ExternalClientHandoffPort remain fail-closed; unsupported host snapshot/action/restart controls return `real_port_method_unimplemented`. `live_adapters_unavailable` remains a closed refusal for missing authorization or provider identity. No live operation was executed; see the [adapter report](../../openspec/changes/v2-internet-gameplay-verification/reports/n4-live-adapters.md) for remaining work and owner decisions.
Factory access requires both `N4_LIVE_ADAPTERS_AUTHORIZED` and `N4_REAL_PORTS_ARMED` to exactly equal the verified booking ID, the factory capability, and a non-test runtime; these guards are not booking/run permission. Do not set either variable or invoke real ports outside the primary-orchestrator booked run.
The matrix remains unapproved/unfrozen; localhost/LAN is not a substitute.

## Signed operator run
See [protocol](n4-external-client-protocol.md#signed-operator-agent). Requires
Node.js >= 22, non-host network, clock check, interactive TTY, and no proxy
environment. Windows Chrome and Edge remain BLOCKED until the private-ledger
ACL helper PR.

**The Windows checksum commands below were not executable in the authoring sandbox. The primary MUST
verify the first real operator dry run with `client_bundle verify` before any booked window.**

## 1. Before the window
- [ ] Receive the run sheet and invitation/credential out of band. Type the credential only into the
      browser login form; never write it to a file, notes, screenshots, shell history, logs, or bundle.
- [ ] Match run ID, cell, scenario, party shape, full source SHA, manifest SHA-256, booking digest, and
      preflight digest to the sheet. Stop on any mismatch.
- [ ] Use current stable Chrome or Edge on Windows for a primary lane; record exact OS/browser versions.
- [ ] Use a different network from the host LAN, without OS/browser proxy or hosts-file override. The
      primary supplies host LAN CIDRs and host egress identity.
- [ ] Confirm DNS A/AAAA answers are public; HTTPS, TLS chain, validity, and SAN match are valid. Record
      the leaf SHA-256 fingerprint only by the primary-approved method.

## 2. Matrix and scenarios
Both host lanes are crossed with each client lane for 12 cells. Windows Chrome and Edge are primary
lanes (S1-S8); other scenario sets are pending owner approval. The reviewed manifest controls the run.

| Host lanes | Client lane | Draft scenarios |
|---|---|---|
| `macos-arm64`, `linux-arm64` | `windows-chrome` | S1 S2 S3 S4 S5 S6 S7 S8 |
| `macos-arm64`, `linux-arm64` | `windows-edge` | S1 S2 S3 S4 S5 S6 S7 S8 |
| `macos-arm64`, `linux-arm64` | `linux-chrome` | S1 S2 S5 S8 (pending) |
| `macos-arm64`, `linux-arm64` | `linux-firefox` | S1 S2 S5 S8 (pending) |
| `macos-arm64`, `linux-arm64` | `macos-safari` | S1 S2 S5 S8 (pending) |
| `macos-arm64`, `linux-arm64` | `macos-chrome` | S1 S2 S5 S8 (pending) |

| Scenario | Party shape(s) | Observable check |
|---|---|---|
| S1 | `1pc` | Bad login rejected; invited join accepted. |
| S2 | `4pc` | Shared exploration/combat stays coherent. |
| S3 | `1pc`, `4pc` | Exact roster and shared canonical state. |
| S4 | `1pc`, `4pc` | Repeated/busy inputs cause at most one mutation. |
| S5 | `4pc` | Reconnect restores state without replay. |
| S6 | `4pc` | Restart changes instance; uncertain action is not replayed. |
| S7 | `4pc` | Revocation stops remote access; host play continues. |
| S8 | `1pc`, `4pc` | Host-only operations and private data are denied. |

## 3. External-network proof
1. Compare redacted/hashed client and host egress identities; attest a different network. Egress
   comparison alone is not proof.
2. Resolve the exact invitation hostname for A/AAAA; confirm all answers are public. Never record its URL.
3. Inspect IPv4/IPv6 routes against every host LAN CIDR; retain only redacted route evidence and its hash.
4. Inspect Windows Proxy, `netsh winhttp show proxy`, and Chrome/Edge settings/policy. Stop on an override.
5. Privately inspect the hosts file for the exact hostname. Stop if present; never export or screenshot it.
6. In the browser certificate viewer, verify HTTPS, valid chain/dates, and SAN; record the approved hash.
7. Primary confirms host ingress is limited to the configured tunnel and forwarded-IP headers are untrusted.

Map each observation to its exact protocol D8 field. Record UTC time and only redacted/hashed artifacts.
Missing, private, overridden, or mismatched proof means STOP/BLOCKED, not repair-and-go.

## 4. Bundle, checksums, and private return
Do not invent gameplay steps or hand-author result JSON. When a real driver exists, return its bundle:

```text
client-bundle/
  client.json
  results/<scenario>/<party_shape>/result.json
  artifacts/<scenario>/<party_shape>/<artifact-file>
  SHA256SUMS
```

Bind rows to run ID, source SHA, manifest/booking/preflight digests, cell, scenario, and shape. Include
OS/browser versions, UTC times, assertions, and D8 proof; exclude credentials, invitation, cookies, auth
headers, profiles, unredacted screenshots, and unrelated host data.

The canonical N3 writer sorts POSIX paths ordinally and writes LF rows with one final LF. N3
`_verify_sums` checks lowercase 64-hex, separators, safe paths, coverage, and hashes, but not order or
final newline. N4 requires LF-only content and final LF; use the sorted recipe and safe ASCII paths.

### macOS/Linux alternative
At bundle root, excludes `SHA256SUMS`, byte-sorts paths, and writes lowercase digests using POSIX paths, two spaces, and a final LF:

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

Run in the bundle root. This excludes root `SHA256SUMS`, sorts ordinally, uses lowercase hex and `/` paths,
and writes UTF-8 without a BOM.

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

`ToLowerInvariant()` lowercases the digest; `UTF8Encoding($false)` disables the BOM; `` `n `` is LF;
two spaces separate digest/path; the final `` + "`n" `` adds one LF. Do not use `Set-Content`, which may
alter encoding or line endings.

Return the directory by the primary-approved private channel. ZIP is transport only; primary extracts it
to a fresh directory before using the directory-based verifier.
## 5. Verification and stop conditions
The primary verifies/imports with exact identity and seals after all imports. Without `--secret-file`,
verification is "format and structural checks only, not leak-checked"; it is never an accepted handoff.
The handoff is leak-checked only when client `verify`, `import`, and host `collector verify` each ran
with `--secret-file` and returned `READY_FOR_PRIMARY_REVIEW`. Import refuses existing rows and does not seal.

After all parts and rows are present, the primary runs `node web/frontend/e2e/n4-gate.mjs --finalize`
with the reviewed manifest, exact booking/N3 records, digests, evidence directory, and run ID. This
provider-free step can happen after the booking window; each part's timestamps must be inside it. It
checks complete identities/matrix, caps, and teardown, then assembles, seals, and returns the real
collector's `READY_FOR_PRIMARY_REVIEW`, `FAIL`, or `BLOCKED` (never PASS). FAIL parts are assembled;
BLOCKED parts or unproven teardown refuse without changing evidence. Unknown costs are omitted from
numeric cap sums but the collector still blocks PASS. Live `--run` remains BLOCKED at the fail-closed
adapter stub; preflight proves neither DNS nor externality. Missing Windows operator/device/non-host-LAN
means BLOCKED; localhost/LAN is never a substitute. Any handoff failure is reported privately; packaging-owned quickstarts are neither present nor fabricated.
