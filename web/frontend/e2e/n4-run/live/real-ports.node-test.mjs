// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";

import { isCanonicalSnapshot } from "../contracts.mjs";
import { REPOSITORY_ROOT } from "../run-gate-test-fixtures.mjs";
import { N4_REAL_PORTS_FACTORY_TOKEN } from "./real-ports-guards.mjs";
import { createNodeRealPortsSys } from "./real-ports-sys.mjs";
import { createRealPorts } from "./real-ports.mjs";

const BOOKING_ID = "booking-real-ports-test";
const RUN_ID = "n4-20261207T120000Z-real-port-test";
const ROOT = "/srv/n4-real-ports-test/project";
const SANDBOX = `${ROOT}/tmp/combat_capture`;
const TARGET_URL = "https://neq-n4-tunnel.relay.opentunnel.xyz/join";
const TUNNEL_HOSTNAME = "neq-n4-tunnel.relay.opentunnel.xyz";
const DIGEST = "a".repeat(64);
const OPENTUNNEL_DIGEST =
  "7876ca698377c11b56781e5577258aa6b73ae763a062fbcdebfa14df2d9edac1";
const OPENTUNNEL_SOURCE_PATH =
  `${ROOT}/runtime/opentunnel/v0.6.2/opentunnel-linux-arm64/opentunnel`;
const VERIFIER =
  "neq-scrypt$v1$32768$8$1$" + "b".repeat(32) + "$" + "c".repeat(64);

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
    active_character_hash: DIGEST,
    character_sha256s: { character_001: DIGEST },
    encounter_sha256s: {},
    event_order_hash: DIGEST,
    instance_id: instanceId,
    mutation_count: 0,
    party_sha256: DIGEST,
    processing_state: "idle",
    receipts: [],
    revisions: {
      active_character_revision: 1,
      encounter_revision: 0,
      party_revision: 1,
    },
    roster_count: 1,
    session_epoch_hash: DIGEST,
  };
}

function createSpySys(options = {}) {
  const settings = options;
  const calls = [];
  const files = new Map();
  const fileModes = new Map();
  const state = {
    sourceReplaced: false,
    hostControlsEnabled: false,
    hostControlBindings: null,
    instanceId: null,
    harnessToken: null,
    hostAuthorizationChecks: [],
  };
  const directories = new Set([
    ROOT,
    `${ROOT}/tmp`,
    ...(options.existingTunnelRoot ? [options.existingTunnelRoot] : []),
  ]);
  let executableBytes = new TextEncoder().encode(
    options.pinnedExecutableText ?? "pinned-opentunnel-binary",
  );
  let sandboxExists = false;
  let pid = 83601;
  let monotonic = 10;
  const sys = {
    env: Object.freeze({
      N4_LIVE_ADAPTERS_AUTHORIZED: BOOKING_ID,
      N4_REAL_PORTS_ARMED: BOOKING_ID,
      NEQ_PLAYER_PASSWORD_VERIFIER: VERIFIER,
      PATH: "/usr/bin",
      HOME: `${ROOT}/test-home`,
    }),
    runtime: Object.freeze({
      isTestEnvironment: () => false,
      hostLane: () => options.hostLane ?? "linux-arm64",
    }),
    fs: {
      async lstat(path) {
        calls.push(["fs.lstat", path]);
        if (files.has(path)) {
          return {
            isDirectory: false,
            isFile: true,
            isSymbolicLink: false,
            mode: options.privateHarnessFileMode ?? fileModes.get(path) ?? 0o600,
            size: files.get(path).byteLength,
          };
        }
        if (path === SANDBOX && !sandboxExists) {
          const error = new Error("not found");
          error.code = "ENOENT";
          throw error;
        }
        if (path === `${ROOT}/runtime/opentunnel/v0.6.2/opentunnel-linux-arm64/opentunnel` ||
            path === `${ROOT}/runtime/opentunnel/v0.6.2/opentunnel-darwin-arm64/opentunnel` ||
            path === `${ROOT}/scripts/seed_combat_capture.py` ||
            path === `${ROOT}/scripts/combat_latency_fixtures.py`) {
          return {
            isDirectory: false,
            isFile: true,
            isSymbolicLink: false,
            size: 16,
          };
        }
        if (path === SANDBOX && sandboxExists) directories.add(path);
        if (!directories.has(path)) {
          const error = new Error("not found");
          error.code = "ENOENT";
          throw error;
        }
        return {
          isDirectory: true,
          isFile: false,
          isSymbolicLink: false,
          size: 16,
        };
      },
      async realpath(path) {
        calls.push(["fs.realpath", path]);
        return path;
      },
      async hashTree(path, limits) {
        calls.push(["fs.hashTree", path, limits]);
        return DIGEST;
      },
      async readFileBounded(path, maxBytes) {
        calls.push(["fs.readFileBounded", path, maxBytes]);
        if (files.has(path)) return new Uint8Array(files.get(path));
        if (path.includes("/runtime/opentunnel/")) {
          const bytes = new Uint8Array(executableBytes);
          if (options.replaceExecutableAfterRead === true &&
              path === OPENTUNNEL_SOURCE_PATH &&
              state.sourceReplaced === false) {
            executableBytes = new TextEncoder().encode(
              "replaced-opentunnel-binary",
            );
            state.sourceReplaced = true;
          }
          return bytes;
        }
        return new TextEncoder().encode(path);
      },
      async mkdir(path, mkdirOptions) {
        calls.push(["fs.mkdir", path, mkdirOptions]);
        directories.add(path);
      },
      async writeFile(path, contents, writeOptions) {
        if (path === `${SANDBOX}/.n4-harness-token`) {
          state.harnessToken = typeof contents === "string"
            ? contents
            : new TextDecoder().decode(contents);
        }
        const loggedContents = path === `${SANDBOX}/.n4-harness-token`
          ? "[redacted]"
          : contents;
        calls.push(["fs.writeFile", path, loggedContents, writeOptions]);
        const bytes = typeof contents === "string"
          ? new TextEncoder().encode(contents)
          : new Uint8Array(contents);
        files.set(path, bytes);
        fileModes.set(path, writeOptions?.mode ?? 0o600);
      },
      async rename(source, destination) {
        calls.push(["fs.rename", source, destination]);
        if (!files.has(source)) {
          const error = new Error("synthetic missing file");
          error.code = "ENOENT";
          throw error;
        }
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
        if (new TextDecoder().decode(bytes) === "pinned-opentunnel-binary") {
          return OPENTUNNEL_DIGEST;
        }
        return createHash("sha256").update(bytes).digest("hex");
      },
      randomBytes(length) {
        calls.push(["crypto.randomBytes", length]);
        return new Uint8Array(length).fill(17);
      },
    },
    clock: {
      nowUtc: () => "2026-12-07T12:00:00Z",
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
        const timer = { callback, delay };
        calls.push(["timer.setTimeout", delay]);
        return timer;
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
        const hostname = options.statusHostname ?? "relay.opentunnel.xyz";
        const routeHostname = options.routeHostname ??
          `neq-n4-tunnel.${hostname}`;
        return {
          exitCode: 0,
          output: {
            text: [
              `Hostname: ${hostname}`,
              "Tunnel ID: tunnel-secret-id",
              "Service: Connected",
              `${routeHostname} -> 127.0.0.1:8370`,
            ].join("\n"),
            bytes: 120,
            truncated: false,
          },
        };
      },
      async spawn(command, args, options) {
        calls.push(["process.spawn", command, args, options]);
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
        return { pid: pid++, exitResult: null };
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
        return { exitCode: 0, output: { text: "", bytes: 0, truncated: false } };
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
        if (parsedUrl.protocol === "https:" &&
            typeof options.publicNetworkFailureCode === "string") {
          const error = new Error("synthetic network failure");
          error.code = options.publicNetworkFailureCode;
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
            marker.manifest_sha256 === state.hostControlBindings?.manifest_sha256 &&
            marker.instance_id === state.hostControlBindings?.instance_id &&
            marker.instance_id === state.instanceId &&
            marker.booking_id === BOOKING_ID &&
            marker.run_id === RUN_ID;
          const override =
            settings.hostControlResponses?.[parsedUrl.pathname];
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
              credential: "one-time-player-secret",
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
        return { listening: options.listenPlayerPort === true && port === 8370 };
      },
    },
    calls,
  };
  if (options.routeHostname) {
    sys.process.runBounded = async (command, args, processOptions) => {
      calls.push(["process.runBounded", command, args, processOptions]);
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
            "Tunnel ID: tunnel-secret-id",
            "Service: Connected",
            `${options.routeHostname} -> 127.0.0.1:8370`,
          ].join("\n"),
          bytes: 120,
          truncated: false,
        },
      };
    };
  }
  if (options.publicNetworkFailureCode) {
    const request = sys.net.request;
    sys.net.request = async (url, requestOptions) => {
      if (new URL(url).protocol === "https:") {
        const error = new Error("synthetic network failure");
        error.code = options.publicNetworkFailureCode;
        calls.push(["net.request", url, requestOptions]);
        throw error;
      }
      return request(url, requestOptions);
    };
  }
  return { sys, calls, state };
}

