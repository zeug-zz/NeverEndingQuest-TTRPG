// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import {
  cpSync,
  lstatSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { join } from "node:path";
import test from "node:test";
import {
  executeFinalize,
} from "./finalize.mjs";
import {
  createEvidenceSink,
  writeEvidenceRunPart,
} from "./evidence-sink.mjs";
import { N4RunError } from "./contracts.mjs";
import { createFakes } from "./fakes.mjs";
import { executeRunGate } from "./run-gate.mjs";
import { assertScenarioCoverage } from "./scenario-registry.mjs";
import { executeGate, main } from "../n4-gate.mjs";
import {
  BOOKING_ID,
  FIXTURE_SHA,
  NOW_UTC,
  PYTHON_PATH,
  REPOSITORY_ROOT,
  SOURCE_SHA,
  bookingRecord,
  cleanupRunGateFixtures,
  makeFixture,
  n3PassRecord,
  sourceIdentity,
  writeJson,
} from "./run-gate-test-fixtures.mjs";

const PROOF = Object.freeze({
  client_egress_sha256: "1".repeat(64),
  host_egress_sha256: "2".repeat(64),
  host_lan_cidrs: ["10.0.0.0/8"],
  client_routes_avoid_host_lan: true,
  route_evidence_sha256: "3".repeat(64),
  operator_attests_different_network: true,
  client_target_hostname: "neq-n4.example.org",
  request_scheme: "https",
  observed_at_utc: NOW_UTC,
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
});
const ACCEPTED_TEARDOWN = Object.freeze({
  owned_processes_stopped: true,
  port_8360_free: true,
  port_8370_free: true,
  public_url_unreachable: true,
  public_url_unreachable_proof_sha256: "6".repeat(64),
  port_8357_touched: false,
  gate_identity_revoked_or_deleted: true,
  redacted_evidence_retained: true,
});
const CLIENT_IDENTITIES = Object.freeze({
  "windows-chrome": ["windows", "chrome"],
  "windows-edge": ["windows", "edge"],
  "linux-chrome": ["linux", "chrome"],
  "linux-firefox": ["linux", "firefox"],
  "macos-safari": ["macos", "safari"],
  "macos-chrome": ["macos", "chrome"],
});
const runTime = "2026-12-06T12:15:00Z";
let fixture;
let booking;
let n3;
let baseRoot;
let templateRoot;
let factoryCalls = 0;

function readJson(path) {
  return JSON.parse(readFileSync(path, "ascii"));
}

function snapshotTree(root) {
  const visit = (path) => {
    let metadata;
    try {
      metadata = lstatSync(path);
    } catch (error) {
      if (error?.code === "ENOENT") return null;
      throw error;
    }
    if (metadata.isSymbolicLink()) {
      return { symlink: true, mode: metadata.mode & 0o777 };
    }
    if (metadata.isFile()) {
      return {
        bytes: readFileSync(path).toString("hex"),
        mode: metadata.mode & 0o777,
      };
    }
    if (!metadata.isDirectory()) return { other: true };
    return {
      mode: metadata.mode & 0o777,
      entries: readdirSync(path).sort().map((name) => [
        name,
        visit(join(path, name)),
      ]),
    };
  };
  return visit(root);
}

function errorCode(code) {
  return (error) => {
    assert.ok(error instanceof N4RunError);
    assert.equal(error.code, code);
    return true;
  };
}

function syntheticResult(manifest, cell, scenarioId, partyShape) {
  const [os, browser] = CLIENT_IDENTITIES[cell.client];
  const scenario = manifest.scenarios.find((entry) => entry.id === scenarioId);
  const result = {
    cell: `${cell.host}__${cell.client}`,
    scenario: scenarioId,
    party_shape: partyShape,
    seed_identity: {
      fixture_id: manifest.seed_identity.fixture_id,
      sha256: FIXTURE_SHA,
    },
    client: {
      os,
      os_version: "synthetic-os",
      browser,
      browser_version: "1.0.0",
    },
    external_network_proof: structuredClone(PROOF),
    assertions: scenario.assertion_ids.map((id) => ({
      id,
      expected: "observed",
      observed: "observed",
      verdict: "ok",
    })),
  };
  if (scenarioId === "S5") {
    result.failure_injection = {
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
    };
  } else if (scenarioId === "S6") {
    result.failure_injection = {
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
    };
  }
  return result;
}

