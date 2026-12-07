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

function sortedJson(value) {
  if (Array.isArray(value)) return `[${value.map(sortedJson).join(",")}]`;
  if (value !== null && typeof value === "object") {
    return `{${Object.keys(value).sort().map((key) =>
      `${JSON.stringify(key)}:${sortedJson(value[key])}`
    ).join(",")}}`;
  }
  return JSON.stringify(value);
}

function fakeSnapshot(instanceId) {
  return {
    active_character_hash: FIXTURE_SHA,
    character_sha256s: { character_001: FIXTURE_SHA },
    encounter_sha256s: {},
    event_order_hash: FIXTURE_SHA,
    instance_id: instanceId,
    mutation_count: 0,
    party_sha256: FIXTURE_SHA,
    processing_state: "idle",
    receipts: [],
    revisions: {
      active_character_revision: 1,
      encounter_revision: 0,
      party_revision: 1,
    },
    roster_count: 1,
    session_epoch_hash: FIXTURE_SHA,
  };
}

function createSpySys(hostLane, settings = {}) {
  const calls = [];
  const directories = new Set([
    REPOSITORY_ROOT,
    `${REPOSITORY_ROOT}/tmp`,
  ]);
  const files = new Map();
  const fileModes = new Map();
  const state = {
    hostControlsEnabled: false,
    hostControlBindings: null,
    instanceId: null,
    harnessToken: null,
    hostAuthorizationChecks: [],
  };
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
            mode: fileModes.get(path) ?? 0o600,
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
        if (path === `${SANDBOX}/.n4-harness-token`) {
          state.harnessToken = typeof value === "string"
            ? value
            : new TextDecoder().decode(value);
        }
        const loggedValue = path === `${SANDBOX}/.n4-harness-token`
          ? "[redacted]"
          : value;
        calls.push(["fs.writeFile", path, loggedValue, options]);
        files.set(
          path,
          typeof value === "string"
            ? new TextEncoder().encode(value)
            : new Uint8Array(value),
        );
        fileModes.set(path, options?.mode ?? 0o600);
      },
      async rename(source, destination) {
        calls.push(["fs.rename", source, destination]);
        if (!files.has(source)) throw noEntry();
        files.set(destination, files.get(source));
        fileModes.set(destination, fileModes.get(source));
        files.delete(source);
        fileModes.delete(source);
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
        state.hostControlsEnabled =
          options.env.NEQ_N4_R2_HOST_CONTROLS === "1" &&
          settings.hostControlsDisabled !== true;
        state.hostControlBindings = {
          booking_id: options.env.NEQ_N4_BOOKING_ID,
          run_id: options.env.NEQ_N4_RUN_ID,
          source_sha: options.env.NEQ_N4_SOURCE_SHA,
          manifest_sha256: options.env.NEQ_N4_MANIFEST_SHA256,
          instance_id: options.env.NEQ_N4_INSTANCE_ID,
        };
        state.instanceId = options.env.NEQ_N4_INSTANCE_ID ?? null;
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
        const loggedOptions = {
          ...options,
          ...(options.headers === undefined ? {} : {
            headers: {
              ...options.headers,
              ...(Object.hasOwn(options.headers, "Authorization")
                ? { Authorization: "[redacted]" }
                : {}),
            },
          }),
        };
        calls.push(["net.request", url, loggedOptions]);
        const parsedUrl = new URL(url);
        if (parsedUrl.protocol === "https:") {
          const error = new Error("synthetic public-network refusal");
          error.code = "ECONNREFUSED";
          throw error;
        }
        if ([
          "/api/n4/host/snapshot",
          "/api/n4/host/seed-canaries",
          "/api/n4/host/submit-action",
          "/api/n4/host/cut-ack-next-submission",
          "/api/n4/host/restart-owned-server",
        ].includes(parsedUrl.pathname)) {
          const markerPath = `${SANDBOX}/.n4-capture-arena.json`;
          const tokenPath = `${SANDBOX}/.n4-harness-token`;
          let marker = null;
          try {
            marker = JSON.parse(new TextDecoder().decode(files.get(markerPath)));
          } catch {
            marker = null;
          }
          const token = files.has(tokenPath)
            ? new TextDecoder().decode(files.get(tokenPath))
            : null;
          state.hostAuthorizationChecks.push(
            token !== null &&
            options.headers.Authorization === `Bearer ${token}`,
          );
          const guardValid = state.hostControlsEnabled === true &&
            settings.copyIdentityInvalid !== true &&
            parsedUrl.protocol === "http:" &&
            parsedUrl.hostname === "127.0.0.1" &&
            parsedUrl.port === "8360" &&
            parsedUrl.search === "" &&
            options.headers.Host === "127.0.0.1:8360" &&
            token !== null &&
            options.headers.Authorization === `Bearer ${token}` &&
            marker !== null &&
            marker.booking_id === state.hostControlBindings?.booking_id &&
            marker.run_id === state.hostControlBindings?.run_id &&
            marker.source_sha === state.hostControlBindings?.source_sha &&
            marker.manifest_sha256 ===
              state.hostControlBindings?.manifest_sha256 &&
            marker.instance_id === state.hostControlBindings?.instance_id &&
            marker.instance_id === state.instanceId;
          const override = settings.hostControlResponses?.[parsedUrl.pathname];
          if (!guardValid) {
            return {
              statusCode: 404,
              headers: { "content-type": "application/json" },
              body: '{"error":"unavailable"}',
            };
          }
          if (override !== undefined) {
            return typeof override === "function"
              ? override({ url: parsedUrl, options, state })
              : override;
          }
          let requestBody = {};
          if (typeof options.body === "string") {
            requestBody = JSON.parse(options.body);
          }
          let body;
          if (parsedUrl.pathname === "/api/n4/host/snapshot" &&
              options.method === "GET") {
            body = fakeSnapshot(state.instanceId);
          } else if (parsedUrl.pathname === "/api/n4/host/seed-canaries" &&
              options.method === "POST") {
            body = { kind: "canary-handle", handle: "opaque-canary-handle" };
          } else if (parsedUrl.pathname === "/api/n4/host/submit-action" &&
              options.method === "POST") {
            body = {
              accepted: true,
              applied: true,
              duplicate: false,
              busy: false,
              revision_after: 2,
              mutation_count_after: 1,
            };
          } else if (parsedUrl.pathname ===
              "/api/n4/host/cut-ack-next-submission" &&
              options.method === "POST") {
            body = { cut: true };
          } else if (parsedUrl.pathname ===
              "/api/n4/host/restart-owned-server" &&
              options.method === "POST") {
            body = {
              instance_id_sha256: createHash("sha256")
                .update(requestBody.instanceId)
                .digest("hex"),
              running_count: 1,
              stopped_count: 1,
              restarted: true,
            };
          } else {
            return {
              statusCode: 404,
              headers: { "content-type": "application/json" },
              body: '{"error":"unavailable"}',
            };
          }
          return {
            statusCode: 200,
            headers: { "content-type": "application/json" },
            body: sortedJson(body),
          };
        }
        if (parsedUrl.pathname === "/api/player-sharing/status") {
          return {
            statusCode: 200,
            body: JSON.stringify({
              ok: true,
              status: { identity_initialized: false },
            }),
          };
        }
        if (parsedUrl.pathname === "/api/player-sharing/start") {
          return {
            statusCode: 200,
            body: JSON.stringify({
              ok: true,
              status: { checks: { listener_started: true } },
            }),
          };
        }
        if (parsedUrl.pathname === "/api/player-sharing/issue-access") {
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
  return { sys, calls, state };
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

test("R2 HostPort methods stay behind the fake local host-control server", async () => {
  const fixture = makeFixture({ scenario: "S6", cellId: N4_CELL });
  const { sys, calls, state } = createSpySys(fixture.cell.host);
  const input = runInput(fixture, "S6");
  const { HostPort } = await createRealPorts(input, {
    sys,
    factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
  });
  const hostLane = fixture.cell.host;
  const pythonPath = `${REPOSITORY_ROOT}/.venv/bin/python`;
  await HostPort.prepareIsolatedCopy({
    runId: fixture.runId,
    host: hostLane,
    partyShape: "1pc",
    fixtureId: "n4-capture-arena-seed-v1",
    repositoryRoot: REPOSITORY_ROOT,
    sandboxRoot: SANDBOX,
    sandboxRelativePath: "tmp/combat_capture",
    pythonPath,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
  });
  const started = await HostPort.spawn({
    host: hostLane,
    sandboxRoot: SANDBOX,
    sandboxRelativePath: "tmp/combat_capture",
    pythonPath,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
    env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
  });
  const base = {
    host: hostLane,
    sandboxRoot: SANDBOX,
    instanceId: started.instanceId,
  };
  const canary = await HostPort.seedCanaries({
    ...base,
    partyShape: "1pc",
  });
  const snapshot = await HostPort.snapshot(base);
  const receipt = await HostPort.submitHostAction({
    ...base,
    action: "/look",
    requestId: "n4-e2e-submit-1",
  });
  assert.deepEqual(canary, {
    kind: "canary-handle",
    handle: "opaque-canary-handle",
  });
  assert.equal(snapshot.instance_id, started.instanceId);
  assert.deepEqual(receipt, {
    accepted: true,
    applied: true,
    duplicate: false,
    busy: false,
    revision_after: 2,
    mutation_count_after: 1,
  });
  assert.deepEqual(await HostPort.cutAckNextSubmission(base), { cut: true });
  const restarted = await HostPort.restartOwnedServer({
    host: hostLane,
    sandboxRoot: SANDBOX,
    pythonPath,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
    env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
    instanceId: started.instanceId,
    ownedPids: started.pids,
  });
  assert.notEqual(restarted.instanceId, started.instanceId);
  assert.deepEqual(restarted.stoppedPids, started.pids);
  assert.deepEqual(await HostPort.kill({
    ...base,
    instanceId: restarted.instanceId,
    pid: restarted.pids[0],
  }), { stopped: true });

  const hostRequests = calls.filter(([name, url]) => {
    if (name !== "net.request") return false;
    const parsed = new URL(url);
    return parsed.protocol === "http:" &&
      parsed.hostname === "127.0.0.1" &&
      parsed.port === "8360" &&
      [
        "/api/n4/host/snapshot",
        "/api/n4/host/seed-canaries",
        "/api/n4/host/submit-action",
        "/api/n4/host/cut-ack-next-submission",
        "/api/n4/host/restart-owned-server",
      ].includes(parsed.pathname);
  });
  assert.equal(hostRequests.length, 6);
  assert.equal(state.hostAuthorizationChecks.every(Boolean), true);
  assert.equal(state.hostControlsEnabled, true);
  assert.notEqual(state.harnessToken, null);
  assert.equal(JSON.stringify([canary, snapshot, receipt]).includes(
    state.harnessToken,
  ), false);
  assert.equal(calls.some(([name, url]) =>
    name === "net.request" && new URL(url).port === "8357"
  ), false);
  assert.equal(calls.filter(([name]) => name === "process.spawn").length, 2);
  assert.equal(
    calls.filter(([name]) => name === "process.runBounded").length,
    1,
  );
});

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
      assert.equal(networkCalls.every(([, url]) => {
        const parsedUrl = new URL(url);
        return (parsedUrl.protocol === "http:" &&
          parsedUrl.hostname === "127.0.0.1" &&
          parsedUrl.port === "8360") ||
          (parsedUrl.protocol === "https:" &&
            parsedUrl.hostname === FAKE_HOSTNAME &&
            parsedUrl.port === "" &&
            parsedUrl.pathname === "/" &&
            parsedUrl.search === "");
      }), true);
      assert.equal(calls.some(([name, , , options]) =>
        name === "process.spawn" && options.shell !== false
      ), false);
      assert.equal(calls.some(([name, url]) =>
        name === "net.request" && new URL(url).port === "8357"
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