function createPorts(sys, {
  targetUrl = TARGET_URL,
  providerIdentity = undefined,
  bookingId = BOOKING_ID,
  runId = RUN_ID,
} = {}) {
  return createRealPorts({
    bookingId,
    runId,
    repositoryRoot: ROOT,
    targetUrl,
    sourceIdentity: {
      git_sha: "d".repeat(40),
      git_worktree_state: "clean",
      git_worktree_clean: true,
    },
    manifestDigest: DIGEST,
    manifest: { model_provider_route: "approved-route" },
    ...(providerIdentity === undefined ? {} : { providerIdentity }),
  }, {
    sys,
    factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
  });
}

async function prepareAndSpawnHost(HostPort, {
  runId = RUN_ID,
  partyShape = "1pc",
} = {}) {
  await HostPort.prepareIsolatedCopy({
    runId,
    host: "linux-arm64",
    partyShape,
    fixtureId: "n4-capture-arena-seed-v1",
    repositoryRoot: ROOT,
    sandboxRoot: SANDBOX,
    sandboxRelativePath: "tmp/combat_capture",
    pythonPath: `${ROOT}/.venv/bin/python`,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
  });
  return HostPort.spawn({
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    sandboxRelativePath: "tmp/combat_capture",
    pythonPath: `${ROOT}/.venv/bin/python`,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
    env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
  });
}

function parseJavaScriptOpenTunnelPins() {
  const source = readFileSync(new URL("./real-ports.mjs", import.meta.url), "utf8");
  const block = source.match(
    /const OPENTUNNEL_PINS = Object\.freeze\(\{([\s\S]*?)\n\}\);/,
  );
  assert.ok(block, "real-ports.mjs must define its pin table");
  const rows = [
    ...block[1].matchAll(
      /"([^"]+)": Object\.freeze\(\{\s*relativePath: "([^"]+)",\s*sha256: "([a-f0-9]{64})",\s*\}\)/g,
    ),
  ];
  assert.equal(rows.length, 2, "pin table must contain only the two sourced hosts");
  return Object.fromEntries(rows.map(([, host, relativePath, sha256]) => [
    host,
    { relativePath, sha256 },
  ]));
}

function readOpenTunnelManifestPins() {
  const manifest = JSON.parse(readFileSync(
    `${REPOSITORY_ROOT}/packaging/opentunnel-v0.6.2.manifest.json`,
    "ascii",
  ));
  return Object.fromEntries(manifest.platforms.map((platform) => [
    `${platform.os}-${platform.arch}`,
    {
      relativePath: platform.runtime_path,
      sha256: platform.sha256,
    },
  ]));
}

