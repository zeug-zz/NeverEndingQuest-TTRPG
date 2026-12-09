// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { builtinModules } from "node:module";
import { createHash } from "node:crypto";
import { EventEmitter } from "node:events";
import {
  constants as fsConstants,
  readFileSync,
} from "node:fs";
import { dirname, resolve } from "node:path";
import { win32 as winPath } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  createOperatorAgentBoundary,
  renderPrivateLedgerSelfCheck,
  runPrivateLedgerSelfCheck,
  runOperatorAgentMain,
} from "./agent/agent-main.mjs";
import { APPROVED_AGENT_FILE_DIGESTS } from "./agent/agent-integrity.mjs";
import { createPinnedPlayerClient } from "./agent/real/player-client.mjs";
import { writeOperatorClientBundleNode } from "./agent/real/bundle-writer.mjs";
import {
  makeSignedFixture,
  SCRIPT_START,
} from "./agent/external-client-test-support.mjs";

const TEST_DIRECTORY = dirname(fileURLToPath(import.meta.url));
const N4_RUN_ROOT = TEST_DIRECTORY;
const AGENT_ROOT = resolve(TEST_DIRECTORY, "agent");
const TRUST_PIN = "9".repeat(64);
const PLAYER_SECRET = "separate-player-secret";
const APPROVED_AGENT_BYTES = new Map(
  Object.keys(APPROVED_AGENT_FILE_DIGESTS).map((path) => [
    path,
    readFileSync(resolve(N4_RUN_ROOT, path)),
  ]),
);

function makePromptIo() {
  class FakeInput extends EventEmitter {
    constructor() {
      super();
      this.isTTY = true;
    }
  }
  return {
    input: new FakeInput(),
    output: {
      isTTY: true,
      writes: [],
      write(value) {
        this.writes.push(value);
        return true;
      },
    },
  };
}

function scriptStepsByScenario(script) {
  const byScenario = new Map();
  let current = [];
  for (const step of script.steps) {
    current.push(step);
    if (step.type === "collect") {
      byScenario.set(step.params.scenario_id, current);
      current = [];
    }
  }
  assert.equal(current.length, 0);
  return byScenario;
}

function bundleRow(fixture, scenario = "S1") {
  const steps = scriptStepsByScenario(fixture.script).get(scenario);
  assert.ok(steps);
  const collect = steps.find((step) => step.type === "collect");
  return {
    scenario,
    party_shape: "1pc",
    result: {
      cell: fixture.script.cell,
      scenario,
      party_shape: "1pc",
      seed_identity: fixture.claimsEnvelope.claims.seed_identity,
      client: fixture.claimsEnvelope.claims.client,
      external_network_proof: {
        client_egress_sha256: "1".repeat(64),
        host_egress_sha256: "2".repeat(64),
      },
      assertions: collect.params.assertion_ids.map((id) => ({
        id,
        expected: "declared assertion",
        observed: "synthetic observation",
        verdict: "ok",
      })),
    },
    observations: steps.map((step) => {
      const results = {
        login: { accepted: true, status: 200 },
        snapshot: {
          snapshot_sha256: "3".repeat(64),
          event_cursor: 1,
          revision: 1,
          processing_state: "idle",
          roster_count: 1,
        },
        collect: {
          scenario_id: step.params.scenario_id,
          rows_sha256: "5".repeat(64),
          observation_count: fixture.script.steps.indexOf(step),
        },
      };
      return {
        step_id: step.step_id,
        type: step.type,
        result: results[step.type],
      };
    }),
  };
}

