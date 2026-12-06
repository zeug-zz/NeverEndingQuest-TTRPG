// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  BOOKING_ID,
  N4_CELL,
  PYTHON_PATH,
  REPOSITORY_ROOT,
  TARGET_URL,
  cleanupRunGateFixtures,
  makeFixture,
  sourceIdentity,
} from "../run-gate-test-fixtures.mjs";
import { executeRunGate } from "../run-gate.mjs";
import { createLiveAdapterBundle } from "./factory.mjs";
import { N4_REAL_PORTS_FACTORY_TOKEN } from "./real-ports-guards.mjs";
import { createRealPorts } from "./real-ports.mjs";

const SANDBOX = `${REPOSITORY_ROOT}/tmp/combat_capture`;
const FIXTURE_SHA = "3".repeat(64);
const PLAYER_VERIFIER =
  "neq-scrypt$v1$32768$8$1$" + "b".repeat(32) + "$" + "c".repeat(64);
const FAKE_HOSTNAME = "neq-n4.example.org";
const NOW_UTC = "2026-12-06T12:15:00Z";

test.after(cleanupRunGateFixtures);

function createSpySys(hostLane) {
  const calls = [];
  const directories = new Set([
    REPOSITORY_ROOT,
    `${REPOSITORY_ROOT}/tmp`,
  ]);
  const files = new Map();
  let sandboxExists = false;
  let nextPid = 93000;
  let monotonic = 100;

  function noEntry() {
    const error = new Error("synthetic missing path");
    error.code = "ENOENT";
    return error;
  }

  const sys = {
    env: Object.freeze({
      N4_LIVE_ADAPTERS_AUTHORIZED: BOOKING_ID,
      N4_REAL_PORTS_ARMED: BOOKING_ID,
      NEQ_PLAYER_PASSWORD_VERIFIER: PLAYER_VERIFIER,
      PATH: "/usr/bin",
      HOME: `${REPOSITORY_ROOT}/tmp/n4-spy-home`,
    }),
    runtime: Object.freeze({
      isTestEnvironment: () => false,
      hostLane: () => hostLane,
    }),
    fs: {
      async lstat(path) {
        calls.push(["fs.lstat", path]);
        if (files.has(path)) {
          return {
            isDirectory: false,
            isFile: true,
            isSymbolicLink: false,
            size: files.get(path).byteLength,
          };
        }
        if (path === SANDBOX && !sandboxExists) throw noEntry();
        if (directories.has(path) || (path === SANDBOX && sandboxExists)) {
          directories.add(path);
          return {
            isDirectory: true,
            isFile: false,
            isSymbolicLink: false,
            size: 0,
          };
        }
        throw noEntry();
      },
      async realpath(path) {
        calls.push(["fs.realpath", path]);
        return path;
      },
      async hashTree(path, limits) {
        calls.push(["fs.hashTree", path, limits]);
        return FIXTURE_SHA;
      },
      async readFileBounded(path, maxBytes) {
        calls.push(["fs.readFileBounded", path, maxBytes]);
        if (files.has(path)) return new Uint8Array(files.get(path));
        return new TextEncoder().encode(path);
      },
      async mkdir(path, options) {
        calls.push(["fs.mkdir", path, options]);
        directories.add(path);
      },
      async writeFile(path, value, options) {
        calls.push(["fs.writeFile", path, value, options]);
        files.set(
          path,
          typeof value === "string"
            ? new TextEncoder().encode(value)
            : new Uint8Array(value),
        );
      },
      async removeTree(path) {
        calls.push(["fs.removeTree", path]);
        for (const entry of [...directories]) {
          if (entry === path || entry.startsWith(`${path}/`)) {
            directories.delete(entry);
          }
        }
        for (const entry of [...files.keys()]) {
          if (entry === path || entry.startsWith(`${path}/`)) {
            files.delete(entry);
          }
        }
      },
    },
    crypto: {
      sha256(bytes) {
        calls.push(["crypto.sha256", bytes.byteLength]);
        return createHash("sha256").update(bytes).digest("hex");
      },
      randomBytes(length) {
        calls.push(["crypto.randomBytes", length]);
        return new Uint8Array(length).fill(19);
      },
    },
    clock: {
      nowUtc: () => NOW_UTC,
      monotonic: () => {
        monotonic += 0.01;
        return monotonic;
      },
      sleep: async (seconds) => {
        calls.push(["clock.sleep", seconds]);
        monotonic += seconds;
      },
    },
    timers: {
      setTimeout(callback, delay) {
        calls.push(["timer.setTimeout", delay]);
        return { callback, delay };
      },
      clearTimeout(timer) {
        calls.push(["timer.clearTimeout", timer.delay]);
      },
    },
    process: {
      async runBounded(command, args, options) {
        calls.push(["process.runBounded", command, args, options]);
        if (args.includes("--prepare")) {
          sandboxExists = true;
          directories.add(SANDBOX);
          return {
            exitCode: 0,
            output: {
              text: "[PASS] installed tree unchanged; sandbox ready at tmp/combat_capture",
              bytes: 80,
              truncated: false,
            },
          };
        }
        return {
          exitCode: 0,
          output: {
            text: [
              "Hostname: relay.opentunnel.xyz",
              "Tunnel ID: synthetic-tunnel-id",
              "Service: Connected",
              `${FAKE_HOSTNAME} -> 127.0.0.1:8370`,
            ].join("\n"),
            bytes: 100,
            truncated: false,
          },
        };
      },
      async spawn(command, args, options) {
        const handle = {
          pid: nextPid++,
          exitError: null,
          exitResult: null,
        };
        calls.push(["process.spawn", command, args, options, handle.pid]);
        return handle;
      },
      async signal(handle, signal) {
        calls.push(["process.signal", handle.pid, signal]);
        handle.exitResult = {
          exitCode: 0,
          output: { text: "", bytes: 0, truncated: false },
        };
        return true;
      },
      async waitForExit(handle) {
        calls.push(["process.waitForExit", handle.pid]);
        return handle.exitResult;
      },
    },
    net: {
      async request(url, options) {
        calls.push(["net.request", url, options]);
        if (url.startsWith("https://")) {
          const error = new Error("synthetic public-network refusal");
          error.code = "ECONNREFUSED";
          throw error;
        }
        if (url.endsWith("/api/player-sharing/status")) {
          return {
            statusCode: 200,
            body: JSON.stringify({
              ok: true,
              status: { identity_initialized: false },
            }),
          };
        }
        if (url.endsWith("/api/player-sharing/start")) {
          return {
            statusCode: 200,
            body: JSON.stringify({
              ok: true,
              status: { checks: { listener_started: true } },
            }),
          };
        }
        if (url.endsWith("/api/player-sharing/issue-access")) {
          return {
            statusCode: 200,
            body: JSON.stringify({
              ok: true,
              credential: "synthetic-one-time-player-credential",
            }),
          };
        }
        return {
          statusCode: 200,
          body: JSON.stringify({ ok: true }),
        };
      },
      async probeLoopbackPort(port, timeoutMs) {
        calls.push(["net.probeLoopbackPort", port, timeoutMs]);
        return { listening: false };
      },
    },
  };
  return { sys, calls };
}