test("OpenTunnel pins and relative paths match the source manifest without child processes", () => {
  const javascriptPins = parseJavaScriptOpenTunnelPins();
  const manifestPins = readOpenTunnelManifestPins();
  assert.deepEqual(Object.keys(javascriptPins).sort(), [
    "linux-arm64",
    "macos-arm64",
  ]);
  assert.deepEqual({
    "darwin-arm64": javascriptPins["macos-arm64"],
    "linux-arm64": javascriptPins["linux-arm64"],
  }, manifestPins);
});

test("real HostPort prepares only the booked Capture_Arena copy with argv-only invocation", async () => {
  const { sys, calls } = createSpySys();
  const { HostPort } = await createPorts(sys);
  const fixture = await HostPort.fixtureIdentity({
    fixtureId: "n4-capture-arena-seed-v1",
    host: "linux-arm64",
  });
  assert.equal(fixture.fixtureId, "n4-capture-arena-seed-v1");
  assert.match(fixture.seedSha256, /^[a-f0-9]{64}$/);
  const prepared = await HostPort.prepareIsolatedCopy({
    runId: RUN_ID,
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: fixture.fixtureId,
    repositoryRoot: ROOT,
    sandboxRoot: SANDBOX,
    sandboxRelativePath: "tmp/combat_capture",
    pythonPath: `${ROOT}/.venv/bin/python`,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
  });
  assert.deepEqual(prepared, {
    fixtureId: fixture.fixtureId,
    seedSha256: fixture.seedSha256,
    sandboxRoot: "tmp/combat_capture",
  });
  const invocation = calls.find(([name]) => name === "process.runBounded");
  assert.deepEqual(invocation[1], `${ROOT}/.venv/bin/python`);
  assert.deepEqual(invocation[2], [
    `${ROOT}/scripts/seed_combat_capture.py`,
    "--prepare",
    "--party",
    "1",
  ]);
  assert.equal(invocation[3].shell, false);
  assert.equal(invocation[3].cwd, ROOT);
  assert.equal(invocation[3].timeoutMs, 120_000);
  assert.equal(invocation[3].env.NEQ_OPEN_BROWSER, "0");
  assert.equal(Object.hasOwn(invocation[3].env, "NEQ_PLAYER_PASSWORD_VERIFIER"), false);
});

test("real HostPort starts, shares, issues opaque credential handles, and kills only its registered PID", async () => {
  const { sys, calls } = createSpySys();
  const { HostPort, ClockPort } = await createPorts(sys);
  const now = await ClockPort.nowUtc();
  assert.equal(now, "2026-12-07T12:00:00Z");
  assert.equal(await ClockPort.monotonic() > 0, true);
  await ClockPort.sleep(0.5);

  await HostPort.prepareIsolatedCopy({
    runId: RUN_ID,
    host: "linux-arm64",
    partyShape: "4pc",
    fixtureId: "n4-capture-arena-seed-v1",
    repositoryRoot: ROOT,
    sandboxRoot: SANDBOX,
    sandboxRelativePath: "tmp/combat_capture",
    pythonPath: `${ROOT}/.venv/bin/python`,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
  });
  const started = await HostPort.spawn({
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    sandboxRelativePath: "tmp/combat_capture",
    pythonPath: `${ROOT}/.venv/bin/python`,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
    env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
  });
  assert.deepEqual(started.pids, [83601]);
  assert.match(started.instanceId, /^n4-instance-1-[a-f0-9]{16}$/);
  const spawnCall = calls.find(([name]) => name === "process.spawn");
  assert.equal(spawnCall[1], `${ROOT}/.venv/bin/python`);
  assert.deepEqual(spawnCall[2], [`${SANDBOX}/web/web_interface.py`]);
  assert.equal(spawnCall[3].shell, false);
  assert.equal(spawnCall[3].cwd, SANDBOX);
  assert.equal(spawnCall[3].env.NEQ_OPEN_BROWSER, "0");
  assert.equal(spawnCall[3].env.NEQ_PLAYER_PASSWORD_VERIFIER, VERIFIER);
  assert.equal(spawnCall[3].env.NEQ_N4_R2_HOST_CONTROLS, "1");
  assert.equal(spawnCall[3].env.NEQ_N4_BOOKING_ID, BOOKING_ID);
  assert.equal(spawnCall[3].env.NEQ_N4_RUN_ID, RUN_ID);
  assert.equal(spawnCall[3].env.NEQ_N4_SOURCE_SHA, "d".repeat(40));
  assert.equal(spawnCall[3].env.NEQ_N4_MANIFEST_SHA256, DIGEST);
  assert.match(
    spawnCall[3].env.NEQ_N4_INSTANCE_ID,
    /^n4-instance-1-[a-f0-9]{16}$/,
  );
  assert.equal(Object.hasOwn(spawnCall[3].env, "N4_REAL_PORTS_ARMED"), false);
  assert.equal(Object.hasOwn(spawnCall[3].env, "NODE_OPTIONS"), false);

  const lane = await HostPort.startSharing({ host: "linux-arm64" });
  assert.match(lane.laneId, /^n4-lane-[a-f0-9]{32}$/);
  const credential = await HostPort.issuePlayerAccess({
    slot: 1,
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    instanceId: started.instanceId,
  });
  assert.deepEqual(credential, {
    kind: "credential-handle",
    handle: `n4-credential-${"11".repeat(16)}`,
  });
  assert.equal(JSON.stringify(credential).includes("one-time-player-secret"), false);
  assert.equal(await HostPort.revokeSharing({
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    instanceId: started.instanceId,
  }), true);

  assert.deepEqual(await HostPort.kill({
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    instanceId: started.instanceId,
    pid: 99999,
  }), { stopped: false });
  assert.deepEqual(await HostPort.kill({
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    instanceId: started.instanceId,
    pid: 83601,
  }), { stopped: true });
  const signalled = calls.filter(([name]) => name === "process.signal");
  assert.deepEqual(signalled, [["process.signal", 83601, "SIGTERM"]]);

  const inspection = await HostPort.inspectTeardown({
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    instanceId: started.instanceId,
    ports: [8360, 8370],
    forbiddenPorts: [8357],
  });
  assert.deepEqual(inspection, {
    port_8360_free: true,
    port_8370_free: true,
    port_8357_touched: false,
  });
  assert.deepEqual(
    calls.filter(([name]) => name === "net.probeLoopbackPort")
      .map(([, port]) => port),
    [8360, 8370],
  );
  assert.equal(calls.some(([name, url]) =>
    name === "net.request" && new URL(url).port === "8357"
  ), false);
});