function fakeDependencies(fixture, calls, overrides = {}) {
  const client = {
    async login(input) {
      calls.client.push(["login", input.targetUrl]);
      return { accepted: true, status: 200 };
    },
    async snapshot(input) {
      calls.client.push(["snapshot", input.targetUrl]);
      return {
        snapshot_sha256: "3".repeat(64),
        event_cursor: 1,
        revision: 1,
        processing_state: "idle",
        roster_count: 1,
      };
    },
  };
  const rows = fixture.script.scenarios.map((scenario) =>
    bundleRow(fixture, scenario)
  );
  const nowMs = Date.parse(SCRIPT_START);
  return {
    agentFileReader: async (path) => {
      calls.agentFiles.push(path);
      const bytes = APPROVED_AGENT_BYTES.get(path);
      if (!bytes) throw new TypeError("unexpected_fake_agent_file");
      return bytes;
    },
    env: {},
    trustedPublicKeySha256: fixture.trustedPublicKeySha256,
    promptIo: makePromptIo(),
    readFile: async (path, role) => {
      calls.readFile.push([path, role]);
      if (path === "signed-script.json") return fixture.scriptBytes;
      if (path === "signed-claims.json") return fixture.claimsBytes;
      throw new TypeError("unexpected_fake_input");
    },
    readToken: async () => {
      calls.promptToken += 1;
      return fixture.token;
    },
    readCredential: async ({ reference }) => {
      calls.credentials.push(reference);
      return Object.freeze({
        kind: "credential-handle",
        handle: PLAYER_SECRET,
      });
    },
    replayLedger: {
      async consumeReplayLedger(input) {
        calls.ledger.push(input);
        return {
          consumed: true,
          uses: 1,
          consumedAt: input.consumedAt,
          ledgerSha256: "4".repeat(64),
        };
      },
    },
    fsModule: {
      async lstat() {
        calls.realFilesystem += 1;
        throw new Error("real_filesystem_forbidden");
      },
      async open() {
        calls.realFilesystem += 1;
        throw new Error("real_filesystem_forbidden");
      },
    },
    platform: "darwin",
    uid: 501,
    now: () => nowMs,
    monotonic: async () => 1,
    sleep: async () => {},
    resolver: async () => {
      calls.dns += 1;
      throw new Error("real_dns_forbidden");
    },
    requestFactory: () => {
      calls.network += 1;
      throw new Error("real_network_forbidden");
    },
    laneIdentity: async () => fixture.claimsEnvelope.claims.client,
    clientFactory: ({ targetUrl }) => {
      calls.clientFactory += 1;
      assert.equal(targetUrl, fixture.targetUrl);
      return client;
    },
    localCollector: {
      async collect(input) {
        calls.collect.push(input.scenario_id);
        return {
          scenario_id: input.scenario_id,
          rows_sha256: "5".repeat(64),
          observation_count: Object.keys(input.observations).length,
        };
      },
    },
    readBundleRows: async ({ authorization, runResult }) => {
      calls.rows += 1;
      assert.equal(runResult.status, "READY_FOR_PRIMARY_REVIEW");
      assert.equal(
        Object.hasOwn(authorization.claims, "token_sha256"),
        false,
      );
      return rows.map(({ observations: _observations, ...row }) => row);
    },
    writeBundle: async ({ segments, outputDirectory }) => {
      calls.bundle += 1;
      calls.bundleInput = { segments, outputDirectory };
      assert.equal(outputDirectory, "private-output");
      assert.equal(segments.length, 1);
      assert.equal(
        JSON.stringify(segments).includes(fixture.token),
        false,
      );
      assert.equal(
        JSON.stringify(segments).includes(PLAYER_SECRET),
        false,
      );
      return {
        status: "READY_FOR_PRIMARY_REVIEW",
        bundle_sha256: "6".repeat(64),
        row_count: rows.length,
      };
    },
    sideEffects: {
      listener: 0,
      browser: 0,
      provider: 0,
      tunnel: 0,
      hostControl: 0,
    },
    ...overrides,
  };
}