function runInput(fixture, scenario) {
  return {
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
  };
}

function readJson(path) {
  return JSON.parse(readFileSync(path, "ascii"));
}

async function executeSpyOnlyCell(scenario) {
  const fixture = makeFixture({ scenario, cellId: N4_CELL });
  const { sys, calls } = createSpySys(fixture.cell.host);
  let factoryCalls = 0;
  const output = await executeRunGate(runInput(fixture, scenario), {
    liveAdaptersAuthorization: fixture.bookingId,
    nowUtc: () => NOW_UTC,
    adapterFactory: async (input) => {
      factoryCalls += 1;
      const bundle = await createLiveAdapterBundle(input, {
        authorization: fixture.bookingId,
        loadRealPorts: async (realInput) => createRealPorts({
          ...realInput,
          providerIdentity: {
            approvedRoute: fixture.manifest.model_provider_route,
            model: "synthetic-model",
            provider: "synthetic-provider",
          },
        }, {
          sys,
          factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
        }),
      });
      return { ...bundle, sensitiveValues: [] };
    },
  });
  return { calls, factoryCalls, fixture, output };
}

test("run-gate refuses unauthorized live-adapter loading before any system I/O", async () => {
  const fixture = makeFixture({ scenario: "S1", cellId: N4_CELL });
  const { calls } = createSpySys(fixture.cell.host);
  let factoryCalls = 0;
  const output = await executeRunGate(runInput(fixture, "S1"), {
    liveAdaptersAuthorization: `${fixture.bookingId}-wrong`,
    adapterFactory: async () => {
      factoryCalls += 1;
      throw new Error("unauthorized adapter factory must not execute");
    },
    nowUtc: () => NOW_UTC,
  });
  assert.deepEqual(output, {
    row_status: "BLOCKED",
    reason: "live_adapters_unavailable",
    rows_written: 0,
    part_written: false,
  });
  assert.equal(factoryCalls, 0);
  assert.deepEqual(calls, []);
});