test("real HostPort uses the exact guarded R2 routes and retains restart ownership", async () => {
  const { sys, calls, state } = createSpySys();
  const { HostPort } = await createPorts(sys);
  const started = await prepareAndSpawnHost(HostPort, { partyShape: "4pc" });
  const baseRequest = {
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    instanceId: started.instanceId,
  };

  const canary = await HostPort.seedCanaries({
    ...baseRequest,
    partyShape: "4pc",
  });
  const snapshot = await HostPort.snapshot(baseRequest);
  const receipt = await HostPort.submitHostAction({
    ...baseRequest,
    action: "/look",
    requestId: "n4-submit-request-1",
  });
  const cut = await HostPort.cutAckNextSubmission(baseRequest);
  assert.deepEqual(canary, {
    kind: "canary-handle",
    handle: "opaque-canary-handle",
  });
  assert.equal(isCanonicalSnapshot(snapshot), true);
  assert.equal(snapshot.instance_id, started.instanceId);
  assert.deepEqual(receipt, {
    accepted: true,
    applied: true,
    duplicate: false,
    busy: false,
    revision_after: 2,
    mutation_count_after: 1,
  });
  assert.deepEqual(cut, { cut: true });

  const hostRequests = calls.filter(([name, url]) => {
    if (name !== "net.request") return false;
    const parsed = new URL(url);
    return [
      "/api/n4/host/snapshot",
      "/api/n4/host/seed-canaries",
      "/api/n4/host/submit-action",
      "/api/n4/host/cut-ack-next-submission",
      "/api/n4/host/restart-owned-server",
    ].includes(parsed.pathname);
  });
  assert.deepEqual(hostRequests.map(([, url]) => new URL(url).pathname), [
    "/api/n4/host/seed-canaries",
    "/api/n4/host/snapshot",
    "/api/n4/host/submit-action",
    "/api/n4/host/snapshot",
    "/api/n4/host/cut-ack-next-submission",
  ]);
  const harnessToken = state.harnessToken;
  for (const [name, url, requestOptions] of hostRequests) {
    const parsed = new URL(url);
    assert.equal(parsed.protocol, "http:");
    assert.equal(parsed.hostname, "127.0.0.1");
    assert.equal(parsed.port, "8360");
    assert.equal(parsed.search, "");
    assert.equal(parsed.hash, "");
    assert.equal(requestOptions.headers.Host, "127.0.0.1:8360");
    assert.equal(requestOptions.headers.Authorization, "[redacted]");
    assert.equal(requestOptions.timeoutMs, 5000);
    const expectedHeaderKeys = requestOptions.method === "GET"
      ? ["Authorization", "Host"]
      : ["Authorization", "Content-Type", "Host"];
    assert.deepEqual(Object.keys(requestOptions.headers).sort(), expectedHeaderKeys);
    if (requestOptions.method === "GET") {
      assert.equal(requestOptions.body, undefined);
      assert.equal(Object.hasOwn(requestOptions.headers, "Content-Type"), false);
      assert.equal(requestOptions.maxResponseBytes, 64 * 1024);
    } else {
      assert.equal(requestOptions.headers["Content-Type"], "application/json");
      const body = JSON.parse(requestOptions.body);
      assert.equal(requestOptions.body, JSON.stringify(body));
      if (parsed.pathname === "/api/n4/host/seed-canaries") {
        assert.deepEqual(Object.keys(body).sort(), ["partyShape", "requestId"]);
        assert.equal(body.partyShape, "4pc");
        assert.equal(requestOptions.maxResponseBytes, 1024);
      } else if (parsed.pathname === "/api/n4/host/submit-action") {
        assert.deepEqual(Object.keys(body).sort(), ["action", "requestId"]);
        assert.equal(body.action, "/look");
        assert.equal(body.requestId, "n4-submit-request-1");
        assert.equal(requestOptions.maxResponseBytes, 1024);
      } else if (parsed.pathname ===
          "/api/n4/host/cut-ack-next-submission") {
        assert.deepEqual(Object.keys(body), ["requestId"]);
        assert.equal(requestOptions.maxResponseBytes, 256);
      }
    }
    assert.equal(name, "net.request");
  }
  assert.equal(JSON.stringify([canary, snapshot, receipt, cut])
    .includes(harnessToken), false);
  assert.equal(JSON.stringify(calls).includes(harnessToken), false);
  assert.equal(state.hostAuthorizationChecks.every(Boolean), true);
  assert.equal(Object.hasOwn(snapshot, "pids"), false);
  assert.equal(Object.hasOwn(snapshot, "canary_markers"), false);
  assert.equal(calls.some(([name, url]) =>
    name === "net.request" && new URL(url).port === "8357"
  ), false);
  assert.deepEqual(
    calls.filter(([name]) => name === "net.probeLoopbackPort")
      .map(([, port]) => port)
      .filter((port) => port === 8357),
    [],
  );

  await assert.rejects(
    HostPort.cutAckNextSubmission(baseRequest),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.filter(([name, url]) =>
    name === "net.request" &&
    new URL(url).pathname === "/api/n4/host/cut-ack-next-submission"
  ).length, 1);

  const restarted = await HostPort.restartOwnedServer({
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    pythonPath: `${ROOT}/.venv/bin/python`,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
    env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
    instanceId: started.instanceId,
    ownedPids: started.pids,
  });
  assert.equal(restarted.instanceId === started.instanceId, false);
  assert.deepEqual(restarted.pids, [83602]);
  assert.deepEqual(restarted.stoppedPids, [83601]);
  const restartRequest = calls.find(([name, url, requestOptions]) =>
    name === "net.request" &&
    new URL(url).pathname === "/api/n4/host/restart-owned-server" &&
    requestOptions?.method === "POST"
  );
  assert.ok(restartRequest);
  assert.deepEqual(Object.keys(JSON.parse(restartRequest[2].body)).sort(), [
    "instanceId",
    "requestId",
  ]);
  assert.equal(JSON.parse(restartRequest[2].body).instanceId, started.instanceId);
  assert.equal(calls.filter(([name]) => name === "fs.rename").length, 1);
  assert.equal(calls.filter(([name, url]) =>
    name === "net.request" && new URL(url).port === "8357"
  ).length, 0);
});