function makeVirtualWindowsBundleFs({ siblingNames = [] } = {}) {
  const events = [];
  const entries = new Map([
    ["C:\\Data", { kind: "directory", data: Buffer.alloc(0) }],
    ...siblingNames.map((name) => [
      winPath.join("C:\\Data", name),
      { kind: "directory", data: Buffer.alloc(0) },
    ]),
  ]);
  const descriptors = new Map();
  let nextDescriptor = 1;
  const stats = (entry) => ({
    size: entry.data.length,
    attributes: 0,
    uid: 1,
    mode: entry.kind === "directory" ? 0o40700 : 0o100600,
    isDirectory: () => entry.kind === "directory",
    isFile: () => entry.kind === "file",
    isSymbolicLink: () => false,
  });
  const fsModule = {
    mkdirSync(path) {
      events.push(["mkdir", path]);
      if (entries.has(path)) {
        const error = new Error("exists");
        error.code = "EEXIST";
        throw error;
      }
      if (!entries.has(winPath.dirname(path))) throw new Error("missing-parent");
      entries.set(path, { kind: "directory", data: Buffer.alloc(0) });
    },
    lstatSync(path) {
      events.push(["lstat", path]);
      const entry = entries.get(path);
      if (!entry) throw new Error("missing-path");
      return stats(entry);
    },
    readdirSync(directory, options = {}) {
      events.push(["readdir", directory]);
      const children = [...entries.keys()]
        .filter((path) => path !== directory &&
          winPath.dirname(path).toLowerCase() === directory.toLowerCase())
        .map((path) => winPath.basename(path));
      const names = directory === "C:\\Data"
        ? [...new Set([...children, ...siblingNames])]
        : children;
      return options.withFileTypes
        ? names.map((name) => ({ name }))
        : names;
    },
    openSync(path, flags) {
      events.push(["open", path]);
      if ((flags & fsConstants.O_EXCL) !== 0 && entries.has(path)) {
        const error = new Error("exists");
        error.code = "EEXIST";
        throw error;
      }
      const entry = { kind: "file", data: Buffer.alloc(0) };
      entries.set(path, entry);
      const descriptor = nextDescriptor++;
      descriptors.set(descriptor, { path, entry });
      return descriptor;
    },
    writeFileSync(descriptor, bytes) {
      const file = descriptors.get(descriptor);
      if (!file) throw new Error("bad-descriptor");
      events.push(["write", file.path]);
      file.entry.data = Buffer.from(bytes);
    },
    closeSync(descriptor) {
      descriptors.delete(descriptor);
    },
    readFileSync(path) {
      const entry = entries.get(path);
      if (!entry || entry.kind !== "file") throw new Error("bad-read");
      return Buffer.from(entry.data);
    },
    rmSync(path) {
      events.push(["rm", path]);
      entries.delete(path);
    },
  };
  return { events, fsModule };
}

test("agent main wires signed authorization, replay, player, collection, and bundle through injected fakes", async () => {
  const fixture = await makeSignedFixture({ nowUtc: SCRIPT_START });
  const calls = {
    agentFiles: [],
    readFile: [],
    promptToken: 0,
    credentials: [],
    ledger: [],
    realFilesystem: 0,
    dns: 0,
    network: 0,
    clientFactory: 0,
    client: [],
    collect: [],
    rows: 0,
    bundle: 0,
  };
  const dependencies = fakeDependencies(fixture, calls);
  const result = await runOperatorAgentMain({
    argv: [
      "--script", "signed-script.json",
      "--claims", "signed-claims.json",
      "--bundle-out", "private-output",
    ],
    dependencies,
  });
  assert.deepEqual(result, {
    status: "READY_FOR_PRIMARY_REVIEW",
    booking_id: fixture.script.booking_id,
    run_id: fixture.script.run_id,
    cell: fixture.script.cell,
    script_sha256: fixture.script.script_sha256,
    bundle_sha256: "6".repeat(64),
    row_count: 1,
  });
  assert.deepEqual(calls.readFile.sort(([left], [right]) =>
    left < right ? -1 : left > right ? 1 : 0
  ), [
    ["signed-claims.json", "claims"],
    ["signed-script.json", "script"],
  ]);
  assert.deepEqual(
    calls.agentFiles,
    Object.keys(APPROVED_AGENT_FILE_DIGESTS).sort(),
  );
  assert.equal(calls.promptToken, 1);
  assert.deepEqual(calls.credentials, ["valid"]);
  assert.equal(calls.ledger.length, 1);
  assert.equal(calls.clientFactory, 1);
  assert.deepEqual(calls.client.map(([method]) => method), [
    "login",
    "snapshot",
  ]);
  assert.deepEqual(calls.collect, ["S1"]);
  assert.equal(calls.rows, 1);
  assert.equal(calls.bundle, 1);
  assert.deepEqual(calls.bundleInput?.segments?.[0]?.rows?.[0]?.observations,
    bundleRow(fixture).observations);
  assert.equal(calls.realFilesystem, 0);
  assert.equal(calls.dns, 0);
  assert.equal(calls.network, 0);
  assert.deepEqual(dependencies.sideEffects, {
    listener: 0,
    browser: 0,
    provider: 0,
    tunnel: 0,
    hostControl: 0,
  });
});

