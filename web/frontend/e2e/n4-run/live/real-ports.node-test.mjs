// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import test from "node:test";

import { REPOSITORY_ROOT } from "../run-gate-test-fixtures.mjs";
import { N4_REAL_PORTS_FACTORY_TOKEN } from "./real-ports-guards.mjs";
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

function createSpySys(options = {}) {
  const calls = [];
  const files = new Map();
  const state = { sourceReplaced: false };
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
        calls.push(["fs.writeFile", path, contents, writeOptions]);
        const bytes = typeof contents === "string"
          ? new TextEncoder().encode(contents)
          : new Uint8Array(contents);
        files.set(path, bytes);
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
        calls.push(["net.request", url, options]);
        if (url.startsWith("https://") &&
            typeof options.publicNetworkFailureCode === "string") {
          const error = new Error("synthetic network failure");
          error.code = options.publicNetworkFailureCode;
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
      if (url.startsWith("https://")) {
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
} = {}) {
  return createRealPorts({
    bookingId: BOOKING_ID,
    runId: RUN_ID,
    repositoryRoot: ROOT,
    targetUrl,
    manifest: { model_provider_route: "approved-route" },
    ...(providerIdentity === undefined ? {} : { providerIdentity }),
  }, {
    sys,
    factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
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

function readPythonOpenTunnelPins() {
  const pythonPath = process.env.N4_GATE_TEST_PYTHON ??
    resolve(REPOSITORY_ROOT, ".venv", "bin", "python");
  const script = [
    "import json",
    "from pathlib import Path",
    "from scripts.network_packaging.manifest import load_pinned_manifest",
    "manifest = load_pinned_manifest(Path('packaging/opentunnel-v0.6.2.manifest.json'))",
    "print(json.dumps({key: {'relativePath': pin.runtime_path, 'sha256': pin.sha256} for key, pin in sorted(manifest.platforms.items())}, sort_keys=True))",
  ].join("; ");
  const result = spawnSync(
    pythonPath,
    ["-c", script],
    {
      cwd: REPOSITORY_ROOT,
      env: {
        PATH: process.env.PATH ?? "",
        PYTHONPATH: REPOSITORY_ROOT,
        PYTHONDONTWRITEBYTECODE: "1",
        PYTHONNOUSERSITE: "1",
      },
      encoding: "utf8",
      maxBuffer: 16 * 1024,
      shell: false,
      timeout: 10_000,
    },
  );
  assert.equal(result.error, undefined, result.error?.message);
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout.trim());
}

test("OpenTunnel pins and relative paths match the Python-validated source manifest", () => {
  const javascriptPins = parseJavaScriptOpenTunnelPins();
  const pythonPins = readPythonOpenTunnelPins();
  assert.deepEqual(Object.keys(javascriptPins).sort(), [
    "linux-arm64",
    "macos-arm64",
  ]);
  assert.deepEqual({
    "darwin-arm64": javascriptPins["macos-arm64"],
    "linux-arm64": javascriptPins["linux-arm64"],
  }, pythonPins);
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
  assert.match(started.instanceId, /^n4-instance-83601-[a-f0-9]{16}$/);
  const spawnCall = calls.find(([name]) => name === "process.spawn");
  assert.equal(spawnCall[1], `${ROOT}/.venv/bin/python`);
  assert.deepEqual(spawnCall[2], [`${SANDBOX}/web/web_interface.py`]);
  assert.equal(spawnCall[3].shell, false);
  assert.equal(spawnCall[3].cwd, SANDBOX);
  assert.equal(spawnCall[3].env.NEQ_OPEN_BROWSER, "0");
  assert.equal(spawnCall[3].env.NEQ_PLAYER_PASSWORD_VERIFIER, VERIFIER);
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
    name === "net.request" && String(url).includes(":8357")
  ), false);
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
    name === "net.request" && String(url).includes(":8357")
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
    { code: "real_port_method_unimplemented" },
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
