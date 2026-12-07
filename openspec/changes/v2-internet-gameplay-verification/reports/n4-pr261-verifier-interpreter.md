# PR-261 Verifier Interpreter Fix

## Decision for Overseer

`N4_VERIFIER_PYTHON`, when present, is authoritative and must resolve to an
absolute, normalized, in-checkout regular non-symlink file with owner execute
permission and no world-write permission. An invalid explicit value fails
closed; it never falls back to the repository venv.

The Overseer's wording that the default launcher be a "regular non-symlink
file under the checkout" cannot hold for a normal virtual environment. The
host's venv launcher follows a symlink chain from `.venv/bin/python` through a
versioned Python launcher to a Homebrew-style base interpreter outside the
checkout. The resolver therefore validates the in-checkout launcher location
and returns that launcher path, rather than returning or requiring the final
realpath to remain in the checkout.

The default launcher may be a symlink or regular file only when
`.venv/pyvenv.cfg` is a regular non-symlink file under the checkout and
`.venv/bin` is a real non-symlink directory under it. Symlink traversal is
bounded to 16 links and rejects loops, dangling targets, control characters,
and traversal segments in absolute targets. Relative symlink paths (including
parent segments required by some Homebrew-style chains) are resolved to an
absolute normalized candidate before use. Explicit interpreter paths still
reject relative/traversal input. The final realpath must be absolute and
normalized, and resolve to a regular executable file that is neither
world-writable nor group-writable when mode information is exposed. Its
containing directories need not be under the checkout. The explicit
`N4_VERIFIER_PYTHON` path keeps the strict regular-non-symlink, in-checkout
rule and receives no symlink exception.

`N4_GATE_TEST_PYTHON` remains a test-only runtime marker. Its presence refuses
arming; when absent, the production armed path checks key presence without
reading the value. Bundle verification receives only the resolved
`verifierInterpreter` field.

## Verification

- Focused resolver and external-client tests: 38/38 passed. A real-filesystem
  probe against the repository venv also resolved to the default launcher path.
- Full Node N4 suites: 427 total, 425 passed, 2 failed. The failures are the
  existing `external-client-handoff` leak-scanner tests: client-bundle export
  and unbound script/key receipt after checksum re-sealing. The first reports
  `bundle_scan_empty` and `bundle_scan_failed`.
- Python N4 wrapper: 59 tests ran, 58 passed, 1 failed in
  `test_node_driver_contract_tests_run_provider_free`; its nested Node suite
  reports the same two failures (6/8 passed).
- Strict OpenSpec validation passed. Scoped ASCII scan: 11 files, 0
  violations. `git diff --check` passed. Added-line security/path grep passed;
  docs contain no `N4_GATE_TEST_PYTHON` references.
- Frontend typecheck was not rerun; this correction changes only `.mjs` and
  Markdown files.
- Tests use injected fakes/spies only. No live booking, provider, network,
  tunnel, browser, listener, or gameplay was run.
