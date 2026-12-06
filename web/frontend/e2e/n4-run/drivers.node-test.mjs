// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  ADAPTER_CONTRACTS,
  assertAdapter,
  isCanonicalSnapshot,
  isInterruptionRecord,
  N4RunError,
} from "./contracts.mjs";
import { createEvidenceSink } from "./evidence-sink.mjs";
import { createFakes, createTripwires } from "./fakes.mjs";
import {
  assertScenarioCoverage,
  buildScenarioRegistry,
} from "./scenario-registry.mjs";

const REPOSITORY_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../..",
);
const DRAFT_PATH = join(
  REPOSITORY_ROOT,
  "openspec",
  "changes",
  "v2-internet-gameplay-verification",
  "reports",
  "n4-live-manifest.draft.json",
);
const SCRATCH_PARENT = join(REPOSITORY_ROOT, "tmp");
mkdirSync(SCRATCH_PARENT, { recursive: true });
const SCRATCH_ROOT = mkdtempSync(join(SCRATCH_PARENT, "n4-run-drivers-"));
const SOURCE_SHA = "a".repeat(40);
const RUN_ID = "n4-20261206T120000Z-driver-test";
const CLIENT_IDENTITY = Object.freeze({
  "windows-chrome": ["windows", "chrome"],
  "windows-edge": ["windows", "edge"],
  "linux-chrome": ["linux", "chrome"],
  "linux-firefox": ["linux", "firefox"],
  "macos-safari": ["macos", "safari"],
  "macos-chrome": ["macos", "chrome"],
});
const EXPECTED_CONTRACT_METHODS = Object.freeze({
  HostController: [
    "prepareIsolatedCopy",
    "start",
    "startSharing",
    "issuePlayerAccess",
    "issueInvalidAccess",
    "seedCanaries",
    "snapshot",
    "submitHostAction",
    "revokeSharing",
    "restartOwnedServer",
    "cutAckNextSubmission",
    "stopOwned",
  ],
  TunnelController: [
    "start",
    "companionStatus",
    "interruptOwnedCompanion",
    "waitRecovered",
    "stopOwned",
    "provePublicUrlUnreachable",
  ],
  PlayerClient: [
    "identity",
    "login",
    "snapshot",
    "selectPc",
    "submit",
    "reconnect",
    "attemptStaleSession",
    "attemptStaleAsset",
    "probeHostOnlySurface",
    "scanSnapshotCanaries",
    "collectBroadcasts",
    "probeUnsafeRendering",
    "disconnect",
    "exportBundle",
  ],
  ProviderLedger: ["reserve", "record", "totals"],
  ExternalClientHandoff: ["requestLane"],
  EvidenceSink: [
    "writePreflight",
    "writeResult",
    "writeProviderLedger",
    "writeRun",
    "writeTeardown",
    "seal",
  ],
  Clock: ["nowUtc", "monotonic", "sleep"],
});

test.after(() => {
  rmSync(SCRATCH_ROOT, { recursive: true, force: true });
});

function expectCode(fn, code) {
  assert.throws(fn, (error) => {
    assert.ok(error instanceof N4RunError);
    assert.equal(error.code, code);
    return true;
  });
}

function createScratchRoot(label) {
  const root = join(SCRATCH_ROOT, label);
  mkdirSync(root);
  return root;
}

function testPythonPath() {
  const pythonPath = process.env.N4_GATE_TEST_PYTHON;
  assert.ok(
    typeof pythonPath === "string" && pythonPath.length > 0,
    "N4_GATE_TEST_PYTHON must be set to the repository venv Python executable.",
  );
  assert.ok(
    pythonPath.startsWith("/") || /^[A-Za-z]:[\\/]/.test(pythonPath),
    "N4_GATE_TEST_PYTHON must be an absolute executable path.",
  );
  return pythonPath;
}

function createTestEvidenceSink(options) {
  return createEvidenceSink({
    ...options,
    pythonPath: testPythonPath(),
  });
}

function frozenManifest() {
  const manifest = JSON.parse(readFileSync(DRAFT_PATH, "ascii"));
  manifest.description = "Frozen synthetic N4 run-driver test manifest.";
  manifest.status = "frozen";
  manifest.model_provider_route = "approved-synthetic-provider-route";
  for (const cell of manifest.matrix.cells) cell.owner_approved = true;
  return manifest;
}

function hash(value) {
  return createHash("sha256").update(value).digest("hex");
}

