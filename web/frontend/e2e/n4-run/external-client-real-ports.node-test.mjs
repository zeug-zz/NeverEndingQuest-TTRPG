// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import {
  createHash,
  generateKeyPairSync,
} from "node:crypto";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

import { N4RunError } from "./contracts.mjs";
import { canonicalize } from "./agent/canonical-json.mjs";
import { createNodeRealPortsSys } from "./live/real-ports-sys.mjs";
import { N4_REAL_PORTS_FACTORY_TOKEN } from "./live/real-ports-guards.mjs";
import { createRealPorts } from "./live/real-ports.mjs";
import { createRealExternalClientPorts } from "./live/real-external-client.mjs";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../../../../..");
const FIXED_TIME = "2026-12-07T12:00:00Z";
const DIGEST = "a".repeat(64);

function scenarioPlan() {
  return {
    steps: [
      {
        step_id: "s1-login",
        type: "login",
        params: { credential_ref: "valid" },
      },
      {
        step_id: "s1-canary-snapshot",
        type: "canary_scan",
        params: {
          canary_handle_ref: "canary-1",
          scope: "snapshot",
        },
      },
      {
        step_id: "s1-canary-broadcast",
        type: "canary_scan",
        params: {
          canary_handle_ref: "canary-1",
          scope: "broadcast",
        },
      },
      {
        step_id: "s1-disconnect",
        type: "disconnect",
        params: {},
      },
      {
        step_id: "s1-collect",
        type: "collect",
        params: {
          scenario_id: "S1",
          assertion_ids: ["s1-login"],
        },
      },
    ],
    playerPortSteps: {
      login: "s1-login",
      scanSnapshotCanaries: "s1-canary-snapshot",
      collectBroadcasts: "s1-canary-broadcast",
      disconnect: "s1-disconnect",
      exportBundle: "s1-collect",
    },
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
    observed_at_utc: FIXED_TIME,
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

function createHarness({
  partyShape = "1pc",
  locateBundle = async () => "/srv/n4-fake-root/returned",
  verifierResult = {
    exitCode: 0,
    signal: null,
    output: {
      text: "READY_FOR_PRIMARY_REVIEW\n",
      bytes: Buffer.byteLength("READY_FOR_PRIMARY_REVIEW\n"),
      truncated: false,
    },
  },
  bundleIdentity = {},
  artifactIdentity = {},
  readerObservations = null,
  changeChecksumAfterVerify = false,
  tamperObservationArtifact = false,
  plan: planOverride,
  operationIds = [],
  observationResults = {
    "s1-login": { accepted: true, status: 200 },
    "s1-canary-snapshot": {
      sha256: DIGEST,
      count: 0,
      canary_found: false,
    },
    "s1-canary-broadcast": {
      sha256: DIGEST,
      count: 0,
      canary_found: false,
    },
    "s1-disconnect": { disconnected: true },
    "s1-collect": {
      scenario_id: "S1",
      rows_sha256: DIGEST,
      observation_count: 1,
    },
  },
} = {}) {
  const keys = generateKeyPairSync("ed25519");
  const privateKeyPem = keys.privateKey.export({
    format: "pem",
    type: "pkcs8",
  });
  const publicKeyPem = keys.publicKey.export({
    format: "pem",
    type: "spki",
  });
  const presented = [];
  const ledger = [];
  const argvCalls = [];
  const bundleReads = [];
  const bundlePath = "/srv/n4-fake-root/returned";
  let observationArtifactBytes = null;
  let observationRelativePath = null;
  let checksumBytes = null;
  let checksumReadCount = 0;
  let monotonic = 0;
  let randomCall = 0;
  const plan = planOverride ?? scenarioPlan();
  const booking = {
    bookingId: "booking-n4-1",
    runId: "run-n4-1",
    sourceSha: "b".repeat(40),
    manifestSha256: DIGEST,
    manifestPath: "/srv/n4-fake-root/manifest.json",
    secretFile: "/srv/n4-fake-root/private/secret-markers.json",
    bookingDigest: "c".repeat(64),
    preflightDigest: "d".repeat(64),
    bookingNotBeforeUtc: "2026-12-07T11:59:00Z",
    bookingNotAfterUtc: "2026-12-07T12:10:00Z",
    targetUrl: "https://neq-n4.example.org",
    privateReturnChannel: "Private reviewer channel",
    agentKeySha256: "e".repeat(64),
    client: {
      os: "linux",
      os_version: "test-os",
      browser: "chrome",
      browser_version: "test-browser",
    },
    operatorLabel: "external-test-operator",
    seedIdentity: {
      fixture_id: "n4-test-fixture",
      sha256: "f".repeat(64),
    },
    operationIds,
    scenarioPlans: {
      S1: {
        "1pc": plan,
        "4pc": plan,
      },
    },
  };
  const sys = {
    env: {
      PATH: "/usr/bin",
    },
    verifierInterpreter: "/srv/n4-fake-root/bin/python",
    clock: {
      nowUtc: async () => FIXED_TIME,
      monotonic: async () => monotonic,
      sleep: async (seconds) => {
        monotonic += seconds;
      },
    },
    keySource: {
      getPrimarySigningKey: async () => ({
        privateKey: keys.privateKey,
        publicKeyPem,
      }),
    },
    outOfBandPresenter: {
      present: async (packet) => {
        presented.push(packet);
        const script = JSON.parse(Buffer.from(packet.scriptBytes).toString("utf8"));
        const artifact = {
          schema_id: "neq.n4.step-observations.v1",
          cell: script.cell,
          scenario: script.scenarios[0],
          party_shape: script.party_shape,
          observations: script.steps.map((step) => ({
            step_id: step.step_id,
            type: step.type,
            result: observationResults[step.step_id],
          })),
          ...artifactIdentity,
        };
        observationArtifactBytes = Buffer.from(canonicalize(artifact), "ascii");
        const relativePath =
          `artifacts/${script.scenarios[0]}/${script.party_shape}/step-observations.json`;
        observationRelativePath = relativePath;
        const artifactSha256 = createHash("sha256")
          .update(observationArtifactBytes)
          .digest("hex");
        checksumBytes = Buffer.from(
          `${artifactSha256}  ${relativePath}\n`,
          "ascii",
        );
      },
    },
    returnedBundle: {
      locate: async (input) => {
        const located = await locateBundle(input);
        return located === null ? null : bundlePath;
      },
    },
    verifiedBundle: {
      read: async (input) => {
        bundleReads.push(input);
        const { scenario, partyShape: requestedPartyShape } = input;
        const observations = readerObservations ?? plan.steps.map((step) => ({
          step_id: step.step_id,
          type: step.type,
          result: observationResults[step.step_id],
        }));
        return {
          identity: {
          bookingId: booking.bookingId,
          runId: booking.runId,
          sourceSha: booking.sourceSha,
          manifestSha256: booking.manifestSha256,
          bookingDigest: booking.bookingDigest,
          preflightDigest: booking.preflightDigest,
          cell: "linux-arm64__linux-chrome",
          scenario,
          partyShape: requestedPartyShape,
          ...bundleIdentity,
          },
        observations,
        client: booking.client,
        externalNetworkProof: externalNetworkProof(),
        };
      },
    },
    runLedger: {
      recordLaneRequest: async (entry) => {
        ledger.push(entry);
      },
    },
    agentTokenSys: {
      clock: { nowUtc: async () => FIXED_TIME },
      crypto: {
        randomBytes: async (length) => {
          randomCall += 1;
          return Uint8Array.from(
            { length },
            (_, index) => (index + randomCall) % 255,
          );
        },
      },
      fs: {
        writeIssuerLedger: async () => ({
          stored: true,
          ledgerSha256: "9".repeat(64),
        }),
      },
    },
    fs: {
      lstat: async (path) => {
        if (path === bundlePath) {
          return {
            isDirectory: true,
            isFile: false,
            isSymbolicLink: false,
          };
        }
        if (path === `${bundlePath}/SHA256SUMS`) {
          const bytes = checksumReadCount > 1 && changeChecksumAfterVerify
            ? Buffer.from(`${"0".repeat(64)}  changed.json\n`, "ascii")
            : checksumBytes;
          return {
            isDirectory: false,
            isFile: true,
            isSymbolicLink: false,
            size: bytes?.byteLength ?? 0,
          };
        }
        if (observationRelativePath !== null &&
            path === `${bundlePath}/${observationRelativePath}`) {
          return {
            isDirectory: false,
            isFile: true,
            isSymbolicLink: false,
            size: observationArtifactBytes?.byteLength ?? 0,
          };
        }
        return {
          isDirectory: true,
          isFile: false,
          isSymbolicLink: false,
        };
      },
      realpath: async (path) => path,
      readlink: async () => {
        throw new Error("synthetic non-symlink path");
      },
      readFileBounded: async (path) => {
        if (path === `${bundlePath}/SHA256SUMS`) {
          checksumReadCount += 1;
          if (changeChecksumAfterVerify && checksumReadCount > 1) {
            return Buffer.from(`${"0".repeat(64)}  changed.json\n`, "ascii");
          }
          return checksumBytes;
        }
        if (path === `${bundlePath}/${observationRelativePath}`) {
          return tamperObservationArtifact
            ? Buffer.from("tampered", "ascii")
            : observationArtifactBytes;
        }
        throw new Error("unexpected fixture path");
      },
    },
    process: {
      runBounded: async (command, args, options) => {
        argvCalls.push({ command, args, options });
        return verifierResult;
      },
    },
  };
  return {
    booking,
    privateKeyPem,
    sys,
    ports: createRealExternalClientPorts({ sys, booking }),
    presented,
    ledger,
    argvCalls,
    bundleReads,
    plan,
    partyShape,
    get observationArtifactBytes() {
      return observationArtifactBytes === null
        ? null
        : Buffer.from(observationArtifactBytes);
    },
    get checksumBytes() {
      return checksumBytes === null ? null : Buffer.from(checksumBytes);
    },
    get randomCall() {
      return randomCall;
    },
  };
}

function laneRequest(partyShape = "1pc", targetUrl = "https://neq-n4.example.org") {
  return {
    host: "linux-arm64",
    client: "linux-chrome",
    scenario: "S1",
    partyShape,
    targetUrl,
  };
}

function realPortsInput(booking) {
  return {
    bookingId: booking.bookingId,
    runId: booking.runId,
    sourceIdentity: {
      git_sha: booking.sourceSha,
      git_worktree_state: "clean",
      git_worktree_clean: true,
    },
    manifestDigest: booking.manifestSha256,
    bookingDigest: booking.bookingDigest,
    preflightDigest: booking.preflightDigest,
    targetUrl: booking.targetUrl,
    repositoryRoot: ROOT,
    manifest: { model_provider_route: "approved-route" },
  };
}

function externalClientBoundary(harness) {
  const bookingData = {
    manifestPath: harness.booking.manifestPath,
    secretFile: harness.booking.secretFile,
    bookingNotBeforeUtc: harness.booking.bookingNotBeforeUtc,
    bookingNotAfterUtc: harness.booking.bookingNotAfterUtc,
    privateReturnChannel: harness.booking.privateReturnChannel,
    agentKeySha256: harness.booking.agentKeySha256,
    client: harness.booking.client,
    operatorLabel: harness.booking.operatorLabel,
    seedIdentity: harness.booking.seedIdentity,
    operationIds: harness.booking.operationIds,
    scenarioPlans: harness.booking.scenarioPlans,
  };
  return {
    bookingData,
    clock: harness.sys.clock,
    keySource: harness.sys.keySource,
    outOfBandPresenter: harness.sys.outOfBandPresenter,
    returnedBundle: harness.sys.returnedBundle,
    verifiedBundle: harness.sys.verifiedBundle,
    runLedger: harness.sys.runLedger,
    agentTokenSys: harness.sys.agentTokenSys,
    process: harness.sys.process,
    fs: harness.sys.fs,
    env: {
      PATH: harness.sys.env.PATH,
      N4_VERIFIER_PYTHON: `${ROOT}/tools/python`,
    },
  };
}

function realPortsSys(harness, externalClient = undefined) {
  const sys = {
    env: {
      N4_LIVE_ADAPTERS_AUTHORIZED: harness.booking.bookingId,
      N4_REAL_PORTS_ARMED: harness.booking.bookingId,
    },
    runtime: {
      isTestEnvironment: () => false,
      hostLane: () => "linux-arm64",
    },
    clock: harness.sys.clock,
  };
  if (externalClient !== undefined) sys.externalClient = externalClient;
  return sys;
}

async function createWiredRealPorts(harness, externalClient = undefined) {
  return createRealPorts(realPortsInput(harness.booking), {
    sys: realPortsSys(harness, externalClient),
    factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
  });
}

async function assertWiringUnavailable(ports) {
  await assert.rejects(
    ports.ExternalClientHandoffPort.requestLane(laneRequest()),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
  await assert.rejects(
    ports.PlayerPort.login({
      host: "linux-arm64",
      client: "linux-chrome",
      laneId: "unavailable-lane",
      targetUrl: "https://neq-n4.example.org",
      url: "https://neq-n4.example.org",
      credentialHandle: { kind: "credential-handle", handle: "player-1" },
    }),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
}

test("real port wiring leaves both external ports closed without a boundary", async () => {
  const harness = createHarness();
  const ports = await createWiredRealPorts(harness);
  await assertWiringUnavailable(ports);
  assert.equal(harness.presented.length, 0);
  assert.equal(harness.argvCalls.length, 0);
});

test("Node production sys does not supply external-client trust or bundle boundaries", () => {
  const sys = createNodeRealPortsSys();
  for (const name of [
    "externalClient",
    "keySource",
    "outOfBandPresenter",
    "returnedBundle",
    "verifiedBundle",
  ]) {
    assert.equal(Object.hasOwn(sys, name), false, `${name} is not production wired`);
  }
});

test("real port wiring uses only a strict fake boundary and keeps secrets out of outputs", async () => {
  const harness = createHarness();
  const boundary = externalClientBoundary(harness);
  const originalLstat = boundary.fs.lstat.bind(boundary.fs);
  boundary.fs = {
    ...boundary.fs,
    lstat: async (path) => {
      if (path === `${ROOT}/tools/python`) {
        return {
          isDirectory: false,
          isFile: true,
          isSymbolicLink: false,
          mode: 0o100755,
        };
      }
      return originalLstat(path);
    },
    realpath: async (path) => path,
  };
  const input = realPortsInput(harness.booking);
  const ports = await createRealPorts(input, {
    sys: realPortsSys(harness, boundary),
    factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
  });
  const lane = await ports.ExternalClientHandoffPort.requestLane(
    laneRequest(),
  );
  const context = {
    host: "linux-arm64",
    client: "linux-chrome",
    laneId: lane.laneId,
    targetUrl: lane.url,
  };
  const identity = await ports.PlayerPort.identity(context);
  const login = await ports.PlayerPort.login({
    ...context,
    url: lane.url,
    credentialHandle: { kind: "credential-handle", handle: "player-1" },
  });
  const snapshotCanary = await ports.PlayerPort.scanSnapshotCanaries({
    ...context,
    canaryHandle: { kind: "canary-handle", handle: "canary-1" },
  });
  const broadcasts = await ports.PlayerPort.collectBroadcasts({
    ...context,
    canaryHandle: { kind: "canary-handle", handle: "canary-1" },
  });
  const disconnected = await ports.PlayerPort.disconnect(context);
  const script = JSON.parse(
    Buffer.from(harness.presented[0].scriptBytes).toString("utf8"),
  );
  const publicOutput = JSON.stringify({
    lane,
    identity,
    login,
    snapshotCanary,
    broadcasts,
    disconnected,
  });
  const token = harness.presented[0]?.token;
  assert.equal(script.booking_id, input.bookingId);
  assert.equal(script.run_id, input.runId);
  assert.equal(script.source_sha, input.sourceIdentity.git_sha);
  assert.equal(script.manifest_sha256, input.manifestDigest);
  assert.equal(script.target_hostname, new URL(input.targetUrl).hostname);
  assert.equal(typeof token, "string");
  assert.equal(publicOutput.includes(token), false);
  assert.equal(publicOutput.includes(harness.privateKeyPem), false);
  assert.equal(JSON.stringify(harness.ledger).includes(token), false);
  assert.equal(JSON.stringify(harness.argvCalls).includes(token), false);
  assert.equal(JSON.stringify(harness.argvCalls).includes(harness.privateKeyPem), false);
  assert.equal(JSON.stringify(harness.presented[0]).includes(harness.privateKeyPem), false);
  assert.deepEqual(identity, harness.booking.client);
  assert.deepEqual(login, { accepted: true, status: 200 });
  assert.equal(snapshotCanary, false);
  assert.deepEqual(broadcasts, {
    sha256: DIGEST,
    count: 0,
    canary_found: false,
  });
  assert.deepEqual(disconnected, { disconnected: true });
  assert.equal(harness.bundleReads.length, 1);
  const verifierReceipt = harness.bundleReads[0].verifierReceipt;
  assert.equal(verifierReceipt.status, "READY_FOR_PRIMARY_REVIEW");
  assert.equal(
    verifierReceipt.bundle_sha256,
    createHash("sha256").update(harness.checksumBytes).digest("hex"),
  );
  assert.equal(
    verifierReceipt.observation_sha256,
    createHash("sha256")
      .update(harness.observationArtifactBytes)
      .digest("hex"),
  );
  assert.equal(
    harness.bundleReads[0].observationRelativePath,
    "artifacts/S1/1pc/step-observations.json",
  );
  assert.deepEqual(harness.bundleReads[0].expectedIdentity, {
    bookingId: harness.booking.bookingId,
    runId: harness.booking.runId,
    sourceSha: harness.booking.sourceSha,
    manifestSha256: harness.booking.manifestSha256,
    bookingDigest: harness.booking.bookingDigest,
    preflightDigest: harness.booking.preflightDigest,
    cell: "linux-arm64__linux-chrome",
    scenario: "S1",
    partyShape: "1pc",
  });
  assert.deepEqual(
    harness.bundleReads[0].expectedSteps,
    harness.plan.steps.map(({ step_id, type, params }) => ({
      step_id,
      type,
      ...(type === "await_condition"
        ? { condition: params.condition }
        : {}),
      ...(type === "collect"
        ? { scenario_id: params.scenario_id }
        : {}),
    })),
  );
});

test("malformed external-client boundary keeps both real ports fail-closed", async () => {
  const harness = createHarness();
  const malformedBoundaries = [
    {
      ...externalClientBoundary(harness),
      verifiedBundle: {
        read: async () => {
          throw new Error("must not be called");
        },
        unexpected: true,
      },
    },
    {
      ...externalClientBoundary(harness),
      bookingData: {
        ...externalClientBoundary(harness).bookingData,
        manifestPath: null,
      },
    },
  ];
  for (const boundary of malformedBoundaries) {
    const ports = await createWiredRealPorts(harness, boundary);
    await assertWiringUnavailable(ports);
  }
  assert.equal(harness.presented.length, 0);
  assert.equal(harness.argvCalls.length, 0);
});

test("lane request signs the cell script, delivers its token only out of band, and verifies the bundle", async () => {
  const harness = createHarness();
  const result = await harness.ports.ExternalClientHandoffPort.requestLane(
    laneRequest(),
  );

  assert.equal(result.url, harness.booking.targetUrl);
  assert.equal(harness.presented.length, 1);
  assert.equal(harness.presented[0].token.length, 43);
  const script = JSON.parse(
    Buffer.from(harness.presented[0].scriptBytes).toString("utf8"),
  );
  assert.equal(script.booking_id, harness.booking.bookingId);
  assert.equal(script.run_id, harness.booking.runId);
  assert.equal(script.cell, "linux-arm64__linux-chrome");
  assert.equal(script.party_shape, "1pc");
  assert.equal(script.target_hostname, "neq-n4.example.org");
  assert.equal(
    Buffer.from(harness.presented[0].scriptBytes).toString("utf8")
      .includes(harness.presented[0].token),
    false,
  );
  assert.equal(
    Buffer.from(harness.presented[0].claimsBytes).toString("utf8")
      .includes(harness.presented[0].token),
    false,
  );
  assert.equal(harness.ledger.length, 2);
  assert.equal(harness.argvCalls.length, 1);
  const call = harness.argvCalls[0];
  assert.equal(call.command, harness.sys.verifierInterpreter);
  assert.deepEqual(call.args.slice(1, 3), [
    "verify",
    "/srv/n4-fake-root/returned",
  ]);
  assert.equal(call.args.includes(harness.booking.secretFile), true);
  assert.equal(call.options.shell, false);
  assert.deepEqual(Object.keys(call.options.env).sort(), [
    "PATH",
    "PYTHONDONTWRITEBYTECODE",
    "PYTHONPATH",
  ]);
  assert.equal(call.options.env.PYTHONDONTWRITEBYTECODE, "1");

  const publicRecords = JSON.stringify({
    result,
    ledger: harness.ledger,
    argvCalls: harness.argvCalls,
  });
  assert.equal(publicRecords.includes(harness.presented[0].token), false);
  assert.equal(publicRecords.includes(harness.presented[0].claimsBytes.toString()), false);
  assert.equal(publicRecords.includes(harness.presented[0].scriptBytes.toString()), false);
  assert.equal(publicRecords.includes(harness.privateKeyPem), false);
});

test("armed production wiring never reads the test-only interpreter key", async () => {
  const harness = createHarness();
  const boundary = externalClientBoundary(harness);
  const originalLstat = boundary.fs.lstat.bind(boundary.fs);
  boundary.fs = {
    ...boundary.fs,
    lstat: async (path) => {
      if (path === `${ROOT}/tools/python`) {
        return {
          isDirectory: false,
          isFile: true,
          isSymbolicLink: false,
          mode: 0o100755,
        };
      }
      return originalLstat(path);
    },
    realpath: async (path) => path,
  };
  boundary.env = new Proxy(boundary.env, {
    get(target, key, receiver) {
      if (key === "N4_GATE_TEST_PYTHON") {
        throw new Error("test-only interpreter key must not be read");
      }
      return Reflect.get(target, key, receiver);
    },
  });
  const ports = await createWiredRealPorts(harness, boundary);

  await ports.ExternalClientHandoffPort.requestLane(laneRequest());
  assert.equal(harness.argvCalls.length, 1);
  assert.equal(harness.argvCalls[0].command, `${ROOT}/tools/python`);
});

test("wired boundary resolves the default repository venv when no override is set", async () => {
  const harness = createHarness();
  const boundary = externalClientBoundary(harness);
  const defaultInterpreter = `${ROOT}/.venv/bin/python`;
  const linkedInterpreter = `${ROOT}/.venv/bin/python3.13`;
  const defaultTarget = "/opt/fake/python@3.13/bin/python3.13";
  const originalLstat = boundary.fs.lstat.bind(boundary.fs);
  boundary.env = { PATH: boundary.env.PATH };
  boundary.fs = {
    ...boundary.fs,
    lstat: async (path) => {
      if (path === `${ROOT}/.venv/pyvenv.cfg`) {
        return {
          isDirectory: false,
          isFile: true,
          isSymbolicLink: false,
          mode: 0o100644,
        };
      }
      if (path === `${ROOT}/.venv/bin`) {
        return {
          isDirectory: true,
          isFile: false,
          isSymbolicLink: false,
          mode: 0o040755,
        };
      }
      if (path === defaultInterpreter) {
        return {
          isDirectory: false,
          isFile: false,
          isSymbolicLink: true,
          mode: 0o120777,
        };
      }
      if (path === linkedInterpreter) {
        return {
          isDirectory: false,
          isFile: false,
          isSymbolicLink: true,
          mode: 0o120777,
        };
      }
      if (path === defaultTarget) {
        return {
          isDirectory: false,
          isFile: true,
          isSymbolicLink: false,
          mode: 0o100755,
        };
      }
      return originalLstat(path);
    },
    realpath: async (path) => path === defaultInterpreter ||
      path === linkedInterpreter
      ? defaultTarget
      : path,
    readlink: async (path) => {
      if (path === defaultInterpreter) return "python3.13";
      if (path === linkedInterpreter) return defaultTarget;
      throw new Error("synthetic non-symlink path");
    },
  };
  const ports = await createWiredRealPorts(harness, boundary);

  await ports.ExternalClientHandoffPort.requestLane(laneRequest());
  assert.equal(harness.argvCalls[0].command, defaultInterpreter);
});

test("invalid explicit verifier does not fall back to a valid default venv", async () => {
  const harness = createHarness();
  const boundary = externalClientBoundary(harness);
  const originalLstat = boundary.fs.lstat.bind(boundary.fs);
  boundary.env.N4_VERIFIER_PYTHON = `${ROOT}/tools/missing-python`;
  boundary.fs = {
    ...boundary.fs,
    lstat: async (path) => {
      if (path === `${ROOT}/.venv/pyvenv.cfg`) {
        return {
          isDirectory: false,
          isFile: true,
          isSymbolicLink: false,
          mode: 0o100644,
        };
      }
      if (path === `${ROOT}/.venv/bin`) {
        return {
          isDirectory: true,
          isFile: false,
          isSymbolicLink: false,
          mode: 0o040755,
        };
      }
      if (path === `${ROOT}/.venv/bin/python`) {
        return {
          isDirectory: false,
          isFile: false,
          isSymbolicLink: true,
          mode: 0o120777,
        };
      }
      if (path === `${ROOT}/.venv/lib/python`) {
        return {
          isDirectory: false,
          isFile: true,
          isSymbolicLink: false,
          mode: 0o100755,
        };
      }
      return originalLstat(path);
    },
    realpath: async (path) =>
      path === `${ROOT}/.venv/bin/python`
        ? `${ROOT}/.venv/lib/python`
        : path,
  };
  const ports = await createWiredRealPorts(harness, boundary);

  await assertWiringUnavailable(ports);
  assert.equal(harness.presented.length, 0);
  assert.equal(harness.argvCalls.length, 0);
});

test("one-PC and four-PC lane bookings use the requested party shape", async () => {
  for (const partyShape of ["1pc", "4pc"]) {
    const harness = createHarness({ partyShape });
    await harness.ports.ExternalClientHandoffPort.requestLane(
      laneRequest(partyShape),
    );
    assert.equal(harness.ledger[0].partyShape, partyShape);
    assert.equal(harness.argvCalls[0].args.includes("linux-arm64__linux-chrome"), true);
  }
});

test("target hostname mismatch is refused before issuing a key or token", async () => {
  const harness = createHarness();
  await assert.rejects(
    harness.ports.ExternalClientHandoffPort.requestLane(
      laneRequest("1pc", "https://other.example.org"),
    ),
    (error) => error instanceof N4RunError &&
      error.code === "tunnel_target_mismatch",
  );
  assert.equal(harness.presented.length, 0);
  assert.equal(harness.ledger.length, 0);
  assert.equal(harness.argvCalls.length, 0);
});

test("Windows client lanes remain blocked without a workaround", async () => {
  const harness = createHarness();
  await assert.rejects(
    harness.ports.ExternalClientHandoffPort.requestLane({
      ...laneRequest(),
      client: "windows-chrome",
    }),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
  assert.equal(harness.presented.length, 0);
  assert.equal(harness.ledger.length, 0);
  assert.equal(harness.argvCalls.length, 0);
});

test("out-of-band presenter failures never echo the one-time token", async () => {
  const harness = createHarness();
  let suppliedToken = "";
  harness.sys.outOfBandPresenter.present = async ({ token }) => {
    suppliedToken = token;
    throw new Error(`presenter refused ${token}`);
  };
  await assert.rejects(
    harness.ports.ExternalClientHandoffPort.requestLane(laneRequest()),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable" &&
      error.message === "external_client_agent_unavailable" &&
      !error.message.includes(suppliedToken),
  );
  assert.equal(suppliedToken.length, 43);
  assert.equal(harness.ledger.length, 1);
  assert.equal(JSON.stringify(harness.ledger).includes(suppliedToken), false);
  assert.equal(harness.argvCalls.length, 0);
});

test("bundle wait times out on the injected monotonic clock without spawning the verifier", async () => {
  const harness = createHarness({
    locateBundle: async () => null,
  });
  await assert.rejects(
    harness.ports.ExternalClientHandoffPort.requestLane(laneRequest()),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
  assert.equal(harness.argvCalls.length, 0);
  assert.equal(harness.ledger.length, 1);
});

test("Python verifier refusal codes remain closed and no bundle is read", async () => {
  for (const code of [
    "bundle_unbound",
    "bundle_expired",
    "bundle_replayed",
    "unbound",
    "expired",
    "replayed",
    "bundle_tampered",
    "bundle_scan_empty",
    "bundle_scan_failed",
  ]) {
    let bundleRead = false;
    const harness = createHarness({
      verifierResult: {
        exitCode: 1,
        signal: null,
        output: {
          text: `BLOCKED\n${code}\n`,
          bytes: Buffer.byteLength(`BLOCKED\n${code}\n`),
          truncated: false,
        },
      },
    });
    harness.sys.verifiedBundle.read = async () => {
      bundleRead = true;
      return {};
    };
    await assert.rejects(
      harness.ports.ExternalClientHandoffPort.requestLane(laneRequest()),
      (error) => error instanceof N4RunError &&
        error.code === "external_client_agent_unavailable",
    );
    assert.equal(bundleRead, false);
  }
});

test("the verifier accepts only the Python CLI verdict-line format", async () => {
  const harness = createHarness({
    verifierResult: {
      exitCode: 0,
      signal: null,
      output: {
        text: JSON.stringify({
          status: "READY_FOR_PRIMARY_REVIEW",
          reasons: [],
          bundle_sha256: DIGEST,
        }),
        bytes: Buffer.byteLength(JSON.stringify({
          status: "READY_FOR_PRIMARY_REVIEW",
          reasons: [],
          bundle_sha256: DIGEST,
        })),
        truncated: false,
      },
    },
  });
  await assert.rejects(
    harness.ports.ExternalClientHandoffPort.requestLane(laneRequest()),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
  assert.equal(harness.bundleReads.length, 0);
});

test("bundle identity mismatch and missing signed step results fail closed", async () => {
  const mismatches = [
    { cell: "macos-arm64__linux-chrome" },
    { bookingId: "other-booking" },
    { runId: "other-run" },
    { sourceSha: "1".repeat(40) },
    { manifestSha256: "2".repeat(64) },
    { bookingDigest: "3".repeat(64) },
    { preflightDigest: "4".repeat(64) },
    { scenario: "S2" },
    { partyShape: "4pc" },
  ];
  for (const bundleIdentity of mismatches) {
    const wrongBundle = createHarness({ bundleIdentity });
    await assert.rejects(
      wrongBundle.ports.ExternalClientHandoffPort.requestLane(laneRequest()),
      (error) => error instanceof N4RunError &&
        error.code === "external_client_agent_unavailable",
    );
  }

  const missingObservation = createHarness({
    observationResults: {
      "s1-canary-snapshot": {
        sha256: DIGEST,
        count: 0,
        canary_found: false,
      },
      "s1-canary-broadcast": {
        sha256: DIGEST,
        count: 0,
        canary_found: false,
      },
      "s1-disconnect": { disconnected: true },
      "s1-collect": {
        scenario_id: "S1",
        rows_sha256: DIGEST,
        observation_count: 4,
      },
    },
  });
  await assert.rejects(
    missingObservation.ports.ExternalClientHandoffPort.requestLane(
      laneRequest(),
    ),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
  assert.equal(missingObservation.bundleReads.length, 0);
});

test("typed observations require stable checksums, exact row identity, and a matching reader projection", async () => {
  for (const options of [
    { changeChecksumAfterVerify: true },
    { tamperObservationArtifact: true },
    { artifactIdentity: { scenario: "S2" } },
  ]) {
    const harness = createHarness(options);
    await assert.rejects(
      harness.ports.ExternalClientHandoffPort.requestLane(laneRequest()),
      (error) => error instanceof N4RunError &&
        error.code === "external_client_agent_unavailable",
    );
    assert.equal(harness.bundleReads.length, 0);
  }

  const harness = createHarness({
    readerObservations: [
      {
        step_id: "s1-login",
        type: "login",
        result: { accepted: false, status: 401 },
      },
      ...scenarioPlan().steps.slice(1).map((step) => ({
        step_id: step.step_id,
        type: step.type,
        result: {
          "s1-canary-snapshot": {
            sha256: DIGEST,
            count: 0,
            canary_found: false,
          },
          "s1-canary-broadcast": {
            sha256: DIGEST,
            count: 0,
            canary_found: false,
          },
          "s1-disconnect": { disconnected: true },
          "s1-collect": {
            scenario_id: "S1",
            rows_sha256: DIGEST,
            observation_count: 1,
          },
        }[step.step_id],
      })),
    ],
  });
  await assert.rejects(
    harness.ports.ExternalClientHandoffPort.requestLane(laneRequest()),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
  assert.equal(harness.bundleReads.length, 1);
});

test("narrow D19 observations do not satisfy broader PlayerPort result contracts", async () => {
  const cases = [
    {
      method: "snapshot",
      step: {
        step_id: "s1-snapshot",
        type: "snapshot",
        params: {},
      },
      result: {
        snapshot_sha256: DIGEST,
        event_cursor: 1,
        revision: 1,
        processing_state: "idle",
        roster_count: 1,
      },
      context: {},
    },
    {
      method: "selectPc",
      step: {
        step_id: "s1-select",
        type: "select_pc",
        params: { character_key: "pc-1" },
      },
      result: { active_character_hash: DIGEST, revision: 1 },
      context: { characterKey: "pc-1" },
    },
    {
      method: "submit",
      step: {
        step_id: "s1-submit",
        type: "submit",
        params: { action: "Take cover.", request_id: "request-1" },
      },
      result: {
        request_id: "request-1",
        status: "accepted",
        accepted: true,
        mutation_count: 1,
      },
      context: { action: "Take cover.", requestId: "request-1" },
    },
    {
      method: "reconnect",
      step: {
        step_id: "s1-reconnect",
        type: "reconnect",
        params: { max_attempts: 2, backoff_ms: 100 },
      },
      result: {
        outcome: "connected",
        event_cursor: 1,
        snapshot_sha256: DIGEST,
      },
      context: {},
    },
    {
      method: "probeHostOnlySurface",
      step: {
        step_id: "s1-host-probe",
        type: "host_surface_probe",
        params: { operation_ids: ["http:/api/n4/host/snapshot"] },
      },
      result: { denied_count: 1, probe_sha256: DIGEST },
      context: { operation: "http:/api/n4/host/snapshot" },
      operationIds: ["http:/api/n4/host/snapshot"],
    },
  ];
  for (const item of cases) {
    const collect = {
      step_id: "s1-collect",
      type: "collect",
      params: { scenario_id: "S1", assertion_ids: ["s1-check"] },
    };
    const plan = {
      steps: [item.step, collect],
      playerPortSteps: { [item.method]: item.step.step_id },
    };
    const harness = createHarness({
      plan,
      operationIds: item.operationIds ?? [],
      observationResults: {
        [item.step.step_id]: item.result,
        [collect.step_id]: {
          scenario_id: "S1",
          rows_sha256: DIGEST,
          observation_count: 1,
        },
      },
    });
    const lane = await harness.ports.ExternalClientHandoffPort.requestLane(
      laneRequest(),
    );
    await assert.rejects(
      harness.ports.PlayerPort[item.method]({
        host: "linux-arm64",
        client: "linux-chrome",
        laneId: lane.laneId,
        targetUrl: lane.url,
        ...item.context,
      }),
      (error) => error instanceof N4RunError &&
        error.code === "external_client_agent_unavailable",
    );
  }
});

test("PlayerPort only serves results associated with the verified lane", async () => {
  const harness = createHarness();
  const lane = await harness.ports.ExternalClientHandoffPort.requestLane(
    laneRequest(),
  );
  assert.deepEqual(
    await harness.ports.PlayerPort.identity({
      host: "linux-arm64",
      client: "linux-chrome",
      laneId: lane.laneId,
      targetUrl: lane.url,
    }),
    harness.booking.client,
  );
  assert.deepEqual(
    await harness.ports.PlayerPort.login({
      host: "linux-arm64",
      client: "linux-chrome",
      laneId: lane.laneId,
      targetUrl: lane.url,
      url: lane.url,
      credentialHandle: { kind: "credential-handle", handle: "player-1" },
    }),
    { accepted: true, status: 200 },
  );
  await assert.rejects(
    harness.ports.PlayerPort.login({
      host: "macos-arm64",
      client: "linux-chrome",
      laneId: lane.laneId,
      targetUrl: lane.url,
      url: lane.url,
      credentialHandle: { kind: "credential-handle", handle: "player-1" },
    }),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
  await assert.rejects(
    harness.ports.PlayerPort.snapshot({
      host: "linux-arm64",
      client: "linux-chrome",
      laneId: "unverified-lane",
      targetUrl: lane.url,
    }),
    (error) => error instanceof N4RunError &&
      error.code === "external_client_agent_unavailable",
  );
});

test("the implementation declares no direct network or process client", async () => {
  const source = await readFile(
    new URL("./live/real-external-client.mjs", import.meta.url),
    "utf8",
  );
  const forbiddenModules = [
    "http",
    "https",
    "net",
    "tls",
    ["child", "process"].join("_"),
  ];
  const forbiddenImport = new RegExp(
    `from\\s+["']node:(?:${forbiddenModules.join("|")})["']`,
  );
  assert.equal(forbiddenImport.test(source), false);
  assert.equal(/\b(?:exec|eval)\s*\(/.test(source), false);
  assert.equal(/\bnew\s+Function\b|\bcompile\s*\(/.test(source), false);
  assert.equal(/\b(?:hostname|host)\.(?:includes|indexOf|endsWith|startsWith)\s*\(/.test(source), false);
  assert.equal(source.includes("spawn("), false);
  assert.equal(source.includes("fetch("), false);
});

test("an unverified PlayerPort refuses every method", async () => {
  const ports = createRealExternalClientPorts({});
  for (const method of [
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
  ]) {
    await assert.rejects(
      ports.PlayerPort[method]({ laneId: "unverified-lane" }),
      (error) => error instanceof N4RunError &&
        error.code === "external_client_agent_unavailable",
    );
  }
});