test("Windows returned bundle verifies a new root before bytes and its full tree after writes", async () => {
  const fixture = await makeSignedFixture({
    nowUtc: SCRIPT_START,
    scriptOverrides: {
      scenarios: ["S1", "S2"],
      steps: [
        {
          step_id: "login-valid",
          type: "login",
          params: { credential_ref: "valid" },
        },
        {
          step_id: "snapshot-start",
          type: "snapshot",
          params: {},
        },
        {
          step_id: "collect-s1",
          type: "collect",
          params: {
            scenario_id: "S1",
            assertion_ids: ["s1-login"],
          },
        },
        {
          step_id: "login-valid-s2",
          type: "login",
          params: { credential_ref: "valid" },
        },
        {
          step_id: "snapshot-s2",
          type: "snapshot",
          params: {},
        },
        {
          step_id: "collect-s2",
          type: "collect",
          params: {
            scenario_id: "S2",
            assertion_ids: ["s2-login"],
          },
        },
      ],
    },
  });
  const calls = {
    agentFiles: [],
    readFile: [],
    promptToken: 0,
    credentials: [],
    ledger: [],
    realFilesystem: 0,
    dns: 0,
    network: 0,
    clientFactory: 0,
    client: [],
    collect: [],
    rows: 0,
    bundle: 0,
  };
  let segments;
  const fakeAcl = {
    async checkParent() {},
    async protectDirectory() {},
    async verifyDirectory() {},
    async verifyTree() {},
  };
  const dependencies = fakeDependencies(fixture, calls, {
    platform: "win32",
    privateAcl: fakeAcl,
    writeBundle: async ({ segments: supplied }) => {
      segments = supplied;
      return {
        status: "READY_FOR_PRIMARY_REVIEW",
        bundle_sha256: "7".repeat(64),
        row_count: supplied[0].rows.length,
      };
    },
  });
  const mainResult = await runOperatorAgentMain({
    argv: [
      "--script", "signed-script.json",
      "--claims", "signed-claims.json",
      "--bundle-out", "C:\\Data\\bundle",
    ],
    dependencies,
  });
  assert.equal(mainResult.status, "READY_FOR_PRIMARY_REVIEW");
  assert.ok(Array.isArray(segments));

  const virtual = makeVirtualWindowsBundleFs();
  const events = virtual.events;
  const acl = {
    async checkParent(path) {
      events.push(["check-parent", path]);
    },
    async protectDirectory(path) {
      events.push(["protect-directory", path]);
    },
    async verifyDirectory(path) {
      events.push(["verify-directory", path]);
    },
    async verifyTree(path) {
      events.push(["verify-tree", path]);
    },
  };
  const result = await writeOperatorClientBundleNode({
    segments,
    outputDirectory: "C:\\Data\\bundle",
    privateAcl: acl,
    platform: "win32",
    fsModule: virtual.fsModule,
    pathModule: winPath,
  });
  assert.equal(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.equal(result.row_count, 2);
  const observationPath =
    "C:\\Data\\bundle\\artifacts\\S1\\1pc\\step-observations.json";
  const observationBytes = virtual.fsModule.readFileSync(observationPath);
  const checksumLines = virtual.fsModule.readFileSync(
    "C:\\Data\\bundle\\SHA256SUMS",
  ).toString("ascii").trimEnd().split("\n");
  assert.equal(
    checksumLines.includes(
      `${createHash("sha256").update(observationBytes).digest("hex")}  artifacts/S1/1pc/step-observations.json`,
    ),
    true,
  );
  assert.equal(observationBytes.includes(PLAYER_SECRET), false);
  assert.equal(
    JSON.parse(observationBytes.toString("ascii")).schema_id,
    "neq.n4.step-observations.v1",
  );
  const secondObservationPath =
    "C:\\Data\\bundle\\artifacts\\S2\\1pc\\step-observations.json";
  const secondObservationBytes =
    virtual.fsModule.readFileSync(secondObservationPath);
  assert.equal(
    checksumLines.includes(
      `${createHash("sha256").update(secondObservationBytes).digest("hex")}  artifacts/S2/1pc/step-observations.json`,
    ),
    true,
  );
  assert.deepEqual(
    JSON.parse(secondObservationBytes.toString("ascii")).observations.map(
      (observation) => observation.step_id,
    ),
    ["login-valid-s2", "snapshot-s2", "collect-s2"],
  );
  const firstWrite = events.findIndex(([kind]) => kind === "write");
  const rootVerify = events.findIndex(([kind]) => kind === "verify-directory");
  const treeVerify = events.findIndex(([kind]) => kind === "verify-tree");
  const lastWrite = events.findLastIndex(([kind]) => kind === "write");
  assert.ok(rootVerify >= 0 && rootVerify < firstWrite);
  assert.ok(treeVerify > lastWrite);
  assert.equal(events.some(([kind]) => kind === "rm"), false);

  const verifyFailureFs = makeVirtualWindowsBundleFs();
  const verifyFailureAcl = {
    async checkParent() {},
    async protectDirectory() {},
    async verifyDirectory() {
      const error = new TypeError("windows_private_acl_verification_failed");
      error.code = "windows_private_acl_verification_failed";
      throw error;
    },
    async verifyTree() {
      throw new Error("unexpected-tree-verify");
    },
  };
  await assert.rejects(
    writeOperatorClientBundleNode({
      segments,
      outputDirectory: "C:\\Data\\bundle",
      privateAcl: verifyFailureAcl,
      platform: "win32",
      fsModule: verifyFailureFs.fsModule,
      pathModule: winPath,
    }),
    /windows_private_bundle_unavailable/,
  );
  assert.equal(
    verifyFailureFs.events.some(([kind]) => kind === "write"),
    false,
  );
  assert.equal(
    verifyFailureFs.events.some(([kind]) => kind === "rm"),
    false,
  );

  const unsafeParentFs = makeVirtualWindowsBundleFs();
  await assert.rejects(
    writeOperatorClientBundleNode({
      segments,
      outputDirectory: "C:\\Data\\bundle",
      privateAcl: {
        async checkParent() {
          const error = new TypeError("windows_private_acl_parent_unsafe");
          error.code = "windows_private_acl_parent_unsafe";
          throw error;
        },
        async protectDirectory() {},
        async verifyDirectory() {},
        async verifyTree() {},
      },
      platform: "win32",
      fsModule: unsafeParentFs.fsModule,
      pathModule: winPath,
    }),
    /windows_private_bundle_unavailable/,
  );
  assert.equal(
    unsafeParentFs.events.some(([kind]) => kind === "mkdir"),
    false,
  );
  assert.equal(
    unsafeParentFs.events.some(([kind]) => kind === "write"),
    false,
  );

  const collisionFs = makeVirtualWindowsBundleFs({ siblingNames: ["Bundle"] });
  await assert.rejects(
    writeOperatorClientBundleNode({
      segments,
      outputDirectory: "C:\\Data\\bundle",
      privateAcl: acl,
      platform: "win32",
      fsModule: collisionFs.fsModule,
      pathModule: winPath,
    }),
    /windows_private_bundle_unavailable/,
  );
  assert.equal(collisionFs.events.some(([kind]) => kind === "mkdir"), false);
  assert.equal(collisionFs.events.some(([kind]) => kind === "write"), false);
});

test("invalid one-time token is refused before replay consumption or network", async () => {
  const fixture = await makeSignedFixture();
  fixture.token = "R".repeat(43);
  const calls = {
    agentFiles: [],
    readFile: [],
    promptToken: 0,
    credentials: [],
    ledger: [],
    realFilesystem: 0,
    dns: 0,
    network: 0,
    clientFactory: 0,
    client: [],
    collect: [],
    rows: 0,
    bundle: 0,
  };
  const result = await runOperatorAgentMain({
    argv: [
      "--script", "signed-script.json",
      "--claims", "signed-claims.json",
      "--bundle-out", "private-output",
    ],
    dependencies: fakeDependencies(fixture, calls),
  });
  assert.deepEqual(result, {
    status: "BLOCKED",
    reason: "agent_token_invalid",
  });
  assert.equal(calls.promptToken, 1);
  assert.equal(calls.ledger.length, 0);
  assert.equal(calls.clientFactory, 0);
  assert.equal(calls.dns, 0);
  assert.equal(calls.network, 0);
  assert.equal(calls.bundle, 0);
});

test("launcher verifies all approved files before prompt, token consumption, or network", async () => {
  const fixture = await makeSignedFixture();
  const calls = {
    agentFiles: [],
    readFile: [],
    promptToken: 0,
    credentials: [],
    ledger: [],
    realFilesystem: 0,
    dns: 0,
    network: 0,
    clientFactory: 0,
    client: [],
    collect: [],
    rows: 0,
    bundle: 0,
  };
  const dependencies = fakeDependencies(fixture, calls);
  dependencies.agentFileReader = async (path) => {
    calls.agentFiles.push(path);
    const approved = APPROVED_AGENT_BYTES.get(path);
    if (!approved) throw new TypeError("unexpected_fake_agent_file");
    return path === "agent/agent-main.mjs"
      ? Buffer.concat([approved, Buffer.from("\n// tampered")])
      : approved;
  };
  const result = await runOperatorAgentMain({
    argv: [
      "--script", "signed-script.json",
      "--claims", "signed-claims.json",
      "--bundle-out", "private-output",
    ],
    dependencies,
  });
  assert.deepEqual(result, {
    status: "BLOCKED",
    reason: "agent_integrity_digest_mismatch",
  });
  assert.equal(calls.promptToken, 0);
  assert.equal(calls.credentials.length, 0);
  assert.equal(calls.ledger.length, 0);
  assert.equal(calls.readFile.length, 0);
  assert.equal(calls.dns, 0);
  assert.equal(calls.network, 0);
  assert.equal(calls.bundle, 0);
});

test("agent main fails closed on trust, proxy, canary, and missing proof boundaries", async () => {
  const fixture = await makeSignedFixture();
  const base = fakeDependencies(fixture, {
    agentFiles: [],
    readFile: [],
    promptToken: 0,
    credentials: [],
    ledger: [],
    realFilesystem: 0,
    dns: 0,
    network: 0,
    clientFactory: 0,
    client: [],
    collect: [],
    rows: 0,
    bundle: 0,
  });
  assert.deepEqual(await runOperatorAgentMain({
    argv: [],
    dependencies: {
      ...base,
      trustedPublicKeySha256: "not-a-pin",
    },
  }), {
    status: "BLOCKED",
    reason: "agent_trust_pin_unavailable",
  });
  assert.throws(
    () => createOperatorAgentBoundary({
      ...base,
      replayLedger: undefined,
      platform: "win32",
    }),
    /windows_private_acl_executable_unavailable/,
  );
  assert.throws(
    () => createOperatorAgentBoundary({
      ...base,
      nodeVersion: "20.19.0",
    }),
    /agent_node_version_unsupported/,
  );
  assert.throws(
    () => createOperatorAgentBoundary({
      ...base,
      env: { HTTPS_PROXY: "" },
    }),
    /agent_proxy_environment_refused/,
  );

  assert.throws(
    () => createOperatorAgentBoundary({
      ...base,
      readBundleRows: undefined,
    }),
    /agent_external_network_proof_unavailable/,
  );
  assert.throws(
    () => createOperatorAgentBoundary({
      ...base,
      laneIdentity: undefined,
    }),
    /agent_operator_lane_unavailable/,
  );
  assert.throws(
    () => createOperatorAgentBoundary({
      ...base,
      localCollector: undefined,
    }),
    /agent_local_collection_unavailable/,
  );
  const failClosedCanary = createOperatorAgentBoundary(base);
  await assert.rejects(
    failClosedCanary.runner.canaries.get("opaque-handle"),
    /agent_canary_scan_unavailable/,
  );
});

test("real player boundary refuses host-surface and canary probes without host requests or marker disclosure", async () => {
  const calls = { requests: 0, sockets: 0 };
  const client = createPinnedPlayerClient({
    hostname: "quest-lane.example.net",
    targetUrl: "https://quest-lane.example.net/",
    transport: {
      async request() {
        calls.requests += 1;
        throw new Error("unexpected_network_request");
      },
      async openWebSocket() {
        calls.sockets += 1;
        throw new Error("unexpected_websocket");
      },
      hasCookie() {
        return false;
      },
      forgetCookies() {},
    },
  });
  await assert.rejects(
    client.probeHostSurface({
      targetUrl: "https://quest-lane.example.net/",
    }),
    /agent_host_surface_probe_refused/,
  );
  await assert.rejects(
    client.scanCanary({
      targetUrl: "https://quest-lane.example.net/",
      canaryHandle: Object.freeze({
        kind: "canary-handle",
        handle: "opaque-canary-handle",
      }),
      scope: "snapshot",
    }),
    /agent_canary_scan_unavailable/,
  );
  assert.deepEqual(calls, { requests: 0, sockets: 0 });
});

test("agent entrypoint import graph is Node-standard-library and local-agent only", () => {
  const builtins = new Set(
    builtinModules.flatMap((name) => [name, `node:${name}`]),
  );
  const visited = new Set();
  const queue = [resolve(AGENT_ROOT, "agent-main.mjs")];
  const importPattern =
    /(?:import|export)\s+(?:[^'"]*?\s+from\s+)?["']([^"']+)["']/g;

  while (queue.length > 0) {
    const file = queue.pop();
    if (visited.has(file)) continue;
    visited.add(file);
    const source = readFileSync(file, "utf8");
    assert.doesNotMatch(source, /\bimport\s*\(/, `dynamic import in ${file}`);
    importPattern.lastIndex = 0;
    let match;
    while ((match = importPattern.exec(source)) !== null) {
      const specifier = match[1];
      if (specifier.startsWith("node:")) {
        assert.equal(builtins.has(specifier), true, specifier);
        continue;
      }
      if (!specifier.startsWith(".")) {
        assert.fail(`non-local import is not allowlisted: ${specifier}`);
      }
      const imported = resolve(dirname(file), specifier);
      assert.equal(
        imported === AGENT_ROOT ||
          imported.startsWith(`${AGENT_ROOT}/`) ||
          imported === resolve(N4_RUN_ROOT, "contracts.mjs"),
        true,
        `outside agent module allowlist: ${imported}`,
      );
      if (!visited.has(imported)) queue.push(imported);
    }
  }
  const integrityVerifier = resolve(AGENT_ROOT, "agent-integrity.mjs");
  assert.equal(visited.has(integrityVerifier), true);
  assert.deepEqual(
    [...visited]
      .filter((file) => file !== integrityVerifier)
      .map((file) => file.slice(TEST_DIRECTORY.length + 1))
      .sort(),
    Object.keys(APPROVED_AGENT_FILE_DIGESTS).sort(),
  );
  assert.equal([...visited].some((file) => file.includes("/live/")), false);
});

test("approved per-file digests match the launcher import graph", () => {
  for (const [path, bytes] of APPROVED_AGENT_BYTES) {
    const actual = createHash("sha256").update(bytes).digest("hex");
    assert.equal(actual, APPROVED_AGENT_FILE_DIGESTS[path], path);
  }
});

test("Windows private-ledger self-check emits only a closed code and SHA-256 digests", async () => {
  const success = await runPrivateLedgerSelfCheck({
    platform: "win32",
    privateAcl: {
      async selfCheck() {
        return { resultSha256: "a".repeat(64) };
      },
    },
  });
  assert.deepEqual(Object.keys(success).sort(), [
    "reason",
    "resultSha256",
    "scriptSha256",
    "status",
  ]);
  const output = renderPrivateLedgerSelfCheck(success);
  assert.match(
    output,
    /^\[PASS\] windows_private_ledger_self_check_pass script_sha256=[a-f0-9]{64} result_sha256=[a-f0-9]{64}\n$/,
  );
  assert.doesNotMatch(output, /[A-Za-z]:\\|\/Users\/|\/home\/|SID|token|stderr|ACL text/i);
  const spoofedPass = renderPrivateLedgerSelfCheck({
    status: "PASS",
    reason: "windows_private_ledger_self_check_pass",
    scriptSha256: "b".repeat(64),
    resultSha256: "a".repeat(64),
  });
  assert.match(
    spoofedPass,
    /^\[FAIL\] windows_private_acl_output_invalid script_sha256=[a-f0-9]{64}\n$/,
  );
  assert.doesNotMatch(spoofedPass, /script_sha256=b{64}/);

  const failure = await runPrivateLedgerSelfCheck({
    platform: "win32",
    privateAcl: {
      async selfCheck() {
        const error = new TypeError("sensitive path and SID");
        error.code = "windows_private_acl_verification_failed";
        throw error;
      },
    },
  });
  const failureOutput = renderPrivateLedgerSelfCheck(failure);
  assert.match(
    failureOutput,
    /^\[FAIL\] windows_private_acl_verification_failed script_sha256=[a-f0-9]{64}\n$/,
  );
  assert.doesNotMatch(failureOutput, /sensitive|path|SID/i);

  const nonWindows = await runPrivateLedgerSelfCheck({ platform: "linux" });
  assert.match(
    renderPrivateLedgerSelfCheck(nonWindows),
    /^\[FAIL\] windows_private_ledger_unavailable script_sha256=[a-f0-9]{64}\n$/,
  );
});

test("real-agent graph has exactly one child_process edge and excludes client-bundle-cli", () => {
  const builtins = new Set(
    builtinModules.flatMap((name) => [name, `node:${name}`]),
  );
  const visited = new Set();
  const queue = [resolve(AGENT_ROOT, "agent-main.mjs")];
  const importPattern =
    /(?:import|export)\s+(?:[^'"]*?\s+from\s+)?["']([^"']+)["']/g;

  while (queue.length > 0) {
    const file = queue.pop();
    if (visited.has(file)) continue;
    visited.add(file);
    const source = readFileSync(file, "utf8");
    importPattern.lastIndex = 0;
    let match;
    while ((match = importPattern.exec(source)) !== null) {
      const specifier = match[1];
      if (specifier.startsWith("node:")) {
        assert.equal(builtins.has(specifier), true, specifier);
        continue;
      }
      if (specifier.startsWith(".")) {
        const imported = resolve(dirname(file), specifier);
        if (imported.startsWith(`${AGENT_ROOT}/`)) queue.push(imported);
      }
    }
  }

  const childProcessImports = [...visited].filter((file) =>
    /(?:from\s*|import\s*)["']node:child_process["']/.test(
      readFileSync(file, "utf8"),
    )
  );
  assert.deepEqual(
    childProcessImports.map((file) => file.slice(AGENT_ROOT.length + 1)),
    ["real/windows-private-acl.mjs"],
  );
  const aclSource = readFileSync(
    resolve(AGENT_ROOT, "real/windows-private-acl.mjs"),
    "utf8",
  );
  assert.match(aclSource, /\bexecFile\s*\(/);
  assert.doesNotMatch(
    aclSource,
    /\b(?:exec|spawn|spawnSync|execSync|execFileSync)\s*\(/,
  );
  assert.doesNotMatch(aclSource, /\b(?:icacls|cmd\.exe|COMSPEC)\b/i);
  assert.equal(
    visited.has(resolve(AGENT_ROOT, "client-bundle-cli.mjs")),
    false,
  );
  assert.match(
    readFileSync(resolve(AGENT_ROOT, "client-bundle-cli.mjs"), "utf8"),
    /node:child_process/,
  );
});