function externalProof() {
  return {
    client_egress_sha256: "1".repeat(64),
    host_egress_sha256: "2".repeat(64),
    host_lan_cidrs: ["192.168.1.0/24"],
    client_routes_avoid_host_lan: true,
    route_evidence_sha256: "3".repeat(64),
    operator_attests_different_network: true,
    client_target_hostname: "neq-n4.example.org",
    request_scheme: "https",
    observed_at_utc: "2026-12-06T12:15:00Z",
    dns_a_records: ["1.1.1.1"],
    dns_aaaa_records: ["2606:4700:4700::1111"],
    tls_chain_valid: true,
    tls_hostname_match: true,
    tls_certificate_valid: true,
    certificate_fingerprint_sha256: "4".repeat(64),
    hosts_file_override_absent: true,
    os_proxy_override_absent: true,
    browser_proxy_override_absent: true,
    request_target_not_local_or_private: true,
    no_direct_route_to_host_lan: true,
    host_access_only_configured_ingress: true,
    host_access_record_sha256: "5".repeat(64),
    forwarded_client_ip_headers_trusted: false,
  };
}

function preflightReport(manifestDigest) {
  return {
    run_id: RUN_ID,
    manifest_sha256: manifestDigest,
    booking_digest: manifestDigest,
    preflight_digest: manifestDigest,
    source_identity: {
      git_sha: SOURCE_SHA,
      git_worktree_state: "clean",
      git_worktree_clean: true,
    },
    provider_attempts: 0,
    tunnel_creations: 0,
    network_contacts: 0,
    checks: [
      {
        id: "run-id-format",
        expected: "n4-<utc yyyymmddThhmmssZ>-<slug>",
        observed: RUN_ID,
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "manifest-digest-binding",
        expected: "raw-byte SHA-256 matches booking and preflight digests",
        observed: { booking_matches: true, preflight_matches: true },
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "manifest-freeze-readiness",
        expected: "freeze-ready",
        observed: "freeze-ready",
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "evidence-directory",
        expected: "contained and empty before report write",
        observed: "contained-and-empty",
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
    ],
    verdict: "READY_FOR_PRIMARY_REVIEW",
  };
}

function runRecord(manifestDigest) {
  return {
    run_id: RUN_ID,
    source_sha: SOURCE_SHA,
    clean_tree: true,
    manifest_sha256: manifestDigest,
    booking_digest: manifestDigest,
    preflight_digest: manifestDigest,
    started_utc: "2026-12-06T12:00:00Z",
    ended_utc: "2026-12-06T12:30:00Z",
    host_lanes: ["macos-arm64", "linux-arm64"],
    tunnel_creations: {
      "macos-arm64": 1,
      "linux-arm64": 1,
    },
  };
}

function teardownRecord() {
  return {
    owned_processes_stopped: true,
    port_8360_free: true,
    port_8370_free: true,
    public_url_unreachable: true,
    public_url_unreachable_proof_sha256: "6".repeat(64),
    port_8357_touched: false,
    gate_identity_revoked_or_deleted: true,
    redacted_evidence_retained: true,
  };
}

function assertCollectorChecksums(root) {
  const sums = readFileSync(join(root, "SHA256SUMS"), "ascii");
  assert.ok(sums.endsWith("\n"));
  assert.doesNotMatch(sums, /\\/);
  const lines = sums.trimEnd().split("\n");
  assert.ok(lines.length > 0);
  const seen = new Set();
  for (const line of lines) {
    const match = /^([a-f0-9]{64})  ([\x20-\x7e]+)$/.exec(line);
    assert.ok(match, `invalid checksum row: ${line}`);
    const [, digest, relativePath] = match;
    assert.ok(!seen.has(relativePath), `duplicate checksum path: ${relativePath}`);
    seen.add(relativePath);
    assert.equal(hash(readFileSync(join(root, ...relativePath.split("/")))), digest);
  }
  assert.ok(!seen.has("SHA256SUMS"));
}

function invokeCollector(bundleRoot, manifestPath, manifestDigest) {
  const python = testPythonPath();
  const env = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
  };
  for (const key of ["HOME", "TMPDIR"]) {
    if (process.env[key] !== undefined) env[key] = process.env[key];
  }
  return spawnSync(
    python,
    [
      "-m",
      "scripts.n4_gate.collector",
      "verify",
      bundleRoot,
      "--manifest",
      manifestPath,
      "--booking-digest",
      manifestDigest,
      "--preflight-digest",
      manifestDigest,
    ],
    {
      cwd: REPOSITORY_ROOT,
      env,
      encoding: "utf8",
      timeout: 30_000,
      maxBuffer: 65_536,
    },
  );
}