function syntheticPart(fixtureValue, cell, scenario) {
  return {
    run_id: fixtureValue.runId,
    source_sha: SOURCE_SHA,
    manifest_sha256: fixtureValue.manifestDigest,
    booking_digest: fixtureValue.manifestDigest,
    preflight_digest: fixtureValue.manifestDigest,
    host: cell.host,
    cell: `${cell.host}__${cell.client}`,
    scenario,
    started_utc: runTime,
    ended_utc: runTime,
    tunnel_creations: 0,
    row_status: "RECORDED",
  };
}

function finalizerOptions(root, overrides = {}) {
  return {
    root,
    pythonPath: PYTHON_PATH,
    manifest: fixture.manifest,
    manifestPath: fixture.manifestPath,
    manifestDigest: fixture.manifestDigest,
    sourceIdentity: sourceIdentity(),
    runId: fixture.runId,
    bookingRecord: booking,
    n3Record: n3,
    preflightDigest: fixture.manifestDigest,
    bookingDigest: fixture.manifestDigest,
    ...overrides,
  };
}

function copyEvidenceRoot() {
  const directory = join(fixture.scratch, `finalize-case-${Math.random()}`);
  const root = join(directory, "evidence");
  mkdirSync(directory, { recursive: true, mode: 0o700 });
  cpSync(templateRoot, root, { recursive: true });
  return root;
}

function partRoot(root, host, client, scenario = "S1") {
  return join(root, "run-parts", `${host}__${client}__${scenario}`);
}

function mutatePart(root, host, client, scenario, mutate) {
  const path = join(partRoot(root, host, client, scenario), "part.json");
  const part = readJson(path);
  mutate(part);
  writeJson(path, part);
}

function mutatePartAttempts(root, host, client, scenario, attempts) {
  const path = join(
    partRoot(root, host, client, scenario),
    "provider-attempts.json",
  );
  writeJson(path, { attempts });
}

async function assertRefusal({ reason, mutate, overrides, name }) {
  const root = copyEvidenceRoot();
  if (mutate) mutate(root);
  const before = snapshotTree(root);
  await assert.rejects(
    executeFinalize(finalizerOptions(root, overrides)),
    errorCode(reason),
    name,
  );
  assert.deepEqual(snapshotTree(root), before, `${name} must not write evidence`);
  rmSync(join(root, ".."), { recursive: true, force: true });
}

async function makeCompleteSyntheticMatrix() {
  const value = makeFixture();
  const approvedCells = value.manifest.matrix.cells.map(
    (cell) => `${cell.host}:${cell.client}`,
  );
  const bookingRecordValue = bookingRecord(
    value.manifestDigest,
    value.reportSha256,
  );
  bookingRecordValue.approved_cells = approvedCells;
  writeJson(value.bookingPath, bookingRecordValue);

  const fakes = createFakes({ providerCaps: value.manifest.caps });
  const { EvidenceSink: _unused, ...adapters } = fakes.adapters;
  const adapterFactory = async () => {
    factoryCalls += 1;
    return {
      adapters,
      fixture: {
        fixture_id: value.manifest.seed_identity.fixture_id,
        sha256: FIXTURE_SHA,
      },
      providerIdentity: {
        model: "synthetic-model",
        provider: "synthetic-provider",
      },
      sensitiveValues: ["fake-player-handle-1", "fake-invalid-handle"],
    };
  };
  const firstCell = value.manifest.matrix.cells.find((cell) =>
    cell.host === "macos-arm64" && cell.client === "windows-chrome"
  );
  const firstRun = await executeRunGate({
    root: value.evidenceDir,
    pythonPath: PYTHON_PATH,
    runId: value.runId,
    bookingId: BOOKING_ID,
    sourceIdentity: sourceIdentity(),
    manifest: value.manifest,
    manifestDigest: value.manifestDigest,
    bookingDigest: value.manifestDigest,
    preflightDigest: value.manifestDigest,
    preflightReportSha256: value.reportSha256,
    repositoryRoot: REPOSITORY_ROOT,
    cell: firstCell,
    scenario: "S1",
    targetUrl: "https://neq-n4.example.org",
  }, {
    adapterFactory,
    liveAdaptersAuthorization: BOOKING_ID,
    nowUtc: () => NOW_UTC,
  });
  assert.equal(firstRun.row_status, "RECORDED");

  const expected = {
    runId: value.runId,
    sourceSha: SOURCE_SHA,
    manifestDigest: value.manifestDigest,
    bookingDigest: value.manifestDigest,
    preflightDigest: value.manifestDigest,
  };
  const sink = createEvidenceSink({
    root: value.evidenceDir,
    pythonPath: PYTHON_PATH,
    mode: "resume",
    expected,
    preflightReportSha256: value.reportSha256,
  });
  const writtenRows = new Set([`macos-arm64/windows-chrome/S1/1pc`]);
  const writtenParts = new Set(["macos-arm64__windows-chrome__S1"]);
  for (const cell of value.manifest.matrix.cells) {
    for (const { scenario, partyShape } of assertScenarioCoverage(
      value.manifest,
      cell,
    )) {
      const identity = {
        host: cell.host,
        client: cell.client,
        scenario,
        partyShape,
      };
      const key = [
        identity.host,
        identity.client,
        identity.scenario,
        identity.partyShape,
      ].join("/");
      if (!writtenRows.has(key)) {
        sink.writeResult(
          identity,
          syntheticResult(value.manifest, cell, scenario, partyShape),
        );
        writtenRows.add(key);
      }
      const partId = `${cell.host}__${cell.client}__${scenario}`;
      if (!writtenParts.has(partId)) {
        writeEvidenceRunPart(
          sink,
          syntheticPart(value, cell, scenario),
          structuredClone(ACCEPTED_TEARDOWN),
          [],
        );
        writtenParts.add(partId);
      }
    }
  }

  return {
    ...value,
    bookingRecord: bookingRecordValue,
    n3Record: n3PassRecord(),
  };
}