test("registered real-port run-gate cells are spy-only and fail closed with proven teardown", async (t) => {
  for (const scenario of ["S1", "S2"]) {
    await t.test(`${scenario} (${scenario === "S1" ? "1pc" : "4pc"})`, async () => {
      const { calls, factoryCalls, fixture, output } =
        await executeSpyOnlyCell(scenario);
      assert.equal(factoryCalls, 1);
      assert.deepEqual(output, {
        row_status: "BLOCKED",
        reason: "external_lane_unavailable",
        rows_written: 0,
        part_written: true,
      });

      const cellId = `${fixture.cell.host}__${fixture.cell.client}`;
      const partRoot = `${fixture.evidenceDir}/run-parts/${cellId}__${scenario}`;
      const teardown = readJson(`${partRoot}/teardown.json`);
      assert.equal(teardown.owned_processes_stopped, true);
      assert.equal(teardown.port_8360_free, true);
      assert.equal(teardown.port_8370_free, true);
      assert.equal(teardown.port_8357_touched, false);
      assert.equal(
        teardown.public_url_unreachable,
        true,
        JSON.stringify({
          teardown,
          networkCalls: calls.filter(([name]) => name === "net.request"),
        }),
      );
      assert.match(teardown.public_url_unreachable_proof_sha256, /^[a-f0-9]{64}$/);
      assert.equal(teardown.gate_identity_revoked_or_deleted, true);
      assert.equal(teardown.redacted_evidence_retained, false);

      const spawned = calls.filter(([name]) => name === "process.spawn");
      assert.equal(spawned.length, 1);
      assert.equal(spawned[0][1], `${REPOSITORY_ROOT}/.venv/bin/python`);
      assert.deepEqual(spawned[0][2], [`${SANDBOX}/web/web_interface.py`]);
      assert.equal(spawned.some(([, command]) =>
        String(command).includes("opentunnel")
      ), false);
      assert.equal(calls.filter(([name, , args]) =>
        name === "process.runBounded" && args.includes("--prepare")
      ).length, 1);
      const networkCalls = calls.filter(([name]) => name === "net.request");
      assert.ok(networkCalls.length > 0);
      assert.equal(networkCalls.every(([, url]) =>
        url.startsWith("http://127.0.0.1:8360/") ||
        url === `https://${FAKE_HOSTNAME}/`
      ), true);
      assert.equal(calls.some(([name, , , options]) =>
        name === "process.spawn" && options.shell !== false
      ), false);
      assert.equal(calls.some(([name, url]) =>
        name === "net.request" && String(url).includes(":8357")
      ), false);
    });
  }
});

test("run-gate and factory keep production adapter imports lazy and authorization-first", () => {
  const runGateSource = readFileSync(
    new URL("../run-gate.mjs", import.meta.url),
    "utf8",
  );
  const factorySource = readFileSync(
    new URL("./factory.mjs", import.meta.url),
    "utf8",
  );
  const realPortsSource = readFileSync(
    new URL("./real-ports.mjs", import.meta.url),
    "utf8",
  );
  assert.match(runGateSource, /await import\("\.\/live\/factory\.mjs"\)/);
  assert.doesNotMatch(
    runGateSource,
    /^\s*import\s+[^;\n]*["']\.\/live\/factory\.mjs["']/m,
  );
  assert.match(factorySource, /await import\("\.\/real-ports\.mjs"\)/);
  assert.doesNotMatch(
    factorySource,
    /^\s*import\s+[^;\n]*["']\.\/real-ports\.mjs["']/m,
  );
  const runGateAuthorization = runGateSource.indexOf("if (!authorizeLiveRun({");
  const runGateFactoryCall = runGateSource.indexOf(
    "const result = await factory({",
    runGateAuthorization,
  );
  assert.ok(runGateAuthorization >= 0 && runGateFactoryCall > runGateAuthorization);
  const factoryAuthorization = factorySource.indexOf("if (!authorizeLiveRun({");
  const realPortsLoad = factorySource.indexOf(
    "await (dependencies.loadRealPorts ?? loadDefaultPorts)(input)",
    factoryAuthorization,
  );
  assert.ok(factoryAuthorization >= 0 && realPortsLoad > factoryAuthorization);
  assert.doesNotMatch(
    realPortsSource,
    /from ["']node:(?:child_process|fs|http|https|net|tls|dgram)["']/,
  );
  assert.doesNotMatch(realPortsSource, /(?<!sys\.)\bprocess\./);
});