test("real HostPort refuses wrong run, booking, instance, and stale PID ownership", async () => {
  const { sys, calls } = createSpySys();
  const { HostPort } = await createPorts(sys);
  const callsBeforeInvalidPrepare = calls.length;
  const prepareRequest = {
    runId: `${RUN_ID}-wrong`,
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: "n4-capture-arena-seed-v1",
    repositoryRoot: ROOT,
    sandboxRoot: SANDBOX,
    sandboxRelativePath: "tmp/combat_capture",
    pythonPath: `${ROOT}/.venv/bin/python`,
    hostPort: 8360,
    playerPort: 8370,
    openBrowser: false,
  };
  await assert.rejects(
    HostPort.prepareIsolatedCopy(prepareRequest),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.length, callsBeforeInvalidPrepare);
  const callsBeforeWrongBooking = calls.length;
  await assert.rejects(
    createPorts(sys, { bookingId: "booking-wrong" }),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.length, callsBeforeWrongBooking);
  const started = await prepareAndSpawnHost(HostPort);
  const base = {
    host: "linux-arm64",
    sandboxRoot: SANDBOX,
    instanceId: started.instanceId,
  };
  await assert.rejects(
    HostPort.snapshot({ ...base, instanceId: "n4-instance-not-owned" }),
    { code: "live_adapters_unavailable" },
  );
  await assert.rejects(
    HostPort.seedCanaries({
      ...base,
      partyShape: "1pc",
      runId: RUN_ID,
    }),
    { code: "live_adapters_unavailable" },
  );
  await assert.rejects(
    HostPort.restartOwnedServer({
      host: "linux-arm64",
      sandboxRoot: SANDBOX,
      pythonPath: `${ROOT}/.venv/bin/python`,
      hostPort: 8360,
      playerPort: 8370,
      openBrowser: false,
      env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
      instanceId: started.instanceId,
      ownedPids: [99999],
    }),
    { code: "live_adapters_unavailable" },
  );
  await assert.rejects(
    HostPort.restartOwnedServer({
      host: "linux-arm64",
      sandboxRoot: SANDBOX,
      pythonPath: `${ROOT}/.venv/bin/python`,
      hostPort: 8357,
      playerPort: 8370,
      openBrowser: false,
      env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
      instanceId: started.instanceId,
      ownedPids: started.pids,
    }),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.filter(([name, url]) => {
    if (name !== "net.request") return false;
    return [
      "/api/n4/host/snapshot",
      "/api/n4/host/seed-canaries",
      "/api/n4/host/restart-owned-server",
    ].includes(new URL(url).pathname);
  }).length, 0);
  assert.equal(calls.filter(([name]) => name === "process.signal").length, 0);
});

test("real HostPort restart refuses booking, run, manifest, source, and instance identity drift", async (t) => {
  const bindings = [
    ["booking_id", "booking-other"],
    ["run_id", `${RUN_ID}-other`],
    ["manifest_sha256", "b".repeat(64)],
    ["source_sha", "c".repeat(40)],
    ["instance_id", "n4-instance-forged"],
  ];
  for (const [field, value] of bindings) {
    await t.test(field, async () => {
      const { sys, calls, state } = createSpySys();
      const { HostPort } = await createPorts(sys);
      const started = await prepareAndSpawnHost(HostPort);
      state.hostControlBindings[field] = value;
      await assert.rejects(
        HostPort.restartOwnedServer({
          host: "linux-arm64",
          sandboxRoot: SANDBOX,
          pythonPath: `${ROOT}/.venv/bin/python`,
          hostPort: 8360,
          playerPort: 8370,
          openBrowser: false,
          env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
          instanceId: started.instanceId,
          ownedPids: started.pids,
        }),
        { code: "live_adapters_unavailable" },
      );
      assert.equal(calls.filter(([name, url]) =>
        name === "net.request" &&
        new URL(url).pathname === "/api/n4/host/restart-owned-server"
      ).length, 1);
      assert.equal(calls.filter(([name]) => name === "process.signal").length, 0);
      assert.equal(calls.filter(([name]) => name === "process.spawn").length, 1);
    });
  }
});

test("real HostPort enforces the D16 canary-handle byte and length bounds", async () => {
  const { sys, calls } = createSpySys({
    hostControlResponses: {
      "/api/n4/host/seed-canaries": {
        statusCode: 200,
        headers: { "content-type": "application/json" },
        body: sortedJson({
          kind: "canary-handle",
          handle: "x".repeat(129),
        }),
      },
    },
  });
  const { HostPort } = await createPorts(sys);
  const started = await prepareAndSpawnHost(HostPort);
  await assert.rejects(
    HostPort.seedCanaries({
      host: "linux-arm64",
      sandboxRoot: SANDBOX,
      instanceId: started.instanceId,
      partyShape: "1pc",
    }),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.filter(([name, url]) =>
    name === "net.request" &&
    new URL(url).pathname === "/api/n4/host/seed-canaries"
  ).length, 1);
});