test("adapter contracts are exact and deterministic fakes satisfy them", () => {
  assert.deepEqual(
    Object.fromEntries(
      Object.entries(ADAPTER_CONTRACTS).map(([name, contract]) => [
        name,
        [...contract.methods],
      ]),
    ),
    EXPECTED_CONTRACT_METHODS,
  );
  const fakes = createFakes();
  for (const [name, expectedMethods] of Object.entries(EXPECTED_CONTRACT_METHODS)) {
    const adapter = assertAdapter(name, fakes.adapters[name]);
    assert.deepEqual(Object.keys(adapter).sort(), [...expectedMethods].sort());
  }

  const host = fakes.adapters.HostController;
  assert.deepEqual(host.start({ host: "macos-arm64", port: 8360 }), {
    instanceId: "fake-instance-1",
  });
  assert.deepEqual(host.snapshot(), {
    party_sha256: "1".repeat(64),
    character_sha256s: { "character-a": "2".repeat(64) },
    encounter_sha256s: {},
    receipts: [],
    revisions: {
      active_character_revision: 1,
      party_revision: 1,
      encounter_revision: 0,
    },
    instance_id: "fake-instance-1",
    session_epoch_hash: "8".repeat(64),
    active_character_hash: "9".repeat(64),
    processing_state: "idle",
    event_order_hash: "a".repeat(64),
    mutation_count: 0,
    roster_count: 1,
  });
  assert.equal(fakes.calls.length, 2);
  assert.equal(fakes.calls[0].sequence, 1);
  assert.equal(fakes.calls[1].method, "snapshot");
  assert.throws(() => assertAdapter("HostController", {
    ...host,
    unapprovedOperation() {},
  }), { code: "adapter_contract_invalid" });

  const scripted = createFakes({
    scripts: {
      HostController: {
        start: [{ instanceId: "scripted-1" }, { instanceId: "scripted-2" }],
      },
      Clock: {
        sleep: [(seconds) => seconds, (seconds) => seconds * 2],
      },
    },
  });
  assert.deepEqual(
    scripted.adapters.HostController.start({}).instanceId,
    "scripted-1",
  );
  assert.deepEqual(
    scripted.adapters.HostController.start({}).instanceId,
    "scripted-2",
  );
  assert.equal(scripted.adapters.Clock.sleep(3), 3);
  assert.equal(scripted.adapters.Clock.sleep(3), 6);
  assert.throws(
    () => createFakes({
      failures: { HostController: { start: "unexpected_side_effect" } },
    }).adapters.HostController.start({}),
    { code: "unexpected_side_effect" },
  );
  const strictFakes = createFakes({
    strictUnscripted: true,
    scripts: {
      HostController: {
        start: { instanceId: "scripted-only" },
      },
    },
  });
  assert.deepEqual(
    strictFakes.adapters.HostController.start({}),
    { instanceId: "scripted-only" },
  );
  expectCode(
    () => strictFakes.adapters.HostController.snapshot(),
    "unexpected_side_effect",
  );
  assert.throws(() => createTripwires().network.request(), {
    code: "unexpected_side_effect",
  });
});

test("canonical state and interruption contracts reject malformed observations", () => {
  const snapshot = {
    party_sha256: "1".repeat(64),
    character_sha256s: { "character-a": "2".repeat(64) },
    encounter_sha256s: {},
    receipts: [{ receipt_sha256: "3".repeat(64), event_cursor: 0, revision: 1 }],
    revisions: {
      active_character_revision: 1,
      party_revision: 1,
      encounter_revision: 0,
    },
    instance_id: "instance-a",
    session_epoch_hash: "8".repeat(64),
    active_character_hash: "9".repeat(64),
    processing_state: "idle",
    event_order_hash: "a".repeat(64),
    mutation_count: 0,
    roster_count: 1,
  };
  assert.equal(isCanonicalSnapshot(snapshot), true);
  assert.equal(isCanonicalSnapshot({ ...snapshot, receipts: [{ ...snapshot.receipts[0], event_cursor: -1 }] }), false);
  const interruption = {
    start: 1,
    end: 3,
    seconds: 2,
    effective_cap_seconds: 60,
    pid_identity_hash: "4".repeat(64),
    target_checks: [{
      observation: 1,
      matching_candidates: 1,
      result: "matched_owned_companion",
      identity_hash: "5".repeat(64),
    }],
    signal_sent: true,
  };
  assert.equal(isInterruptionRecord(interruption), true);
  assert.equal(isInterruptionRecord({ ...interruption, pid_identity_hash: "raw-pid" }), false);
});

