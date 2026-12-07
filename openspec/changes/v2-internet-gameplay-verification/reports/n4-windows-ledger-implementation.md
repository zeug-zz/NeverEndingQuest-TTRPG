# N4 Windows Private Ledger ACL Helper Build

## Implementation

Implemented the Windows private-ledger and returned-bundle boundary using one
fixed UTF-16LE encoded PowerShell script through the sole `execFile` edge with
`shell: false`. Windows storage fails closed on unsafe paths, parents, DACLs,
reparse points, process results, and bundle-tree verification. The operator
self-check emits only closed status/reason values and SHA-256 digests.

The default ledger is confined to OS-resolved LocalApplicationData. Windows
bundle output requires a new leaf under an approved local parent; the helper
does not repair unsafe ACLs or perform weaker fallbacks. Agent file digests and
the instruction integrity pin were refreshed. Protocol and owner instructions
now require native Windows and keep Windows lanes blocked pending the live
self-check and task 7.8 review.

## Verification

- The requested Node matrix command completes 441 tests: 439 pass and the only
  two failures are the nested handoff leak-scanner cases
  `bundle_scan_empty`/`bundle_scan_failed`.
- The requested Python matrix runs 59 tests: 58 pass and its only failure is
  `test_node_driver_contract_tests_run_provider_free`, caused by those same two
  nested handoff cases.
- With the repository venv and prescribed environment, the standalone
  `scripts.test_n4_gameplay_docs` suite passes 16/16, including the owner-sheet
  size/ASCII, signed-agent, Windows blocker, and checksum-recipe checks.
- `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate --specs`:
  481 passed, 0 failed.
- `OPENSPEC_TELEMETRY=0 DO_NOT_TRACK=1 openspec validate v2-internet-gameplay-verification --strict`:
  passed.
- Default ASCII command reports zero violations but scans zero files because
  the worktree's absolute path includes the policy-excluded `tmp/` component.
  A scoped scan with that exclusion removed scanned
  `scripts/test_n4_gameplay_docs.py`: 1 file, 0 violations.
- `git diff --check`: passed.

All Windows ACL/process tests use injected filesystem and process fakes. No
PowerShell, Windows process, network, browser, booking, or gameplay activity
was performed. The owner-held live Windows self-check is outstanding.

Task 7.7 is checked after the provider-free verification above. The owner-held
live Windows self-check remains outstanding before the independent task 7.8
Overseer verdict; task 7.8 remains unchecked.
