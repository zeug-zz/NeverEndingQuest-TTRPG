// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import {
  createHash,
} from "node:crypto";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import test from "node:test";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { authorizeOperatorAgent } from "./agent/authorization.mjs";
import { writeOperatorClientBundle, expectedAgentBundleBinding } from "./agent/bundle.mjs";
import { canonicalize } from "./agent/canonical-json.mjs";
import { sealClientBundle } from "./agent/client-bundle-cli.mjs";
import {
  verifyOperatorClientBundle,
  verifyOperatorClientBundleBindingRecords,
} from "./agent/verify-bundle.mjs";
import {
  makeFakeSystem,
  makeKeyPair,
  makeSignedFixture,
  SCRIPT_END,
  SCRIPT_START,
} from "./agent/external-client-test-support.mjs";

const REPOSITORY_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../../",
);
const DRAFT_MANIFEST = join(
  REPOSITORY_ROOT,
  "openspec",
  "changes",
  "v2-internet-gameplay-verification",
  "reports",
  "n4-live-manifest.draft.json",
);
const RUN_ID = "n4-20300405T093000Z-handoff-fixture";
const SOURCE_SHA = "a".repeat(40);
const BOOKING_ID = "booking-n4-20300405";
const CELL = "macos-arm64__windows-chrome";
const MARKER = "n4-handoff-marker-never-export-this-value";
const ORIGINAL_PYTHON = process.env.N4_GATE_TEST_PYTHON;
let scratchRoot;

function configureTestPython() {
  if (process.env.N4_GATE_TEST_PYTHON) return;
  const candidates = [
    join(REPOSITORY_ROOT, ".venv", "bin", "python"),
    resolve(REPOSITORY_ROOT, "../../.venv/bin/python"),
  ];
  const found = candidates.find((candidate) => existsSync(candidate));
  if (found !== undefined) process.env.N4_GATE_TEST_PYTHON = found;
}

test.before(() => {
  configureTestPython();
  scratchRoot = mkdtempSync(join(REPOSITORY_ROOT, "tmp", "n4-client-handoff-"));
});

test.after(() => {
  if (scratchRoot !== undefined) {
    rmSync(scratchRoot, { recursive: true, force: true });
  }
  if (ORIGINAL_PYTHON === undefined) {
    delete process.env.N4_GATE_TEST_PYTHON;
  } else {
    process.env.N4_GATE_TEST_PYTHON = ORIGINAL_PYTHON;
  }
});

function newCase(label) {
  const root = join(scratchRoot, label);
  mkdirSync(root);
  return root;
}

function writeCanonical(path, value) {
  writeFileSync(path, canonicalize(value), { flag: "w" });
}

function createManifest(directory) {
  const manifest = JSON.parse(readFileSync(DRAFT_MANIFEST, "ascii"));
  manifest.description = "Frozen synthetic external-client handoff fixture.";
  manifest.status = "frozen";
  manifest.model_provider_route = "synthetic-provider-route";
  for (const cell of manifest.matrix.cells) cell.owner_approved = true;
  const manifestPath = join(directory, "manifest.json");
  const bytes = Buffer.from(`${JSON.stringify(manifest, null, 2)}\n`, "ascii");
  writeFileSync(manifestPath, bytes);
  return {
    manifest,
    manifestPath,
    manifestDigest: createHash("sha256").update(bytes).digest("hex"),
  };
}

function scenarioById(manifest) {
  return new Map(manifest.scenarios.map((scenario) => [scenario.id, scenario]));
}

function scenariosForShape(manifest, partyShape) {
  const cell = manifest.matrix.cells.find((row) =>
    row.host === "macos-arm64" && row.client === "windows-chrome"
  );
  const scenarios = scenarioById(manifest);
  return cell.scenarios.filter((scenarioId) =>
    scenarios.get(scenarioId).party_shapes.includes(partyShape)
  );
}