test("scenario registry preserves manifest shapes and approved cell coverage", () => {
  const manifest = frozenManifest();
  const registry = buildScenarioRegistry(manifest);
  assert.deepEqual(Object.keys(registry), ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]);
  assert.deepEqual(registry.S3.partyShapes, ["1pc", "4pc"]);
  assert.equal(registry.S5.requiresFaultInjection, true);
  assert.equal(registry.S6.requiresFaultInjection, true);
  assert.equal(registry.S2.requiresExternalClient, true);
  assert.equal(registry.S2.usesProvider, false);

  const approvedCell = manifest.matrix.cells[0];
  assert.deepEqual(
    assertScenarioCoverage(manifest, approvedCell),
    approvedCell.scenarios.flatMap((scenarioId) =>
      registry[scenarioId].partyShapes.map((partyShape) => ({
        scenario: scenarioId,
        partyShape,
      }))
    ),
  );
  const unapproved = { ...approvedCell, owner_approved: false };
  assert.deepEqual(assertScenarioCoverage({
    ...manifest,
    matrix: { ...manifest.matrix, cells: [unapproved] },
  }, unapproved), []);
  assert.throws(
    () => buildScenarioRegistry({
      ...manifest,
      scenarios: manifest.scenarios.slice(1),
    }),
    { code: "scenario_registry_invalid" },
  );
});

test("collector evidence sink seals the exact layout accepted by the Python collector", () => {
  const manifest = frozenManifest();
  const bundleRoot = createScratchRoot("collector-bundle");
  const manifestPath = join(SCRATCH_ROOT, "frozen-manifest.json");
  const manifestBytes = Buffer.from(`${JSON.stringify(manifest, null, 2)}\n`, "ascii");
  writeFileSync(manifestPath, manifestBytes, { flag: "wx" });
  const manifestDigest = hash(manifestBytes);
  const registry = buildScenarioRegistry(manifest);
  const sink = createTestEvidenceSink({ root: bundleRoot });

  assert.deepEqual(sink.writePreflight(preflightReport(manifestDigest)), {
    written: true,
    path: "preflight/n4-preflight-report.json",
  });
  assert.deepEqual(sink.writeRun(runRecord(manifestDigest)), {
    written: true,
    path: "run.json",
  });
  sink.writeProviderLedger([]);

  let rowCount = 0;
  for (const cell of manifest.matrix.cells) {
    for (const row of assertScenarioCoverage(manifest, cell)) {
      const scenario = manifest.scenarios.find(({ id }) => id === row.scenario);
      const [os, browser] = CLIENT_IDENTITY[cell.client];
      sink.writeResult(
        {
          host: cell.host,
          client: cell.client,
          scenario: row.scenario,
          partyShape: row.partyShape,
        },
        {
          cell: `${cell.host}__${cell.client}`,
          scenario: row.scenario,
          party_shape: row.partyShape,
          seed_identity: {
            fixture_id: manifest.seed_identity.fixture_id,
            sha256: "7".repeat(64),
          },
          client: {
            os,
            os_version: "synthetic-os",
            browser,
            browser_version: "1.0.0",
          },
          external_network_proof: externalProof(),
          assertions: scenario.assertion_ids.map((id) => ({
            id,
            expected: "expected synthetic outcome",
            observed: "observed synthetic outcome",
            verdict: "ok",
          })),
          ...(row.scenario === "S5"
            ? {
              failure_injection: {
                schema: "n4-failure-injection.v1",
                scenario_id: "S5",
                interruption: {
                  start: 10,
                  end: 11,
                  seconds: 1,
                  effective_cap_seconds: 60,
                  pid_identity_hash: "8".repeat(64),
                  target_checks: [],
                  signal_sent: true,
                },
              },
            }
            : row.scenario === "S6"
            ? {
              failure_injection: {
                schema: "n4-failure-injection.v1",
                scenario_id: "S6",
                submission_attempt_count: 1,
                ack_lost_after_admission: true,
                committed_before_ack_loss: true,
                owned_restart_attempts: 1,
                instance_identity_changed: true,
                session_epoch_changed: true,
                stale_session_refused_or_reauth_required: true,
                stale_asset_refused_or_reload_required: true,
              },
            }
            : {}),
        },
      );
      rowCount += 1;
    }
  }
  assert.ok(rowCount > 0);
  sink.writeTeardown(teardownRecord());
  const sealed = sink.seal();
  assert.equal(sealed.sealed, true);
  assert.ok(sealed.fileCount > rowCount);
  assertCollectorChecksums(bundleRoot);
  assert.ok(readdirSync(join(bundleRoot, "cells", "macos-arm64__windows-chrome", "S1", "1pc")).includes("result.json"));
  assert.throws(
    () => sink.writeRun(runRecord(manifestDigest)),
    { code: "evidence_seal_failed" },
  );

  const result = invokeCollector(bundleRoot, manifestPath, manifestDigest);
  assert.equal(result.error, undefined, `${result.error ?? ""}`);
  assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
  assert.match(result.stdout, /^READY_FOR_PRIMARY_REVIEW\n/);
});