test("real HostPort rejects non-loopback targets without invoking an HTTP client", async () => {
  let requestCalls = 0;
  const inertClient = {
    request() {
      requestCalls += 1;
      throw new Error("inert client must not be called");
    },
  };
  const sys = createNodeRealPortsSys({
    httpClient: inertClient,
    httpsClient: inertClient,
    resolveHost: async () => [],
  });
  await assert.rejects(
    sys.net.request(
      "http://192.0.2.4:8360/api/n4/host/snapshot",
      {
        method: "GET",
        headers: { Host: "192.0.2.4:8360" },
        timeoutMs: 1000,
        maxResponseBytes: 256,
      },
    ),
    { message: "request_contract_invalid" },
  );
  assert.equal(requestCalls, 0);
});

test("real HostPort refuses a harness token without exact private-file mode", async () => {
  const { sys, calls } = createSpySys({ privateHarnessFileMode: 0o640 });
  const { HostPort } = await createPorts(sys);
  await assert.rejects(
    prepareAndSpawnHost(HostPort),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.filter(([name]) => name === "process.spawn").length, 0);
  assert.equal(calls.filter(([name, url]) =>
    name === "net.request" &&
    [
      "/api/n4/host/snapshot",
      "/api/n4/host/seed-canaries",
      "/api/n4/host/submit-action",
      "/api/n4/host/cut-ack-next-submission",
      "/api/n4/host/restart-owned-server",
    ].includes(new URL(url).pathname)
  ).length, 0);
});

test("real HostPort rejects redirects, oversized and malformed R2 responses", async (t) => {
  const cases = [
    {
      name: "redirect",
      response: {
        statusCode: 302,
        headers: {
          "content-type": "application/json",
          location: "http://127.0.0.1:8360/api/n4/host/elsewhere",
        },
        body: "{}",
      },
    },
    {
      name: "oversized",
      response: {
        statusCode: 200,
        headers: { "content-type": "application/json" },
        body: "x".repeat(64 * 1024 + 1),
      },
    },
    {
      name: "malformed-json",
      response: {
        statusCode: 200,
        headers: { "content-type": "application/json" },
        body: "{",
      },
    },
    {
      name: "missing-content-type",
      response: {
        statusCode: 200,
        headers: {},
        body: "{}",
      },
    },
    {
      name: "noncanonical-json",
      response: {
        statusCode: 200,
        headers: { "content-type": "application/json" },
        body: "{ }",
      },
    },
  ];
  for (const item of cases) {
    await t.test(item.name, async () => {
      const { sys, calls } = createSpySys({
        hostControlResponses: {
          "/api/n4/host/snapshot": item.response,
        },
      });
      const { HostPort } = await createPorts(sys);
      const started = await prepareAndSpawnHost(HostPort);
      await assert.rejects(
        HostPort.snapshot({
          host: "linux-arm64",
          sandboxRoot: SANDBOX,
          instanceId: started.instanceId,
        }),
        { code: "live_adapters_unavailable" },
      );
      const snapshotCalls = calls.filter(([name, url]) =>
        name === "net.request" &&
        new URL(url).pathname === "/api/n4/host/snapshot"
      );
      assert.equal(snapshotCalls.length, 1);
      assert.equal(snapshotCalls[0][2].maxResponseBytes, 64 * 1024);
    });
  }
});

test("real HostPort requires guarded snapshot confirmation before cutting acknowledgements", async (t) => {
  const deniedCases = [
    { name: "process-start flag missing", settings: { hostControlsDisabled: true } },
    { name: "validated copy identity missing", settings: { copyIdentityInvalid: true } },
  ];
  for (const item of deniedCases) {
    await t.test(item.name, async () => {
      const { sys, calls, state } = createSpySys(item.settings);
      const { HostPort } = await createPorts(sys);
      const started = await prepareAndSpawnHost(HostPort);
      await assert.rejects(
        HostPort.cutAckNextSubmission({
          host: "linux-arm64",
          sandboxRoot: SANDBOX,
          instanceId: started.instanceId,
        }),
        { code: "live_adapters_unavailable" },
      );
      assert.equal(state.hostAuthorizationChecks.length, 1);
      assert.equal(calls.filter(([name, url]) =>
        name === "net.request" &&
        new URL(url).pathname === "/api/n4/host/cut-ack-next-submission"
      ).length, 0);
    });
  }

  await t.test("forged guard fields are not accepted as identity confirmation", async () => {
    const { sys, calls } = createSpySys({
      hostControlResponses: {
        "/api/n4/host/snapshot": ({ state }) => ({
          statusCode: 200,
          headers: { "content-type": "application/json" },
          body: sortedJson({
            ...fakeSnapshot(state.instanceId),
            copy_identity_valid: true,
            process_start_enabled: true,
          }),
        }),
      },
    });
    const { HostPort } = await createPorts(sys);
    const started = await prepareAndSpawnHost(HostPort);
    await assert.rejects(
      HostPort.cutAckNextSubmission({
        host: "linux-arm64",
        sandboxRoot: SANDBOX,
        instanceId: started.instanceId,
      }),
      { code: "live_adapters_unavailable" },
    );
    assert.equal(calls.filter(([name, url]) =>
      name === "net.request" &&
      new URL(url).pathname === "/api/n4/host/cut-ack-next-submission"
    ).length, 0);
  });

  for (const [name, response] of [
    [
      "extra cut response fields",
      {
        statusCode: 200,
        headers: { "content-type": "application/json" },
        body: '{"cut":true,"instance_id":"forged"}',
      },
    ],
    [
      "false cut confirmation",
      {
        statusCode: 200,
        headers: { "content-type": "application/json" },
        body: '{"cut":false}',
      },
    ],
  ]) {
    await t.test(name, async () => {
      const { sys, calls } = createSpySys({
        hostControlResponses: {
          "/api/n4/host/cut-ack-next-submission": response,
        },
      });
      const { HostPort } = await createPorts(sys);
      const started = await prepareAndSpawnHost(HostPort);
      await assert.rejects(
        HostPort.cutAckNextSubmission({
          host: "linux-arm64",
          sandboxRoot: SANDBOX,
          instanceId: started.instanceId,
        }),
        { code: "live_adapters_unavailable" },
      );
      assert.equal(calls.filter(([name, url]) =>
        name === "net.request" &&
        new URL(url).pathname === "/api/n4/host/snapshot"
      ).length, 1);
      assert.equal(calls.filter(([name, url]) =>
        name === "net.request" &&
        new URL(url).pathname === "/api/n4/host/cut-ack-next-submission"
      ).length, 1);
    });
  }
});

