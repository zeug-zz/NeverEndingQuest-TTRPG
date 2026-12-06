// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import {
  lstatSync,
  readFileSync,
  readdirSync,
} from "node:fs";
import { join, relative } from "node:path";
import test from "node:test";

import {
  FIXTURE_SHA,
  N4_HOST,
  N4_CLIENT,
  REPOSITORY_ROOT,
  TARGET_URL,
  cleanupRunGateFixtures,
  makeFixture,
  sourceIdentity,
} from "../run-gate-test-fixtures.mjs";
import { executeRunGate } from "../run-gate.mjs";
import { createFakePorts } from "./fake-ports.mjs";
import { createLiveAdapterBundle } from "./factory.mjs";

const VALID_CREDENTIAL = "FAKE_N4_VALID_CREDENTIAL_SENTINEL";
const INVALID_CREDENTIAL = "FAKE_N4_INVALID_CREDENTIAL_SENTINEL";
const SECRET_SENTINELS = Object.freeze([
  VALID_CREDENTIAL,
  INVALID_CREDENTIAL,
]);

test.after(cleanupRunGateFixtures);

function canonicalSnapshot(partyShape, instanceId, rosterOverride) {
  const rosterCount = rosterOverride ?? (partyShape === "1pc" ? 1 : 4);
  const characterCount = partyShape === "1pc" ? 1 : 4;
  return {
    party_sha256: "1".repeat(64),
    character_sha256s: Object.fromEntries(
      Array.from({ length: characterCount }, (_, index) => [
        `character-${index + 1}`,
        String(index + 2).repeat(64),
      ]),
    ),
    encounter_sha256s: {},
    receipts: [],
    revisions: {
      active_character_revision: 1,
      party_revision: 1,
      encounter_revision: 0,
    },
    instance_id: instanceId,
    session_epoch_hash: "8".repeat(64),
    active_character_hash: "9".repeat(64),
    processing_state: "idle",
    event_order_hash: "a".repeat(64),
    mutation_count: 0,
    roster_count: rosterCount,
  };
}