test.before(async () => {
  fixture = await makeCompleteSyntheticMatrix();
  booking = fixture.bookingRecord;
  n3 = fixture.n3Record;
  baseRoot = fixture.evidenceDir;
  templateRoot = join(fixture.scratch, "unfinalized-template");
  cpSync(baseRoot, templateRoot, { recursive: true });
});

test.after(cleanupRunGateFixtures);

test("complete fake-driven matrix finalizes through the real collector after its booking window", async () => {
  const beforeFactoryCalls = factoryCalls;
  const result = await executeGate({
    mode: "finalize",
    manifest: fixture.manifestPath,
    bookingDigest: fixture.manifestDigest,
    preflightDigest: fixture.manifestDigest,
    evidenceDir: baseRoot,
    runId: fixture.runId,
    python: PYTHON_PATH,
    bookingRecord: fixture.bookingPath,
    n3PassRecord: fixture.n3Path,
  }, {
    readWorkspaceIdentity: sourceIdentity,
    nowUtc: () => {
      throw new Error("finalization must not require the current booking window");
    },
    adapterFactory: async () => {
      factoryCalls += 1;
      throw new Error("finalize must not start adapters");
    },
  });
  assert.equal(result.exitCode, 0);
  assert.equal(result.output.verdict, "READY_FOR_PRIMARY_REVIEW");
  assert.doesNotMatch(JSON.stringify(result.output), /\bPASS\b/);
  assert.equal(factoryCalls, beforeFactoryCalls);

  const run = readJson(join(baseRoot, "run.json"));
  assert.deepEqual(run.host_lanes, ["linux-arm64", "macos-arm64"]);
  assert.deepEqual(Object.keys(run.tunnel_creations).sort(), run.host_lanes);
  const teardown = readJson(join(baseRoot, "teardown.json"));
  assert.equal(teardown.aggregate, true);
  for (const field of [
    "owned_processes_stopped",
    "port_8360_free",
    "port_8370_free",
    "public_url_unreachable",
    "gate_identity_revoked_or_deleted",
    "redacted_evidence_retained",
  ]) {
    assert.equal(teardown[field], true);
  }
  for (const path of [
    join(baseRoot, "run.json"),
    join(baseRoot, "provider", "ledger.json"),
    join(baseRoot, "teardown.json"),
    join(baseRoot, "SHA256SUMS"),
  ]) {
    assert.doesNotMatch(
      readFileSync(path, "ascii"),
      /fake-player-handle|fake-invalid-handle|https?:\/\/|credential|password|secret/i,
    );
  }
});