test("real TunnelPort verifies its pinned executable, exact route, bounded recovery, and public teardown", async () => {
  const { sys, calls } = createSpySys({
    listenPlayerPort: true,
    publicNetworkFailureCode: "ECONNREFUSED",
  });
  const { TunnelPort } = await createPorts(sys, { targetUrl: TARGET_URL });
  const started = await TunnelPort.start({
    host: "linux-arm64",
    runId: RUN_ID,
    localPort: 8360,
    playerPort: 8370,
    targetHostname: TUNNEL_HOSTNAME,
  });
  assert.deepEqual(started, {
    started: true,
    url: `https://${TUNNEL_HOSTNAME}`,
    hostname: TUNNEL_HOSTNAME,
  });
  await assert.rejects(
    TunnelPort.waitRecovered({
      host: "linux-arm64",
      runId: RUN_ID,
      deadlineMonotonic: 70,
      maxSeconds: 60,
    }),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.filter(([name, , args]) =>
    name === "process.spawn" && args[0] === "serve"
  ).length, 1);

  const startCall = calls.find(([name, , args]) =>
    name === "process.spawn" && args[0] === "serve"
  );
  assert.notEqual(startCall[1], OPENTUNNEL_SOURCE_PATH);
  assert.match(
    startCall[1],
    new RegExp(`^${ROOT}/tmp/n4r-[a-f0-9]{16}/opentunnel/opentunnel-[a-f0-9]{16}$`),
  );
  assert.deepEqual(startCall[2].slice(0, 2), ["serve", "--profile"]);
  assert.match(startCall[2][2], /^n4-[a-f0-9]{16}$/);
  assert.equal(startCall[3].shell, false);
  assert.equal(startCall[3].cwd, SANDBOX);
  assert.equal(startCall[3].env.N4_REAL_PORTS_ARMED, undefined);
  assert.equal(startCall[3].env.TMPDIR.startsWith(`${ROOT}/tmp/`), true);
  assert.equal(startCall[3].env.XDG_CONFIG_HOME.startsWith(`${ROOT}/tmp/`), true);
  assert.equal(Object.hasOwn(startCall[3].env, "NODE_OPTIONS"), false);

  const configWrite = calls.find(([name, path]) =>
    name === "fs.writeFile" && String(path).endsWith(".toml")
  );
  assert.match(configWrite[2], /"neq-n4-tunnel" = "127\.0\.0\.1:8370"/);
  assert.doesNotMatch(configWrite[2], /8357|8360/);
  const stagedExecutableWrite = calls.find(([name, path]) =>
    name === "fs.writeFile" && path === startCall[1]
  );
  assert.ok(stagedExecutableWrite);
  assert.equal(
    new TextDecoder().decode(stagedExecutableWrite[2]),
    "pinned-opentunnel-binary",
  );
  assert.deepEqual(stagedExecutableWrite[3], { flag: "wx", mode: 0o500 });
  assert.equal(calls.filter(([name, path]) =>
    name === "fs.readFileBounded" && path === OPENTUNNEL_SOURCE_PATH
  ).length, 1);
  assert.equal(calls.filter(([name, path]) =>
    name === "fs.readFileBounded" && path === startCall[1]
  ).length >= 2, true);
  const initialStatus = await TunnelPort.companionStatus({
    host: "linux-arm64",
    runId: RUN_ID,
  });
  assert.equal(initialStatus.ready, true);
  assert.equal(initialStatus.matchingCandidates, 1);
  assert.equal(initialStatus.result, "target_verified");
  assert.match(initialStatus.identityHash, /^[a-f0-9]{64}$/);
  const identityHash = initialStatus.identityHash;
  assert.deepEqual(await TunnelPort.interruptOwnedCompanion({
    host: "linux-arm64",
    runId: RUN_ID,
    maxSeconds: 60,
    expectedIdentityHash: identityHash,
  }), { signalSent: true });
  const now = await sys.clock.monotonic();
  assert.deepEqual(await TunnelPort.waitRecovered({
    host: "linux-arm64",
    runId: RUN_ID,
    deadlineMonotonic: now + 60,
    maxSeconds: 60,
  }), { recovered: true });
  assert.deepEqual(await TunnelPort.stopOwned({
    host: "linux-arm64",
    runId: RUN_ID,
  }), { stopped: true });
  const proof = await TunnelPort.provePublicUrlUnreachable({
    hostname: TUNNEL_HOSTNAME,
    host: "linux-arm64",
    runId: RUN_ID,
  });
  assert.equal(proof.unreachable, true);
  assert.match(proof.proofSha256, /^[a-f0-9]{64}$/);
  assert.deepEqual(
    calls.filter(([name]) => name === "process.signal")
      .map(([, pidValue, signal]) => [pidValue, signal]),
    [[83601, "SIGKILL"], [83602, "SIGTERM"]],
  );
  assert.equal(calls.some(([name, url]) =>
    name === "net.request" && new URL(url).port === "8357"
  ), false);
});

test("real TunnelPort refuses a pinned-digest mismatch before spawning", async () => {
  const { sys, calls } = createSpySys({
    listenPlayerPort: true,
    pinnedExecutableText: "tampered-opentunnel-binary",
  });
  const { TunnelPort } = await createPorts(sys);
  await assert.rejects(
    TunnelPort.start({
      host: "linux-arm64",
      runId: RUN_ID,
      localPort: 8360,
      playerPort: 8370,
      targetHostname: TUNNEL_HOSTNAME,
    }),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.some(([name]) => name === "process.spawn"), false);
  assert.equal(calls.some(([name]) => name === "process.runBounded"), false);
});