function externalNetworkProof() {
  return {
    client_egress_sha256: "1".repeat(64),
    host_egress_sha256: "2".repeat(64),
    host_lan_cidrs: ["192.168.1.0/24"],
    client_routes_avoid_host_lan: true,
    route_evidence_sha256: "3".repeat(64),
    operator_attests_different_network: true,
    client_target_hostname: "quest-lane.example.net",
    request_scheme: "https",
    observed_at_utc: "2030-04-05T09:35:00Z",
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

function resultFor(manifest, authorization, scenario, partyShape) {
  const scenarioDocument = scenarioById(manifest).get(scenario);
  return {
    cell: CELL,
    scenario,
    party_shape: partyShape,
    seed_identity: {
      fixture_id: authorization.claims.seed_identity.fixture_id,
      sha256: authorization.claims.seed_identity.sha256,
    },
    client: authorization.claims.client,
    external_network_proof: externalNetworkProof(),
    assertions: scenarioDocument.assertion_ids.map((id) => ({
      id,
      expected: "manifest assertion",
      observed: "synthetic provider-free observation",
      verdict: "ok",
    })),
  };
}

async function authorizationFor({
  manifest,
  manifestDigest,
  keyPair,
  partyShape,
  randomByte,
}) {
  const scenarios = scenariosForShape(manifest, partyShape);
  const byId = scenarioById(manifest);
  const steps = scenarios.map((scenario, index) => ({
    step_id: `collect-${partyShape}-${scenario}-${index}`,
    type: "collect",
    params: {
      scenario_id: scenario,
      assertion_ids: byId.get(scenario).assertion_ids,
    },
  }));
  const fixture = await makeSignedFixture({
    keyPair,
    nowUtc: SCRIPT_START,
    sys: makeFakeSystem({ issueAt: "2030-04-05T09:00:00Z", randomByte }),
    scriptOverrides: {
      booking_id: BOOKING_ID,
      run_id: RUN_ID,
      source_sha: SOURCE_SHA,
      manifest_sha256: manifestDigest,
      cell: CELL,
      scenarios,
      party_shape: partyShape,
      target_hostname: "quest-lane.example.net",
      not_before_utc: SCRIPT_START,
      not_after_utc: SCRIPT_END,
      steps,
    },
    scopeOverrides: {
      booking_digest: manifestDigest,
      preflight_digest: manifestDigest,
      seed_identity: {
        fixture_id: manifest.seed_identity.fixture_id,
        sha256: "e".repeat(64),
      },
    },
  });
  const authorization = await authorizeOperatorAgent({
    scriptBytes: fixture.scriptBytes,
    claimsBytes: fixture.claimsBytes,
    token: fixture.token,
    targetUrl: fixture.targetUrl,
    trustedPublicKeySha256: fixture.trustedPublicKeySha256,
    sys: fixture.sys,
  });
  return { authorization, scenarios };
}

async function buildBundle(label) {
  const directory = newCase(label);
  const { manifest, manifestPath, manifestDigest } = createManifest(directory);
  const keyPair = makeKeyPair();
  const segments = [];
  for (const [index, partyShape] of ["1pc", "4pc"].entries()) {
    const { authorization, scenarios } = await authorizationFor({
      manifest,
      manifestDigest,
      keyPair,
      partyShape,
      randomByte: 0x30 + index * 2,
    });
    segments.push({
      authorization,
      started_utc: SCRIPT_START,
      ended_utc: "2030-04-05T09:45:00Z",
      rows: scenarios.map((scenario) => ({
        scenario,
        party_shape: partyShape,
        result: resultFor(manifest, authorization, scenario, partyShape),
      })),
    });
  }

  const bundleDirectory = join(directory, "client-bundle");
  const markerFile = join(directory, "private-marker.txt");
  writeFileSync(markerFile, MARKER, { mode: 0o600 });
  const bundle = writeOperatorClientBundle({
    segments,
    outputDirectory: bundleDirectory,
  });
  const expectedBindings = segments.flatMap((segment) =>
    segment.rows.map((row) =>
      expectedAgentBundleBinding(segment.authorization, row.scenario)
    )
  );
  const verificationInput = {
    bundleDirectory,
    manifestPath,
    bookingDigest: manifestDigest,
    preflightDigest: manifestDigest,
    runId: RUN_ID,
    cell: CELL,
    sourceSha: SOURCE_SHA,
    expectedBindings,
    secretFiles: [markerFile],
  };
  const verify = () => verifyOperatorClientBundle(verificationInput);
  return {
    bundle,
    bundleDirectory,
    directory,
    expectedBindings,
    manifest,
    manifestDigest,
    manifestPath,
    markerFile,
    segments,
    verificationInput,
    verify,
  };
}

function reseal(bundleDirectory) {
  unlinkSync(join(bundleDirectory, "SHA256SUMS"));
  const result = sealClientBundle(bundleDirectory);
  assert.deepEqual(result, {
    status: "READY_FOR_PRIMARY_REVIEW",
    reasons: [],
    exitCode: 0,
  });
}

test("the agent exports the existing client-bundle layout with primary-verifiable bindings", async () => {
  const fixture = await buildBundle("valid");
  const result = fixture.verify();

  assert.equal(fixture.bundle.status, "READY_FOR_PRIMARY_REVIEW");
  assert.equal(fixture.bundle.row_count, 11);
  assert.equal(
    result.status,
    "READY_FOR_PRIMARY_REVIEW",
    JSON.stringify(result),
  );
  assert.deepEqual(result.reasons, []);
  assert.match(result.bundle_sha256, /^[a-f0-9]{64}$/);
  const entries = readFileSync(
    join(fixture.bundleDirectory, "SHA256SUMS"),
    "ascii",
  );
  assert.match(entries, /client\.json\n/);
  assert.match(entries, /results\/S1\/1pc\/result\.json/);
  assert.match(entries, /artifacts\/S1\/1pc\/agent-binding\.json/);
  assert.equal(entries.includes(fixture.segments[0].authorization.script_sha256), false);
  assert.equal(entries.includes(fixture.segments[0].authorization.claims.token_sha256), false);
  assert.equal(entries.includes(MARKER), false);
});

test("the producer rejects duplicate rows before creating an output bundle", async () => {
  const fixture = await buildBundle("duplicate-producer-seed");
  const segment = fixture.segments[0];
  const outputDirectory = join(fixture.directory, "duplicate-bundle");
  const duplicateRows = [...segment.rows, segment.rows[0]];

  assert.throws(
    () => writeOperatorClientBundle({
      segments: [{ ...segment, rows: duplicateRows }],
      outputDirectory,
    }),
    (error) => error?.code === "bundle_row_duplicate",
  );
  assert.equal(existsSync(outputDirectory), false);
});

test("the binding-record check accepts a clean bundle without running the leak scanner", async () => {
  const fixture = await buildBundle("binding-records-valid");

  assert.deepEqual(
    verifyOperatorClientBundleBindingRecords(fixture.verificationInput),
    { valid: true, reason: null },
  );
});

test("the verifier refuses checksum-tampered client results", async () => {
  const fixture = await buildBundle("tampered");
  const resultPath = join(
    fixture.bundleDirectory,
    "results",
    "S1",
    "1pc",
    "result.json",
  );
  writeFileSync(resultPath, `${readFileSync(resultPath, "ascii")} `);

  const result = fixture.verify();
  assert.notEqual(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.ok(result.reasons.length > 0);
});

test("the verifier refuses duplicate attempted rows even when checksums are resealed", async () => {
  const fixture = await buildBundle("duplicate-bundle");
  const clientPath = join(fixture.bundleDirectory, "client.json");
  const client = JSON.parse(readFileSync(clientPath, "ascii"));
  client.attempted.push({ ...client.attempted[0] });
  writeCanonical(clientPath, client);
  reseal(fixture.bundleDirectory);

  const result = fixture.verify();
  assert.notEqual(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.ok(result.reasons.length > 0);
});

test("the verifier refuses an unbound script/key receipt after checksum re-sealing", async () => {
  const fixture = await buildBundle("unbound");
  const bindingPath = join(
    fixture.bundleDirectory,
    "artifacts",
    "S1",
    "1pc",
    "agent-binding.json",
  );
  const binding = JSON.parse(readFileSync(bindingPath, "ascii"));
  binding.agent_key_sha256 = "f".repeat(64);
  writeCanonical(bindingPath, binding);
  reseal(fixture.bundleDirectory);

  assert.deepEqual(
    verifyOperatorClientBundleBindingRecords(fixture.verificationInput),
    { valid: false, reason: "bundle_binding_mismatch" },
  );
  const result = fixture.verify();
  assert.equal(result.status, "FAIL");
  assert.deepEqual(result.reasons, ["bundle_binding_mismatch"]);
});

test("the N3 marker scan refuses marker-bearing returned bundles", async () => {
  const fixture = await buildBundle("marker-bearing");
  const markerArtifact = join(
    fixture.bundleDirectory,
    "artifacts",
    "S1",
    "1pc",
    "operator-note.txt",
  );
  writeFileSync(markerArtifact, `synthetic note ${MARKER}`, { flag: "wx" });
  reseal(fixture.bundleDirectory);

  const result = fixture.verify();
  assert.notEqual(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.ok(result.reasons.length > 0);
  assert.equal(JSON.stringify(result).includes(MARKER), false);
});

test("the verifier refuses secret-bearing artifacts even with a valid checksum", async () => {
  const fixture = await buildBundle("secret-bearing");
  const secretArtifact = join(
    fixture.bundleDirectory,
    "artifacts",
    "S1",
    "1pc",
    "extra.json",
  );
  writeFileSync(
    secretArtifact,
    "{\"player_credential\":\"synthetic-sensitive-value\"}",
    { flag: "wx" },
  );
  reseal(fixture.bundleDirectory);

  const result = fixture.verify();
  assert.notEqual(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.ok(result.reasons.length > 0);
  assert.equal(JSON.stringify(result).includes("synthetic-sensitive-value"), false);
});