test("a FAIL part is assembled and the real collector returns FAIL", async () => {
  const root = copyEvidenceRoot();
  const part = partRoot(root, "macos-arm64", "windows-chrome", "S1");
  const partPath = join(part, "part.json");
  const record = readJson(partPath);
  record.row_status = "FAIL";
  writeJson(partPath, record);
  const resultPath = join(
    root,
    "cells",
    "macos-arm64__windows-chrome",
    "S1",
    "1pc",
    "result.json",
  );
  const row = readJson(resultPath);
  row.assertions[0].verdict = "fail";
  writeJson(resultPath, row);
  const result = await executeFinalize(finalizerOptions(root));
  assert.equal(result.exitCode, 2);
  assert.equal(result.output.verdict, "FAIL");
  assert.doesNotMatch(JSON.stringify(result.output), /\bPASS\b/);
  rmSync(join(root, ".."), { recursive: true, force: true });
});

test("unknown provider cost is left to the collector, which blocks readiness", async () => {
  const root = copyEvidenceRoot();
  mutatePartAttempts(root, "macos-arm64", "windows-chrome", "S1", [{
    host: "macos-arm64",
    scenario: "S1",
    task: "synthetic-unknown-cost",
    attempt: 1,
    model: "synthetic-model",
    provider: "synthetic-provider",
    retry_or_fallback: false,
    cost_cents: "unknown",
  }]);
  const result = await executeFinalize(finalizerOptions(root));
  assert.equal(result.exitCode, 2);
  assert.equal(result.output.verdict, "BLOCKED");
  assert.ok(result.output.reasons.includes("provider_cost_unknown"));
  rmSync(join(root, ".."), { recursive: true, force: true });
});

test("finalization refuses invalid evidence without changing any evidence bytes", async () => {
  const attemptRows = Array.from({ length: 5 }, (_, index) => ({
    host: "macos-arm64",
    scenario: "S1",
    task: `synthetic-task-${index}`,
    attempt: index + 1,
    model: "synthetic-model",
    provider: "synthetic-provider",
    retry_or_fallback: false,
    cost_cents: 1,
  }));
  const cases = [
    {
      name: "missing part",
      reason: "finalize_parts_incomplete",
      mutate(root) {
        rmSync(partRoot(root, "macos-arm64", "windows-chrome", "S1"), {
          recursive: true,
        });
      },
    },
    {
      name: "duplicate logical part",
      reason: "finalize_duplicate_part",
      mutate(root) {
        rmSync(partRoot(root, "macos-arm64", "windows-edge", "S1"), {
          recursive: true,
          force: true,
        });
        cpSync(
          partRoot(root, "macos-arm64", "windows-chrome", "S1"),
          partRoot(root, "macos-arm64", "windows-edge", "S1"),
          { recursive: true },
        );
      },
    },
    ...[
      ["source SHA", (part) => { part.source_sha = "b".repeat(40); }],
      ["manifest digest", (part) => { part.manifest_sha256 = "b".repeat(64); }],
      ["booking digest", (part) => { part.booking_digest = "b".repeat(64); }],
      ["preflight digest", (part) => { part.preflight_digest = "b".repeat(64); }],
      ["run id", (part) => { part.run_id = "n4-20261206T121501Z-drift"; }],
    ].map(([name, mutate]) => ({
      name: `identity drift: ${name}`,
      reason: "finalize_identity_drift",
      mutate(root) {
        mutatePart(root, "macos-arm64", "windows-chrome", "S1", mutate);
      },
    })),
    {
      name: "part outside booked window",
      reason: "finalize_identity_drift",
      mutate(root) {
        mutatePart(root, "macos-arm64", "windows-chrome", "S1", (part) => {
          part.started_utc = "2026-12-06T11:59:59Z";
        });
      },
    },
    {
      name: "blocked part",
      reason: "finalize_part_blocked",
      mutate(root) {
        mutatePart(root, "macos-arm64", "windows-chrome", "S1", (part) => {
          part.row_status = "BLOCKED";
        });
      },
    },
    {
      name: "unproven teardown",
      reason: "teardown_unproven",
      mutate(root) {
        const path = join(
          partRoot(root, "macos-arm64", "windows-chrome", "S1"),
          "teardown.json",
        );
        const teardown = readJson(path);
        teardown.port_8370_free = false;
        writeJson(path, teardown);
      },
    },
    {
      name: "provider cap exceeded",
      reason: "finalize_provider_cap_exceeded",
      mutate(root) {
        mutatePartAttempts(
          root,
          "macos-arm64",
          "windows-chrome",
          "S1",
          attemptRows,
        );
      },
    },
    {
      name: "tunnel cap exceeded",
      reason: "finalize_tunnel_cap_exceeded",
      mutate(root) {
        mutatePart(root, "macos-arm64", "windows-chrome", "S1", (part) => {
          part.tunnel_creations = 3;
        });
      },
    },
    {
      name: "sealed root",
      reason: "bundle_already_sealed",
      mutate(root) {
        writeFileSync(join(root, "SHA256SUMS"), "sealed\n");
      },
    },
    {
      name: "foreign entry",
      reason: "evidence_root_invalid",
      mutate(root) {
        writeFileSync(join(root, "foreign.txt"), "not an N4 entry\n");
      },
    },
    {
      name: "preflight modified",
      reason: "preflight_report_changed",
      mutate(root) {
        const path = join(root, "preflight", "n4-preflight-report.json");
        const report = readJson(path);
        writeFileSync(path, `${JSON.stringify(report)}\n`);
      },
    },
    ...["run.json", "teardown.json", "provider"].map((name) => ({
      name: `existing top-level ${name}`,
      reason: "finalize_already_written",
      mutate(root) {
        const path = join(root, name);
        if (name === "provider") mkdirSync(path);
        else writeFileSync(path, "{}\n");
      },
    })),
    {
      name: "booking record missing",
      reason: "booking_record_invalid",
      overrides: { bookingRecord: null },
    },
    {
      name: "booking source SHA mismatch",
      reason: "booking_sha_mismatch",
      overrides: {
        bookingRecord: { ...booking, source_sha: "b".repeat(40) },
      },
    },
    {
      name: "N3 record has one leg",
      reason: "n3_pass_single_leg",
      overrides: {
        n3Record: (() => {
          const record = structuredClone(n3);
          delete record.linux;
          return record;
        })(),
      },
    },
    {
      name: "N3 source SHA mismatch",
      reason: "n3_pass_sha_mismatch",
      overrides: {
        n3Record: { ...n3, source_sha: "b".repeat(40) },
      },
    },
  ];

  for (const entry of cases) {
    await assertRefusal(entry);
  }
});