test("sink refuses duplicate, secret-bearing, non-ASCII, and malformed evidence", () => {
  const manifest = frozenManifest();
  const digest = "d".repeat(64);
  expectCode(
    () => createEvidenceSink({ root: createScratchRoot("missing-python") }),
    "python_unavailable",
  );
  const symlinkTarget = createScratchRoot("symlink-target");
  const symlinkRoot = join(SCRATCH_ROOT, "symlink-root");
  symlinkSync(symlinkTarget, symlinkRoot, "dir");
  expectCode(
    () => createEvidenceSink({
      root: symlinkRoot,
      pythonPath: testPythonPath(),
    }),
    "evidence_root_invalid",
  );
  const traversalPath = [
    SCRATCH_ROOT,
    "path-parent",
    "..",
    "path-target",
  ].join(sep);
  expectCode(
    () => createEvidenceSink({
      root: traversalPath,
      pythonPath: testPythonPath(),
    }),
    "evidence_path_invalid",
  );
  const root = createScratchRoot("invalid-bundle");
  const sink = createTestEvidenceSink({
    root,
    sensitiveValues: ["one-time-invitation-value"],
  });
  const record = runRecord(digest);
  sink.writeRun(record);
  expectCode(() => sink.writeRun(record), "evidence_file_exists");

  const rootForSecret = createScratchRoot("secret-bundle");
  const secretSink = createTestEvidenceSink({ root: rootForSecret });
  expectCode(
    () => secretSink.writeRun({ ...record, credential: "raw-value" }),
    "evidence_secret_field",
  );
  expectCode(
    () => secretSink.writeRun({ ...record, session_epoch: "raw-epoch" }),
    "evidence_secret_field",
  );
  expectCode(
    () => secretSink.writeRun({ ...record, operator_note: "caf\u00e9" }),
    "evidence_non_ascii",
  );
  expectCode(
    () => sink.writePreflight({ ...preflightReport(digest), observed: "one-time-invitation-value" }),
    "evidence_secret_field",
  );

  const result = {
    cell: "macos-arm64__windows-chrome",
    scenario: "S1",
    party_shape: "1pc",
    seed_identity: { fixture_id: "fixture", sha256: "7".repeat(64) },
    client: {
      os: "windows",
      os_version: "synthetic-os",
      browser: "chrome",
      browser_version: "1.0.0",
    },
    external_network_proof: externalProof(),
    assertions: [{
      id: "S1-valid-login-accepted",
      expected: "valid join succeeds",
      observed: "valid join succeeds",
      verdict: "ok",
    }],
    credential: "redacted",
  };
  const rowIdentity = {
    host: "macos-arm64",
    client: "windows-chrome",
    scenario: "S1",
    partyShape: "1pc",
  };
  expectCode(
    () => secretSink.writeResult(rowIdentity, result),
    "evidence_secret_field",
  );
  const valueSink = createTestEvidenceSink({
    root: createScratchRoot("sensitive-value-bundle"),
    sensitiveValues: ["one-time-invitation-value"],
  });
  expectCode(
    () => valueSink.writeRun({
      ...record,
      operator_note: "received one-time-invitation-value out-of-band",
    }),
    "evidence_secret_field",
  );
  expectCode(
    () => secretSink.writeResult(
      { ...rowIdentity, scenario: "../escape" },
      result,
    ),
    "result_schema_invalid",
  );
  expectCode(
    () => secretSink.writeProviderLedger([
      {
        host: "macos-arm64",
        scenario: "S1",
        task: "join",
        attempt: 0,
        model: "model",
        provider: "provider",
        retry_or_fallback: false,
        cost_cents: 1,
      },
    ]),
    "provider_ledger_invalid",
  );
  assert.deepEqual(assertScenarioCoverage(manifest, {
    host: "invalid-host",
    client: "invalid-client",
  }), []);
});