function externalNetworkProof() {
  return {
    client_egress_sha256: "1".repeat(64),
    host_egress_sha256: "2".repeat(64),
    host_lan_cidrs: ["10.0.0.0/8"],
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

function createScenarioPorts(mode) {
  let partyShape = "1pc";
  let instanceId = "not-started";
  let nextPid = 83_600;
  const spawnedPids = [];
  const fake = createFakePorts({
    overrides: {
      HostPort: {
        inspectPath: ({ path }) => ({
          exists: true,
          isDirectory: true,
          isSymlink: false,
          realPath: path,
        }),
        fixtureIdentity: ({ fixtureId }) => ({
          fixtureId,
          seedSha256: FIXTURE_SHA,
        }),
        prepareIsolatedCopy: ({ fixtureId, partyShape: nextPartyShape }) => {
          partyShape = nextPartyShape;
          return {
            fixtureId,
            seedSha256: FIXTURE_SHA,
            sandboxRoot: "tmp/combat_capture",
          };
        },
        spawn: () => {
          nextPid += 1;
          instanceId = `fake-instance-${nextPid}`;
          spawnedPids.push(nextPid);
          return { instanceId, pids: [nextPid] };
        },
        issueInvalidAccess: () => Object.freeze({
          kind: "credential-handle",
          handle: INVALID_CREDENTIAL,
        }),
        issuePlayerAccess: () => Object.freeze({
          kind: "credential-handle",
          handle: VALID_CREDENTIAL,
        }),
        snapshot: () => canonicalSnapshot(partyShape, instanceId),
        inspectTeardown: () => ({
          port_8360_free: mode.teardownUnproven !== true,
          port_8370_free: true,
          port_8357_touched: false,
        }),
      },
      PlayerPort: {
        login: ({ credentialHandle }) => {
          const accepted = credentialHandle.handle === VALID_CREDENTIAL &&
            mode.failLogin !== true;
          return {
            accepted,
            status: accepted ? 200 : 401,
          };
        },
        snapshot: () => canonicalSnapshot(
          partyShape,
          instanceId,
          mode.failFourPc === true && partyShape === "4pc" ? 3 : undefined,
        ),
        exportBundle: () => ({
          exported: true,
          rowCount: 1,
          external_network_proof: externalNetworkProof(),
        }),
      },
      TunnelPort: {
        provePublicUrlUnreachable: () => mode.publicUrlUnproven === true
          ? { unreachable: false, proofSha256: null }
          : { unreachable: true, proofSha256: "6".repeat(64) },
      },
    },
  });
  return { ...fake, spawnedPids };
}

function readJson(path) {
  return JSON.parse(readFileSync(path, "ascii"));
}

function readEvidenceTree(root) {
  const files = [];
  const visit = (path) => {
    const metadata = lstatSync(path);
    assert.equal(metadata.isSymbolicLink(), false, `unexpected symlink: ${path}`);
    if (metadata.isDirectory()) {
      for (const name of readdirSync(path).sort()) visit(join(path, name));
      return;
    }
    assert.equal(metadata.isFile(), true, `unexpected evidence entry: ${path}`);
    files.push({
      path: relative(root, path).replaceAll("\\", "/"),
      text: readFileSync(path, "utf8"),
    });
  };
  visit(root);
  return files;
}

async function runCase(scenario, mode) {
  const fixture = makeFixture({ scenario });
  const fake = createScenarioPorts(mode);
  let factoryInput;
  const output = await executeRunGate({
    root: fixture.evidenceDir,
    pythonPath: fixture.options.python,
    runId: fixture.runId,
    bookingId: fixture.bookingId,
    sourceIdentity: sourceIdentity(),
    manifest: fixture.manifest,
    manifestDigest: fixture.manifestDigest,
    bookingDigest: fixture.manifestDigest,
    preflightDigest: fixture.manifestDigest,
    preflightReportSha256: fixture.reportSha256,
    repositoryRoot: REPOSITORY_ROOT,
    cell: fixture.cell,
    scenario,
    targetUrl: TARGET_URL,
  }, {
    liveAdaptersAuthorization: fixture.bookingId,
    nowUtc: () => "2026-12-06T12:15:00Z",
    adapterFactory: async (input) => {
      factoryInput = input;
      const bundle = await createLiveAdapterBundle(input, {
        authorization: fixture.bookingId,
        ports: fake.ports,
      });
      return {
        ...bundle,
        sensitiveValues: [...SECRET_SENTINELS],
      };
    },
  });

  assert.equal(factoryInput.manifestDigest, fixture.manifestDigest);
  assert.equal(factoryInput.bookingDigest, fixture.manifestDigest);
  assert.equal(factoryInput.preflightDigest, fixture.manifestDigest);
  assert.equal(factoryInput.repositoryRoot, REPOSITORY_ROOT);

  const resultText = JSON.stringify(output);
  for (const sentinel of SECRET_SENTINELS) {
    assert.equal(resultText.includes(sentinel), false);
  }
  const evidence = readEvidenceTree(fixture.evidenceDir);
  assert.ok(evidence.length > 0);
  for (const file of evidence) {
    for (const sentinel of SECRET_SENTINELS) {
      assert.equal(
        `${file.path}\n${file.text}`.includes(sentinel),
        false,
        `fake secret sentinel leaked into ${file.path}`,
      );
    }
  }
  assert.equal(
    fake.calls.some((call) =>
      call.port === "TunnelPort" && call.method === "start"
    ),
    false,
    "scenario tests must not create a real or fake tunnel",
  );
  assert.deepEqual(
    fake.calls
      .filter((call) => call.port === "HostPort" && call.method === "kill")
      .map((call) => call.args[0].pid),
    fake.spawnedPids,
    "shutdown may signal only PIDs returned by the fake spawn port",
  );

  return { fixture, fake, output, evidence };
}

test("run-gate executes 1-PC and 4-PC rows using fake ports only", async (t) => {
  const cases = [
    { scenario: "S1", status: "RECORDED", mode: {}, shapes: ["1pc"] },
    {
      scenario: "S1",
      status: "FAIL",
      mode: { failLogin: true },
      shapes: ["1pc"],
    },
    {
      scenario: "S1",
      status: "BLOCKED",
      mode: { teardownUnproven: true },
      shapes: ["1pc"],
    },
    { scenario: "S3", status: "RECORDED", mode: {}, shapes: ["1pc", "4pc"] },
    {
      scenario: "S3",
      status: "FAIL",
      mode: { failFourPc: true },
      shapes: ["1pc", "4pc"],
    },
    {
      scenario: "S3",
      status: "BLOCKED",
      mode: { publicUrlUnproven: true },
      shapes: ["1pc", "4pc"],
    },
  ];

  for (const scenarioCase of cases) {
    await t.test(
      `${scenarioCase.scenario} ${scenarioCase.status} (${scenarioCase.shapes.join("/")})`,
      async () => {
        const { fixture, fake, output } = await runCase(
          scenarioCase.scenario,
          scenarioCase.mode,
        );
        assert.equal(
          output.row_status,
          scenarioCase.status,
          JSON.stringify(output),
        );
        assert.equal(output.rows_written, scenarioCase.shapes.length);
        assert.equal(output.part_written, true);

        const cellId = `${N4_HOST}__${N4_CLIENT}`;
        const rows = scenarioCase.shapes.map((shape) =>
          readJson(join(
            fixture.evidenceDir,
            "cells",
            cellId,
            scenarioCase.scenario,
            shape,
            "result.json",
          ))
        );
        assert.deepEqual(rows.map((row) => row.party_shape), scenarioCase.shapes);
        assert.equal(fake.calls.some((call) =>
          call.port === "ProviderPort" && call.method !== "identity"
        ), false);

        if (scenarioCase.status === "FAIL" && scenarioCase.scenario === "S1") {
          assert.ok(rows[0].assertions.some((assertion) =>
            assertion.id === "S1-valid-login-accepted" &&
            assertion.verdict === "fail"
          ));
        }
        if (scenarioCase.status === "FAIL" && scenarioCase.scenario === "S3") {
          assert.equal(
            rows[0].assertions.every((assertion) => assertion.verdict === "ok"),
            true,
          );
          assert.ok(rows[1].assertions.some((assertion) =>
            assertion.id === "S3-roster-matches-party" &&
            assertion.verdict === "fail"
          ));
        }

        if (scenarioCase.status === "BLOCKED") {
          const teardown = readJson(join(
            fixture.evidenceDir,
            "run-parts",
            `${cellId}__${scenarioCase.scenario}`,
            "teardown.json",
          ));
          assert.equal(teardown.owned_processes_stopped, true);
          assert.equal(teardown.port_8370_free, true);
          if (scenarioCase.scenario === "S1") {
            assert.equal(teardown.port_8360_free, false);
            assert.equal(teardown.public_url_unreachable, true);
          } else {
            assert.equal(teardown.port_8360_free, true);
            assert.equal(teardown.public_url_unreachable, false);
          }
        }

        if (scenarioCase.scenario === "S1") {
          const loginHandles = fake.calls
            .filter((call) =>
              call.port === "PlayerPort" && call.method === "login"
            )
            .map((call) => call.args[0].credentialHandle.handle)
            .sort();
          assert.deepEqual(
            loginHandles,
            [INVALID_CREDENTIAL, VALID_CREDENTIAL].sort(),
          );
        }
      },
    );
  }
});