test("a second finalize refuses the sealed bundle without modifying it", async () => {
  const before = snapshotTree(baseRoot);
  await assert.rejects(
    executeFinalize(finalizerOptions(baseRoot)),
    errorCode("bundle_already_sealed"),
  );
  assert.deepEqual(snapshotTree(baseRoot), before);
});

test("CLI main reports usage, forbidden options, and invalid digests without PASS", async () => {
  const base = [
    "--finalize",
    "--manifest",
    "tmp/n4-manifest.json",
    "--booking-digest",
    "a".repeat(64),
    "--preflight-digest",
    "a".repeat(64),
    "--evidence-dir",
    "tmp/router-rollout/v2-network/n4-finalize-test",
    "--booking-record",
    "tmp/n4-booking.json",
    "--n3-pass-record",
    "tmp/n4-n3.json",
  ];
  const cases = [
    { argv: ["--finalize", "--manifest", "manifest.json"], exitCode: 64 },
    { argv: [...base, "--cell", "macos-arm64:windows-chrome"], exitCode: 64 },
    {
      argv: base.map((value, index) =>
        index === base.indexOf("--booking-digest") + 1 ? "invalid" : value
      ),
      exitCode: 2,
    },
  ];
  for (const entry of cases) {
    const outputLines = [];
    const originalLog = console.log;
    console.log = (...values) => outputLines.push(values.map(String).join(" "));
    try {
      assert.equal(await main(entry.argv), entry.exitCode);
    } finally {
      console.log = originalLog;
    }
    const output = outputLines.join("\n");
    assert.doesNotMatch(output, /\bPASS\b/);
    assert.match(output, /"verdict":"BLOCKED"/);
  }
});

test("finalizer has no adapter factory or real-ports import", () => {
  const source = readFileSync(new URL("./finalize.mjs", import.meta.url), "ascii");
  assert.doesNotMatch(source, /real-ports\.mjs|live\/factory\.mjs|productionAdapterFactory/);
  assert.equal(factoryCalls, 1);
});
