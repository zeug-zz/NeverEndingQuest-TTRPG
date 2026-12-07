// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { builtinModules } from "node:module";
import { createHash } from "node:crypto";
import { EventEmitter } from "node:events";
import {
  readFileSync,
} from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  createOperatorAgentBoundary,
  runOperatorAgentMain,
} from "./agent/agent-main.mjs";
import { APPROVED_AGENT_FILE_DIGESTS } from "./agent/agent-integrity.mjs";
import { createPinnedPlayerClient } from "./agent/real/player-client.mjs";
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

function bundleRow(fixture) {
  return {
    scenario: "S1",
    party_shape: "1pc",
    result: {
      cell: fixture.script.cell,
      scenario: "S1",
      party_shape: "1pc",
      seed_identity: fixture.claimsEnvelope.claims.seed_identity,
      client: fixture.claimsEnvelope.claims.client,
      external_network_proof: {
        client_egress_sha256: "1".repeat(64),
        host_egress_sha256: "2".repeat(64),
      },
      assertions: [{
        id: "s1-login",
        expected: "external player login accepted",
        observed: "HTTP 200",
        verdict: "ok",
      }],
    },
  };
}

function fakeDependencies(fixture, calls) {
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
  const rows = [bundleRow(fixture)];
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
      return rows;
    },
    writeBundle: async ({ segments, outputDirectory }) => {
      calls.bundle += 1;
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
  };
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
    /windows_private_ledger_unavailable/,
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