test("real TunnelPort executes only the private staged bytes after source replacement", async () => {
  const { sys, calls, state } = createSpySys({
    listenPlayerPort: true,
    replaceExecutableAfterRead: true,
  });
  const { TunnelPort } = await createPorts(sys);
  await TunnelPort.start({
    host: "linux-arm64",
    runId: RUN_ID,
    localPort: 8360,
    playerPort: 8370,
    targetHostname: TUNNEL_HOSTNAME,
  });
  assert.equal(state.sourceReplaced, true);
  const tunnelSpawn = calls.find(([name, , args]) =>
    name === "process.spawn" && args[0] === "serve"
  );
  assert.ok(tunnelSpawn);
  assert.notEqual(tunnelSpawn[1], OPENTUNNEL_SOURCE_PATH);
  const stagedWrite = calls.find(([name, path]) =>
    name === "fs.writeFile" && path === tunnelSpawn[1]
  );
  assert.ok(stagedWrite);
  assert.equal(
    new TextDecoder().decode(stagedWrite[2]),
    "pinned-opentunnel-binary",
  );
  assert.deepEqual(stagedWrite[3], { flag: "wx", mode: 0o500 });
  assert.deepEqual(await TunnelPort.stopOwned({
    host: "linux-arm64",
    runId: RUN_ID,
  }), { stopped: true });
});

test("real TunnelPort fails closed when the current platform has no sourced pin", async () => {
  const { sys, calls } = createSpySys({ hostLane: "freebsd-arm64" });
  const { TunnelPort } = await createPorts(sys);
  await assert.rejects(
    TunnelPort.start({
      host: "freebsd-arm64",
      runId: RUN_ID,
      localPort: 8360,
      playerPort: 8370,
      targetHostname: TUNNEL_HOSTNAME,
    }),
    { code: "real_port_method_unimplemented" },
  );
  assert.deepEqual(calls, []);
});

test("real TunnelPort refuses target mismatch before accepting a route and cleans only its own process", async () => {
  const { sys, calls } = createSpySys({
    listenPlayerPort: true,
    routeHostname: "unexpected-host.relay.opentunnel.xyz",
  });
  const { TunnelPort } = await createPorts(sys, { targetUrl: TARGET_URL });
  await assert.rejects(
    TunnelPort.start({
      host: "linux-arm64",
      runId: RUN_ID,
      localPort: 8360,
      playerPort: 8370,
      targetHostname: TUNNEL_HOSTNAME,
    }),
    { code: "tunnel_target_mismatch" },
  );
  assert.deepEqual(
    calls.filter(([name]) => name === "process.signal")
      .map(([, pidValue, signal]) => [pidValue, signal]),
    [[83601, "SIGTERM"]],
  );
  assert.equal(calls.some(([name]) => name === "net.request"), false);
});

test("real TunnelPort leaves a pre-existing identity directory untouched", async () => {
  const identityHash = createHash("sha256")
    .update(`${BOOKING_ID}\n${RUN_ID}\n${TUNNEL_HOSTNAME}\n`)
    .digest("hex");
  const existingTunnelRoot = `${ROOT}/tmp/n4t-${identityHash.slice(0, 16)}`;
  const { sys, calls } = createSpySys({
    listenPlayerPort: true,
    existingTunnelRoot,
  });
  const { TunnelPort } = await createPorts(sys);
  await assert.rejects(
    TunnelPort.start({
      host: "linux-arm64",
      runId: RUN_ID,
      localPort: 8360,
      playerPort: 8370,
      targetHostname: TUNNEL_HOSTNAME,
    }),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(calls.some(([name, path]) =>
    name === "fs.removeTree" && path === existingTunnelRoot
  ), false);
  assert.equal(calls.some(([name]) => name === "process.spawn"), false);
});

test("real ProviderPort requires explicit route-bound identity; player and handoff ports remain closed", async () => {
  const { sys } = createSpySys();
  const ports = await createPorts(sys);
  await assert.rejects(
    ports.ProviderPort.identity({ approvedRoute: "approved-route" }),
    { code: "live_adapters_unavailable" },
  );
  await assert.rejects(
    ports.HostPort.snapshot(),
    { code: "live_adapters_unavailable" },
  );
  await assert.rejects(
    ports.PlayerPort.identity(),
    { code: "external_client_agent_unavailable" },
  );
  await assert.rejects(
    ports.ExternalClientHandoffPort.requestLane({
      targetUrl: TARGET_URL,
      laneId: "n4-lane-test",
    }),
    { code: "external_client_agent_unavailable" },
  );

  const explicit = await createPorts(sys, {
    providerIdentity: {
      approvedRoute: "approved-route",
      model: "reviewed-model",
      provider: "reviewed-provider",
    },
  });
  assert.deepEqual(await explicit.ProviderPort.identity({
    approvedRoute: "approved-route",
  }), {
    model: "reviewed-model",
    provider: "reviewed-provider",
  });
  await assert.rejects(
    explicit.ProviderPort.identity({ approvedRoute: "other-route" }),
    { code: "live_adapters_unavailable" },
  );
  const secretLike = await createPorts(sys, {
    providerIdentity: {
      approvedRoute: "approved-route",
      model: "reviewed-model token=private",
      provider: "reviewed-provider",
    },
  });
  await assert.rejects(
    secretLike.ProviderPort.identity({ approvedRoute: "approved-route" }),
    { code: "live_adapters_unavailable" },
  );
});

test("real-port arming refuses missing, mismatched, and test-environment authorization before sys I/O", async () => {
  const { sys, calls } = createSpySys();
  for (const selected of [
    {
      ...sys,
      env: { ...sys.env, N4_REAL_PORTS_ARMED: "wrong-booking" },
    },
    {
      ...sys,
      runtime: { ...sys.runtime, isTestEnvironment: () => true },
    },
  ]) {
    await assert.rejects(
      createPorts(selected),
      { code: "live_adapters_unavailable" },
    );
  }
  assert.deepEqual(calls, []);
});
