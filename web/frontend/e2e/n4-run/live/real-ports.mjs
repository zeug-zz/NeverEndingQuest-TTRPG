// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { isAbsolute, join, resolve } from "node:path";

import {
  isCanaryHandle,
  isCanonicalSnapshot,
  isSubmissionReceipt,
  N4RunError,
} from "../contracts.mjs";
import {
  LIVE_PORT_CONTRACTS,
} from "./ports.contract.mjs";
import { assertN4SandboxPath } from "./host-controller.mjs";
import {
  REAL_PORTS_LIMITS,
  assertRealPortsArmed,
  makeSafeEnvironment,
  verifyPinnedDigest,
  withRealPortTimeout,
} from "./real-ports-guards.mjs";
import { createNodeRealPortsSys } from "./real-ports-sys.mjs";
import { isPublicDnsHostname } from "./public-host.mjs";
import {
  createRealExternalClientPorts,
  isValidRealExternalClientBooking,
} from "./real-external-client.mjs";
import { resolveVerifierInterpreter } from "./verifier-interpreter.mjs";

const FIXTURE_ID = "n4-capture-arena-seed-v1";
const HOST_PORT = 8360;
const PLAYER_PORT = 8370;
const FORBIDDEN_PORT = 8357;
const SANDBOX_RELATIVE_PATH = "tmp/combat_capture";
const HOST_LANES = new Set(["linux-arm64", "macos-arm64"]);
const RUN_ID_PATTERN =
  /^n4-20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3])[0-5]\d[0-5]\dZ-[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/;
const VERIFIER_PATTERN =
  /^neq-scrypt\$v1\$32768\$8\$1\$[a-f0-9]{32}\$[a-f0-9]{64}$/;
const HOST_UNAVAILABLE_CODE = "live_adapters_unavailable";
const PROCESS_STOP_TIMEOUT_MS = 5000;
const PROCESS_KILL_TIMEOUT_MS = 2000;
const HOST_CONTROL_TIMEOUT_MS = 5000;
const HOST_CONTROL_MAX_BYTES = 64 * 1024;
const HOST_CONTROL_ROUTES = Object.freeze({
  seedCanaries: "/api/n4/host/seed-canaries",
  snapshot: "/api/n4/host/snapshot",
  submitHostAction: "/api/n4/host/submit-action",
  cutAckNextSubmission: "/api/n4/host/cut-ack-next-submission",
  restartOwnedServer: "/api/n4/host/restart-owned-server",
});
const STARTUP_TIMEOUT_SECONDS = 25;
const STARTUP_POLL_SECONDS = 0.25;
const TUNNEL_START_TIMEOUT_SECONDS = 25;
const TUNNEL_STATUS_TIMEOUT_MS = 5000;
const TUNNEL_PROBE_TIMEOUT_MS = 3000;
const BASE_ENV_KEYS = Object.freeze([
  "HOME",
  "LANG",
  "LC_ALL",
  "LC_CTYPE",
  "PATH",
  "TEMP",
  "TMP",
  "TMPDIR",
]);
const HOST_CONTROL_ENV_KEYS = Object.freeze([
  "NEQ_N4_R2_HOST_CONTROLS",
  "NEQ_N4_BOOKING_ID",
  "NEQ_N4_RUN_ID",
  "NEQ_N4_SOURCE_SHA",
  "NEQ_N4_MANIFEST_SHA256",
  "NEQ_N4_INSTANCE_ID",
]);
const TUNNEL_ENV_KEYS = Object.freeze([
  ...BASE_ENV_KEYS,
  "XDG_CONFIG_HOME",
  "XDG_DATA_HOME",
  "XDG_STATE_HOME",
  "XDG_RUNTIME_DIR",
]);
const OPENTUNNEL_PINS = Object.freeze({
  "linux-arm64": Object.freeze({
    relativePath: "runtime/opentunnel/v0.6.2/opentunnel-linux-arm64/opentunnel",
    sha256: "7876ca698377c11b56781e5577258aa6b73ae763a062fbcdebfa14df2d9edac1",
  }),
  "macos-arm64": Object.freeze({
    relativePath: "runtime/opentunnel/v0.6.2/opentunnel-darwin-arm64/opentunnel",
    sha256: "39991ec74bc79e13917d5e7bc309870f7925d364808b33ec535fef2fc29eeaf8",
  }),
});
const SEEDER_SUCCESS =
  "[PASS] installed tree unchanged; sandbox ready at tmp/combat_capture";

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function safeText(value, max = 256) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= max &&
    /^[\x20-\x7e]+$/.test(value);
}

function safeProviderLabel(value) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= 128 &&
    /^[A-Za-z0-9][A-Za-z0-9._:/+-]*$/.test(value);
}

function digest(value) {
  return typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
}

function hostLane(sys) {
  const lane = sys?.runtime?.hostLane?.();
  return HOST_LANES.has(lane) ? lane : null;
}

function unavailable() {
  return new N4RunError(HOST_UNAVAILABLE_CODE);
}

function methodUnimplemented() {
  return new N4RunError("real_port_method_unimplemented");
}

function openTunnelPin(host) {
  if (typeof host !== "string" || !Object.hasOwn(OPENTUNNEL_PINS, host)) {
    throw methodUnimplemented();
  }
  const selectedPin = OPENTUNNEL_PINS[host];
  if (!exactKeys(selectedPin, ["relativePath", "sha256"]) ||
      !digest(selectedPin.sha256) ||
      typeof selectedPin.relativePath !== "string" ||
      selectedPin.relativePath.startsWith("/") ||
      selectedPin.relativePath.split("/").some((part) =>
        part === "" || part === "." || part === ".."
      )) {
    throw methodUnimplemented();
  }
  return selectedPin;
}

function textBytes(value) {
  return new TextEncoder().encode(value);
}

function randomHex(sys, byteCount = 16) {
  const bytes = sys.crypto.randomBytes(byteCount);
  if (!(bytes instanceof Uint8Array) || bytes.byteLength !== byteCount) {
    throw unavailable();
  }
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function randomBase64Url(sys, byteCount = 32) {
  const bytes = sys.crypto.randomBytes(byteCount);
  if (!(bytes instanceof Uint8Array) || bytes.byteLength !== byteCount) {
    throw unavailable();
  }
  const alphabet =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
  let encoded = "";
  for (let offset = 0; offset < bytes.length; offset += 3) {
    const first = bytes[offset];
    const second = bytes[offset + 1] ?? 0;
    const third = bytes[offset + 2] ?? 0;
    const value = (first << 16) | (second << 8) | third;
    encoded += alphabet[(value >>> 18) & 63];
    encoded += alphabet[(value >>> 12) & 63];
    if (offset + 1 < bytes.length) encoded += alphabet[(value >>> 6) & 63];
    if (offset + 2 < bytes.length) encoded += alphabet[value & 63];
  }
  return encoded;
}

function canonicalJson(value) {
  if (Array.isArray(value)) {
    return `[${value.map(canonicalJson).join(",")}]`;
  }
  if (isRecord(value)) {
    return `{${Object.keys(value).sort().map((key) =>
      `${JSON.stringify(key)}:${canonicalJson(value[key])}`
    ).join(",")}}`;
  }
  const encoded = JSON.stringify(value);
  if (encoded === undefined) throw unavailable();
  return encoded;
}

function parseHostControlResponse(response, maxBytes) {
  if (!isRecord(response) ||
      !Number.isSafeInteger(response.statusCode) ||
      response.statusCode !== 200 ||
      typeof response.body !== "string" ||
      textBytes(response.body).byteLength > maxBytes ||
      !isRecord(response.headers) ||
      response.headers["content-type"] !== "application/json") {
    throw newPortError();
  }
  let body;
  try {
    body = JSON.parse(response.body);
  } catch {
    throw newPortError();
  }
  if (!isRecord(body) || canonicalJson(body) !== response.body) {
    throw newPortError();
  }
  return body;
}

function rootPaths(repositoryRoot) {
  const root = resolve(repositoryRoot);
  if (!isAbsolute(repositoryRoot) ||
      repositoryRoot !== root ||
      root === "/tmp" ||
      root.startsWith("/tmp/") ||
      root.split("/").includes("..")) {
    throw new N4RunError("evidence_path_invalid");
  }
  const sandboxRoot = assertN4SandboxPath(root);
  return Object.freeze({
    root,
    tmpRoot: join(root, "tmp"),
    sandboxRoot,
    pythonPath: resolve(root, ".venv", "bin", "python"),
  });
}

function parseResponse(response) {
  if (!isRecord(response) ||
      !Number.isSafeInteger(response.statusCode) ||
      typeof response.body !== "string" ||
      response.body.length > 64 * 1024) {
    throw unavailable();
  }
  let body;
  try {
    body = JSON.parse(response.body);
  } catch {
    throw unavailable();
  }
  if (!isRecord(body)) throw unavailable();
  return { statusCode: response.statusCode, body };
}

function newPortError() {
  return new N4RunError(HOST_UNAVAILABLE_CODE);
}

function createClockPort(sys) {
  return Object.freeze({
    async nowUtc() {
      const value = await sys.clock.nowUtc();
      if (typeof value !== "string" ||
          !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value) ||
          !Number.isFinite(Date.parse(value)) ||
          new Date(Date.parse(value)).toISOString().replace(".000Z", "Z") !== value) {
        throw newPortError();
      }
      return value;
    },
    async monotonic() {
      const value = await sys.clock.monotonic();
      if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
        throw newPortError();
      }
      return value;
    },
    async sleep(seconds) {
      if (typeof seconds !== "number" ||
          !Number.isFinite(seconds) ||
          seconds < 0 ||
          seconds > 60) {
        throw newPortError();
      }
      return sys.clock.sleep(seconds);
    },
  });
}

function createRealHostPort(sys, input, rootInfo) {
  const pidRegistry = new Map();
  const credentials = new Map();
  let runId = null;
  let selectedHost = null;
  let fixtureId = null;
  let fixtureSha256 = null;
  let prepared = false;
  let server = null;
  let sharingStarted = false;
  let hostHarnessToken = null;
  let activeOwnerKey = null;
  let pendingInstanceId = null;
  let instanceSequence = 0;
  let requestSequence = 0;
  let cutAttempted = false;
  let restartAttempted = false;

  const ownerKey = (instanceId) =>
    `${input.bookingId}:${runId}:${instanceId}`;
  const rootPathSet = new Set([
    rootInfo.root,
    rootInfo.tmpRoot,
    rootInfo.sandboxRoot,
  ]);

  function nextInstanceId() {
    instanceSequence += 1;
    return `n4-instance-${instanceSequence}-${randomHex(sys, 8)}`;
  }

  function nextRequestId(label) {
    requestSequence += 1;
    return `n4-${label}-${requestSequence}-${randomHex(sys, 8)}`;
  }

  function captureMarker(instanceId, expectedRunId = runId) {
    const source = input.sourceIdentity;
    if (!exactKeys(source, [
      "git_sha",
      "git_worktree_state",
      "git_worktree_clean",
    ]) ||
        typeof source.git_sha !== "string" ||
        !/^[a-f0-9]{40}$/.test(source.git_sha) ||
        source.git_worktree_state !== "clean" ||
        source.git_worktree_clean !== true ||
        !digest(input.manifestDigest) ||
        !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(input.bookingId) ||
        !RUN_ID_PATTERN.test(expectedRunId) ||
        !safeText(instanceId, 256)) {
      throw newPortError();
    }
    return Object.freeze({
      schema_id: "n4-capture-arena.v1",
      booking_id: input.bookingId,
      run_id: expectedRunId,
      source_sha: source.git_sha,
      manifest_sha256: input.manifestDigest,
      instance_id: instanceId,
      fixture_id: "Capture_Arena",
      resolved_real_path: rootInfo.sandboxRoot,
      host_port: HOST_PORT,
      player_port: PLAYER_PORT,
    });
  }

  async function assertPrivateHarnessFile(path, expectedBytes) {
    let metadata;
    try {
      metadata = await sys.fs.lstat(path);
    } catch {
      throw newPortError();
    }
    if (!isRecord(metadata) ||
        metadata.isFile !== true ||
        metadata.isSymbolicLink !== false ||
        metadata.mode !== 0o600 ||
        metadata.size !== expectedBytes) {
      throw newPortError();
    }
  }

  async function writeCaptureMarker(
    instanceId,
    { initial = false, expectedRunId = runId } = {},
  ) {
    const markerPath = join(rootInfo.sandboxRoot, ".n4-capture-arena.json");
    const markerBytes = JSON.stringify(captureMarker(instanceId, expectedRunId));
    const markerSize = textBytes(markerBytes).byteLength;
    if (markerSize > 8192) throw newPortError();
    if (initial) {
      await sys.fs.writeFile(markerPath, markerBytes, {
        flag: "wx",
        mode: 0o600,
      });
    } else {
      const temporaryPath =
        `${markerPath}.${randomHex(sys, 8)}.tmp`;
      try {
        await sys.fs.writeFile(temporaryPath, markerBytes, {
          flag: "wx",
          mode: 0o600,
        });
        await sys.fs.rename(temporaryPath, markerPath);
      } catch {
        try {
          await sys.fs.removeTree(temporaryPath);
        } catch {
          // A failed metadata cleanup does not change the closed refusal.
        }
        throw newPortError();
      }
    }
    await assertPrivateHarnessFile(markerPath, markerSize);
  }

  async function installHarnessBinding(
    instanceId,
    { initial = false, expectedRunId = runId } = {},
  ) {
    const tokenPath = join(rootInfo.sandboxRoot, ".n4-harness-token");
    if (initial) {
      const token = randomBase64Url(sys);
      try {
        await sys.fs.writeFile(tokenPath, token, {
          flag: "wx",
          mode: 0o600,
        });
        await assertPrivateHarnessFile(tokenPath, 43);
        await writeCaptureMarker(instanceId, {
          initial: true,
          expectedRunId,
        });
        hostHarnessToken = token;
      } catch {
        try {
          await sys.fs.removeTree(tokenPath);
          await sys.fs.removeTree(
            join(rootInfo.sandboxRoot, ".n4-capture-arena.json"),
          );
        } catch {
          // Preserve the closed refusal if harness metadata cleanup fails.
        }
        throw newPortError();
      }
    } else {
      if (hostHarnessToken === null) throw newPortError();
      await writeCaptureMarker(instanceId, { expectedRunId });
    }
  }

  function hostControlEnvironment(instanceId, expectedRunId = runId) {
    const source = input.sourceIdentity;
    return {
      NEQ_N4_R2_HOST_CONTROLS: "1",
      NEQ_N4_BOOKING_ID: input.bookingId,
      NEQ_N4_RUN_ID: expectedRunId,
      NEQ_N4_SOURCE_SHA: source.git_sha,
      NEQ_N4_MANIFEST_SHA256: input.manifestDigest,
      NEQ_N4_INSTANCE_ID: instanceId,
    };
  }

  async function inspectPath(path) {
    if (!rootPathSet.has(path)) throw new N4RunError("evidence_path_invalid");
    try {
      const metadata = await sys.fs.lstat(path);
      if (!isRecord(metadata) ||
          typeof metadata.isDirectory !== "boolean" ||
          typeof metadata.isSymbolicLink !== "boolean") {
        throw newPortError();
      }
      if (metadata.isSymbolicLink) {
        return Object.freeze({
          exists: true,
          isDirectory: metadata.isDirectory,
          isSymlink: true,
          realPath: null,
        });
      }
      const realPath = await sys.fs.realpath(path);
      return Object.freeze({
        exists: true,
        isDirectory: metadata.isDirectory,
        isSymlink: false,
        realPath,
      });
    } catch (error) {
      if (error?.code === "ENOENT") {
        return Object.freeze({
          exists: false,
          isDirectory: false,
          isSymlink: false,
          realPath: null,
        });
      }
      throw error;
    }
  }

  async function fixtureDigest(requestedFixtureId) {
    if (requestedFixtureId !== FIXTURE_ID) throw newPortError();
    const modulePath = join(rootInfo.root, "modules", "Capture_Arena");
    const seederPath = join(rootInfo.root, "scripts", "seed_combat_capture.py");
    const fixturesPath = join(rootInfo.root, "scripts", "combat_latency_fixtures.py");
    const [moduleDigest, seederBytes, fixtureBytes] = await Promise.all([
      sys.fs.hashTree(modulePath, { maxFiles: 256, maxBytes: 16 * 1024 * 1024 }),
      sys.fs.readFileBounded(seederPath, 8 * 1024 * 1024),
      sys.fs.readFileBounded(fixturesPath, 8 * 1024 * 1024),
    ]);
    if (!digest(moduleDigest) ||
        !(seederBytes instanceof Uint8Array) ||
        !(fixtureBytes instanceof Uint8Array)) {
      throw newPortError();
    }
    const seederDigest = await sys.crypto.sha256(seederBytes);
    const fixturesDigest = await sys.crypto.sha256(fixtureBytes);
    const material = textBytes(
      `${FIXTURE_ID}\n${moduleDigest}\n${seederDigest}\n${fixturesDigest}\n`,
    );
    const sha256 = await sys.crypto.sha256(material);
    if (!digest(seederDigest) || !digest(fixturesDigest) || !digest(sha256)) {
      throw newPortError();
    }
    return sha256;
  }

  async function validateSandbox() {
    const [root, tmp, sandbox] = await Promise.all([
      inspectPath(rootInfo.root),
      inspectPath(rootInfo.tmpRoot),
      inspectPath(rootInfo.sandboxRoot),
    ]);
    if (!root.exists ||
        !root.isDirectory ||
        root.isSymlink ||
        root.realPath !== rootInfo.root ||
        !tmp.exists ||
        !tmp.isDirectory ||
        tmp.isSymlink ||
        tmp.realPath !== rootInfo.tmpRoot ||
        sandbox.isSymlink ||
        (sandbox.exists && sandbox.realPath !== rootInfo.sandboxRoot)) {
      throw new N4RunError("evidence_path_invalid");
    }
    return sandbox;
  }

  function safeChildEnvironment(
    additions,
    includeVerifier = false,
    includeHostControls = false,
  ) {
    return makeSafeEnvironment(
      sys.env,
      {
        TEMP: rootInfo.tmpRoot,
        TMP: rootInfo.tmpRoot,
        TMPDIR: rootInfo.tmpRoot,
        ...additions,
      },
      [
        ...BASE_ENV_KEYS,
        "NEQ_OPEN_BROWSER",
        ...(includeVerifier ? ["NEQ_PLAYER_PASSWORD_VERIFIER"] : []),
        ...(includeHostControls ? HOST_CONTROL_ENV_KEYS : []),
      ],
    );
  }

  async function spawnServerProcess(instanceId, ownedKey) {
    const verifier = sys.env.NEQ_PLAYER_PASSWORD_VERIFIER;
    if (typeof verifier !== "string" || !VERIFIER_PATTERN.test(verifier)) {
      throw newPortError();
    }
    const serverPath = join(rootInfo.sandboxRoot, "web", "web_interface.py");
    const childEnv = safeChildEnvironment({
      TEMP: rootInfo.sandboxRoot,
      TMP: rootInfo.sandboxRoot,
      TMPDIR: rootInfo.sandboxRoot,
      NEQ_OPEN_BROWSER: "0",
      NEQ_PLAYER_PASSWORD_VERIFIER: verifier,
      ...hostControlEnvironment(instanceId),
    }, true, true);
    let handle;
    try {
      handle = await sys.process.spawn(
        rootInfo.pythonPath,
        [serverPath],
        {
          cwd: rootInfo.sandboxRoot,
          env: childEnv,
          shell: false,
          timeoutMs: STARTUP_TIMEOUT_SECONDS * 1000,
          maxOutputBytes: 64 * 1024,
        },
      );
    } catch {
      throw newPortError();
    }
    if (!isRecord(handle) || !Number.isSafeInteger(handle.pid) || handle.pid <= 0) {
      throw newPortError();
    }
    const owned = pidRegistry.get(ownedKey) ?? new Map();
    if (owned.has(handle.pid)) throw newPortError();
    owned.set(handle.pid, handle);
    pidRegistry.set(ownedKey, owned);

    try {
      await withRealPortTimeout(
        sys,
        async () => {
          const deadline = (await sys.clock.monotonic()) + STARTUP_TIMEOUT_SECONDS;
          while ((await sys.clock.monotonic()) < deadline) {
            if (handle.exitResult !== null && handle.exitResult !== undefined) {
              throw newPortError();
            }
            try {
              const response = await sys.net.request(
                `http://127.0.0.1:${HOST_PORT}/api/player-sharing/status`,
                {
                  method: "GET",
                  headers: { Host: `127.0.0.1:${HOST_PORT}` },
                  timeoutMs: 1000,
                  maxResponseBytes: 16 * 1024,
                },
              );
              const parsed = parseResponse(response);
              if (parsed.statusCode === 200 && parsed.body.ok === true) return;
            } catch {
              // Startup polling is bounded below; no response detail is emitted.
            }
            await sys.clock.sleep(STARTUP_POLL_SECONDS);
          }
          throw newPortError();
        },
        (STARTUP_TIMEOUT_SECONDS + 2) * 1000,
        async () => { await terminateOwned(ownedKey, handle.pid); },
      );
    } catch (error) {
      await terminateOwned(ownedKey, handle.pid);
      throw error;
    }
    server = Object.freeze({
      handle,
      host: selectedHost,
      instanceId,
      ownerKey: ownedKey,
      pythonPath: rootInfo.pythonPath,
      sandboxRoot: rootInfo.sandboxRoot,
    });
    return Object.freeze({ instanceId, pids: Object.freeze([handle.pid]) });
  }

  async function terminateOwned(key, pid) {
    const owned = pidRegistry.get(key);
    const handle = owned?.get(pid);
    if (handle === undefined) return false;
    const untrack = () => {
      owned.delete(pid);
      if (owned.size === 0) pidRegistry.delete(key);
    };
    try {
      if (handle.exitResult !== null && handle.exitResult !== undefined) {
        untrack();
        return true;
      }
      const signalled = await sys.process.signal(handle, "SIGTERM");
      if (signalled !== true) {
        try {
          await withRealPortTimeout(
            sys,
            () => sys.process.waitForExit(handle),
            PROCESS_STOP_TIMEOUT_MS,
          );
        } catch {
          return false;
        }
        untrack();
        return true;
      }
      try {
        await withRealPortTimeout(
          sys,
          () => sys.process.waitForExit(handle),
          PROCESS_STOP_TIMEOUT_MS,
        );
      } catch {
        const forced = await sys.process.signal(handle, "SIGKILL");
        if (forced !== true) return false;
        try {
          await withRealPortTimeout(
            sys,
            () => sys.process.waitForExit(handle),
            PROCESS_KILL_TIMEOUT_MS,
          );
        } catch {
          return false;
        }
      }
      untrack();
      return true;
    } catch {
      return false;
    }
  }

  function requireServer(request) {
    if (server === null ||
        request?.host !== server.host ||
        request?.sandboxRoot !== rootInfo.sandboxRoot ||
        request?.instanceId !== server.instanceId) {
      throw newPortError();
    }
    return server;
  }

  async function hostControl(method, path, body) {
    const headers = {
      Host: `127.0.0.1:${HOST_PORT}`,
      Origin: `http://127.0.0.1:${HOST_PORT}`,
    };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const response = await sys.net.request(
      `http://127.0.0.1:${HOST_PORT}${path}`,
      {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        timeoutMs: 5000,
        maxResponseBytes: 16 * 1024,
      },
    );
    const parsed = parseResponse(response);
    if (parsed.statusCode < 200 ||
        parsed.statusCode >= 300 ||
        parsed.body.ok !== true) {
      throw newPortError();
    }
    return parsed.body;
  }

  async function hostControlRequest(method, path, body, maxResponseBytes) {
    if (hostHarnessToken === null ||
        !Object.values(HOST_CONTROL_ROUTES).includes(path) ||
        (method !== "GET" && method !== "POST") ||
        !Number.isSafeInteger(maxResponseBytes) ||
        maxResponseBytes < 1 ||
        maxResponseBytes > HOST_CONTROL_MAX_BYTES) {
      throw newPortError();
    }
    const headers = {
      Host: `127.0.0.1:${HOST_PORT}`,
      Authorization: `Bearer ${hostHarnessToken}`,
    };
    if (method === "POST") headers["Content-Type"] = "application/json";
    if ((method === "GET" && body !== undefined) ||
        (method === "POST" && !isRecord(body))) {
      throw newPortError();
    }
    let bodyText;
    if (method === "POST") {
      bodyText = JSON.stringify(body);
      if (typeof bodyText !== "string" ||
          textBytes(bodyText).byteLength > 8 * 1024) {
        throw newPortError();
      }
    }
    let response;
    try {
      response = await sys.net.request(
        `http://127.0.0.1:${HOST_PORT}${path}`,
        {
          method,
          headers,
          body: bodyText,
          timeoutMs: HOST_CONTROL_TIMEOUT_MS,
          maxResponseBytes,
        },
      );
    } catch {
      throw newPortError();
    }
    return parseHostControlResponse(response, maxResponseBytes);
  }

  async function validatedSnapshot(instanceId) {
    const result = await hostControlRequest(
      "GET",
      HOST_CONTROL_ROUTES.snapshot,
      undefined,
      HOST_CONTROL_MAX_BYTES,
    );
    const fields = [
      "party_sha256",
      "character_sha256s",
      "encounter_sha256s",
      "receipts",
      "revisions",
      "instance_id",
      "session_epoch_hash",
      "active_character_hash",
      "processing_state",
      "event_order_hash",
      "mutation_count",
      "roster_count",
    ];
    if (!exactKeys(result, fields) ||
        !isCanonicalSnapshot(result) ||
        result.instance_id !== instanceId ||
        Object.keys(result.character_sha256s)
          .some((key) => !/^character_\d{3}$/.test(key)) ||
        Object.keys(result.encounter_sha256s)
          .some((key) => !/^encounter_\d{3}$/.test(key))) {
      throw newPortError();
    }
    return Object.freeze(result);
  }

  const hostPort = {
    inspectPath: async ({ path }) => inspectPath(path),

    async fixtureIdentity(request) {
      if (!exactKeys(request, ["fixtureId", "host"]) ||
          request.fixtureId !== FIXTURE_ID ||
          !HOST_LANES.has(request.host) ||
          request.host !== hostLane(sys)) {
        throw newPortError();
      }
      return Object.freeze({
        fixtureId: FIXTURE_ID,
        seedSha256: await fixtureDigest(request.fixtureId),
      });
    },

    async prepareIsolatedCopy(request) {
      const expectedKeys = [
        "runId",
        "host",
        "partyShape",
        "fixtureId",
        "repositoryRoot",
        "sandboxRoot",
        "sandboxRelativePath",
        "pythonPath",
        "hostPort",
        "playerPort",
        "openBrowser",
      ];
      if (!exactKeys(request, expectedKeys) ||
          !RUN_ID_PATTERN.test(request.runId) ||
          request.runId !== input.runId ||
          !HOST_LANES.has(request.host) ||
          request.host !== hostLane(sys) ||
          !["1pc", "4pc"].includes(request.partyShape) ||
          request.fixtureId !== FIXTURE_ID ||
          request.repositoryRoot !== rootInfo.root ||
          request.sandboxRoot !== rootInfo.sandboxRoot ||
          request.sandboxRelativePath !== SANDBOX_RELATIVE_PATH ||
          request.pythonPath !== rootInfo.pythonPath ||
          request.hostPort !== HOST_PORT ||
          request.playerPort !== PLAYER_PORT ||
          request.openBrowser !== false ||
          !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(input.bookingId) ||
          !exactKeys(input.sourceIdentity, [
            "git_sha",
            "git_worktree_state",
            "git_worktree_clean",
          ]) ||
          !/^[a-f0-9]{40}$/.test(input.sourceIdentity?.git_sha ?? "") ||
          input.sourceIdentity?.git_worktree_state !== "clean" ||
          input.sourceIdentity?.git_worktree_clean !== true ||
          !digest(input.manifestDigest) ||
          runId !== null ||
          server !== null) {
        throw newPortError();
      }
      const sandbox = await validateSandbox();
      if (sandbox.exists) throw new N4RunError("evidence_path_invalid");
      const selectedSha = await fixtureDigest(request.fixtureId);
      const instanceId = nextInstanceId();
      const env = safeChildEnvironment({ NEQ_OPEN_BROWSER: "0" });
      const party = request.partyShape === "1pc" ? "1" : "4";
      const result = await sys.process.runBounded(
        rootInfo.pythonPath,
        [
          join(rootInfo.root, "scripts", "seed_combat_capture.py"),
          "--prepare",
          "--party",
          party,
        ],
        {
          cwd: rootInfo.root,
          env,
          shell: false,
          timeoutMs: 120_000,
          maxOutputBytes: 64 * 1024,
        },
      );
      if (!isRecord(result) ||
          result.exitCode !== 0 ||
          result.output?.truncated !== false ||
          typeof result.output?.text !== "string" ||
          !result.output.text.includes(SEEDER_SUCCESS)) {
        throw newPortError();
      }
      const preparedSandbox = await validateSandbox();
      if (!preparedSandbox.exists ||
          !preparedSandbox.isDirectory ||
          preparedSandbox.isSymlink ||
          preparedSandbox.realPath !== rootInfo.sandboxRoot) {
        throw new N4RunError("evidence_path_invalid");
      }
      await installHarnessBinding(instanceId, {
        initial: true,
        expectedRunId: request.runId,
      });
      runId = request.runId;
      selectedHost = request.host;
      fixtureId = request.fixtureId;
      fixtureSha256 = selectedSha;
      pendingInstanceId = instanceId;
      prepared = true;
      return Object.freeze({
        fixtureId,
        seedSha256: fixtureSha256,
        sandboxRoot: SANDBOX_RELATIVE_PATH,
      });
    },

    async spawn(request) {
      if (!exactKeys(request, [
        "host",
        "sandboxRoot",
        "sandboxRelativePath",
        "pythonPath",
        "hostPort",
        "playerPort",
        "openBrowser",
        "env",
      ]) ||
          request.host !== selectedHost ||
          request.sandboxRoot !== rootInfo.sandboxRoot ||
          request.sandboxRelativePath !== SANDBOX_RELATIVE_PATH ||
          request.pythonPath !== rootInfo.pythonPath ||
          request.hostPort !== HOST_PORT ||
          request.playerPort !== PLAYER_PORT ||
          request.openBrowser !== false ||
          !exactKeys(request.env, ["NEQ_OPEN_BROWSER"]) ||
          request.env.NEQ_OPEN_BROWSER !== "0" ||
          !prepared ||
          server !== null ||
          !safeText(runId)) {
        throw newPortError();
      }
      const sandbox = await validateSandbox();
      if (!sandbox.exists || !sandbox.isDirectory || sandbox.isSymlink) {
        throw new N4RunError("evidence_path_invalid");
      }
      if (pendingInstanceId === null || hostHarnessToken === null) {
        throw newPortError();
      }
      const instanceId = pendingInstanceId;
      pendingInstanceId = null;
      const ownedKey = ownerKey(instanceId);
      activeOwnerKey = ownedKey;
      return spawnServerProcess(instanceId, ownedKey);
    },

    async kill(request) {
      if (!exactKeys(request, ["host", "sandboxRoot", "instanceId", "pid"]) ||
          !Number.isSafeInteger(request.pid) ||
          request.pid <= 0) {
        throw newPortError();
      }
      requireServer(request);
      const key = server.ownerKey ?? ownerKey(request.instanceId);
      const stopped = await terminateOwned(key, request.pid);
      const remainingOwned = pidRegistry.get(key);
      if (stopped && remainingOwned !== undefined && remainingOwned.size !== 0) {
        // A single host server process is the complete owned process set.
        return Object.freeze({ stopped: false });
      }
      if (stopped) {
        server = null;
        prepared = false;
        sharingStarted = false;
      }
      return Object.freeze({ stopped });
    },

    async inspectTeardown(request) {
      if (!exactKeys(request, [
        "host",
        "sandboxRoot",
        "instanceId",
        "ports",
        "forbiddenPorts",
      ]) ||
          request.sandboxRoot !== rootInfo.sandboxRoot ||
          !Array.isArray(request.ports) ||
          request.ports.length !== 2 ||
          request.ports[0] !== HOST_PORT ||
          request.ports[1] !== PLAYER_PORT ||
          !Array.isArray(request.forbiddenPorts) ||
          request.forbiddenPorts.length !== 1 ||
          request.forbiddenPorts[0] !== FORBIDDEN_PORT) {
        throw newPortError();
      }
      const [hostProbe, playerProbe] = await Promise.all([
        sys.net.probeLoopbackPort(HOST_PORT, 1000),
        sys.net.probeLoopbackPort(PLAYER_PORT, 1000),
      ]);
      if (!isRecord(hostProbe) ||
          typeof hostProbe.listening !== "boolean" ||
          !isRecord(playerProbe) ||
          typeof playerProbe.listening !== "boolean") {
        throw newPortError();
      }
      return Object.freeze({
        port_8360_free: !hostProbe.listening,
        port_8370_free: !playerProbe.listening,
        port_8357_touched: false,
      });
    },

    async startSharing(request) {
      requireServer({
        ...request,
        sandboxRoot: rootInfo.sandboxRoot,
        instanceId: server?.instanceId,
      });
      const status = await hostControl(
        "GET",
        "/api/player-sharing/status",
      );
      if (status.status?.identity_initialized !== true) {
        await hostControl(
          "POST",
          "/api/player-sharing/initialize-identity",
          { confirm: true },
        );
      }
      const started = await hostControl(
        "POST",
        "/api/player-sharing/start",
        {},
      );
      if (started.status?.checks?.listener_started !== true) {
        throw newPortError();
      }
      sharingStarted = true;
      return Object.freeze({
        laneId: `n4-lane-${randomHex(sys, 16)}`,
      });
    },

    async issuePlayerAccess(request) {
      requireServer({
        ...request,
        sandboxRoot: rootInfo.sandboxRoot,
        instanceId: server?.instanceId,
      });
      if (!Number.isSafeInteger(request.slot) ||
          request.slot < 1 ||
          request.slot > 8 ||
          sharingStarted !== true) {
        throw newPortError();
      }
      const response = await hostControl(
        "POST",
        "/api/player-sharing/issue-access",
        {},
      );
      const credential = response.credential;
      if (typeof credential !== "string" ||
          credential.length < 16 ||
          credential.length > 256 ||
          !/^[\x21-\x7e]+$/.test(credential)) {
        throw newPortError();
      }
      const handle = `n4-credential-${randomHex(sys, 16)}`;
      credentials.set(handle, credential);
      return Object.freeze({ kind: "credential-handle", handle });
    },

    async issueInvalidAccess(request) {
      requireServer({
        ...request,
        sandboxRoot: rootInfo.sandboxRoot,
        instanceId: server?.instanceId,
      });
      const handle = `n4-invalid-${randomHex(sys, 16)}`;
      credentials.set(handle, `invalid-${randomHex(sys, 16)}`);
      return Object.freeze({ kind: "credential-handle", handle });
    },

    async revokeSharing(request) {
      requireServer({
        ...request,
        sandboxRoot: rootInfo.sandboxRoot,
        instanceId: server?.instanceId,
      });
      if (!sharingStarted) return true;
      const result = await hostControl(
        "POST",
        "/api/player-sharing/revoke",
        {},
      );
      credentials.clear();
      sharingStarted = false;
      return result.ok === true;
    },

    async restartOwnedServer(request) {
      const requestKeys = [
        "host",
        "sandboxRoot",
        "pythonPath",
        "hostPort",
        "playerPort",
        "openBrowser",
        "env",
        "instanceId",
        "ownedPids",
      ];
      if (!exactKeys(request, requestKeys) ||
          request.host !== selectedHost ||
          request.sandboxRoot !== rootInfo.sandboxRoot ||
          request.pythonPath !== rootInfo.pythonPath ||
          request.hostPort !== HOST_PORT ||
          request.playerPort !== PLAYER_PORT ||
          request.openBrowser !== false ||
          !exactKeys(request.env, ["NEQ_OPEN_BROWSER"]) ||
          request.env.NEQ_OPEN_BROWSER !== "0" ||
          !Array.isArray(request.ownedPids) ||
          request.ownedPids.length !== 1 ||
          !Number.isSafeInteger(request.ownedPids[0]) ||
          request.ownedPids[0] <= 0 ||
          restartAttempted) {
        throw newPortError();
      }
      const current = requireServer(request);
      const key = current.ownerKey;
      const owned = pidRegistry.get(key);
      const oldPid = current.handle.pid;
      if (key !== activeOwnerKey ||
          owned === undefined ||
          owned.size !== 1 ||
          owned.get(oldPid) !== current.handle ||
          request.ownedPids[0] !== oldPid) {
        throw newPortError();
      }
      restartAttempted = true;

      let instanceDigest;
      try {
        instanceDigest = await sys.crypto.sha256(textBytes(current.instanceId));
      } catch {
        throw newPortError();
      }
      if (!digest(instanceDigest)) throw newPortError();
      const response = await hostControlRequest(
        "POST",
        HOST_CONTROL_ROUTES.restartOwnedServer,
        {
          requestId: nextRequestId("restart"),
          instanceId: current.instanceId,
        },
        256,
      );
      if (!exactKeys(response, [
        "instance_id_sha256",
        "running_count",
        "stopped_count",
        "restarted",
      ]) ||
          response.instance_id_sha256 !== instanceDigest ||
          response.running_count !== 1 ||
          response.stopped_count !== 1 ||
          response.restarted !== true) {
        throw newPortError();
      }

      const stopped = await terminateOwned(key, oldPid);
      const afterStop = pidRegistry.get(key);
      if (!stopped ||
          current.handle.exitResult == null && current.handle.exitError == null ||
          afterStop !== undefined && afterStop.has(oldPid)) {
        throw newPortError();
      }
      server = null;
      credentials.clear();
      sharingStarted = false;

      const nextId = nextInstanceId();
      if (nextId === current.instanceId) throw newPortError();
      await installHarnessBinding(nextId);
      const started = await spawnServerProcess(nextId, key);
      const currentOwned = pidRegistry.get(key);
      if (started.instanceId !== nextId ||
          started.pids.length !== 1 ||
          started.pids[0] === oldPid ||
          currentOwned === undefined ||
          currentOwned.size !== 1 ||
          !currentOwned.has(started.pids[0]) ||
          currentOwned.has(oldPid) ||
          server?.ownerKey !== key ||
          server.instanceId !== nextId) {
        throw newPortError();
      }
      return Object.freeze({
        instanceId: nextId,
        pids: started.pids,
        stoppedPids: Object.freeze([oldPid]),
      });
    },

    async seedCanaries(request) {
      if (!exactKeys(request, [
        "partyShape",
        "host",
        "sandboxRoot",
        "instanceId",
      ]) ||
          !["1pc", "4pc"].includes(request.partyShape)) {
        throw newPortError();
      }
      requireServer(request);
      const result = await hostControlRequest(
        "POST",
        HOST_CONTROL_ROUTES.seedCanaries,
        {
          requestId: nextRequestId("seed"),
          partyShape: request.partyShape,
        },
        1024,
      );
      const handle = Object.freeze(result);
      if (!exactKeys(result, ["kind", "handle"]) ||
          !safeText(result.handle, 128) ||
          !isCanaryHandle(handle)) {
        throw newPortError();
      }
      return Object.freeze({ kind: "canary-handle", handle: result.handle });
    },

    async snapshot(request) {
      if (!exactKeys(request, ["host", "sandboxRoot", "instanceId"])) {
        throw newPortError();
      }
      const current = requireServer(request);
      return validatedSnapshot(current.instanceId);
    },

    async submitHostAction(request) {
      if (!exactKeys(request, [
        "action",
        "requestId",
        "host",
        "sandboxRoot",
        "instanceId",
      ]) ||
          !safeText(request.action, 4096) ||
          !safeText(request.requestId, 128)) {
        throw newPortError();
      }
      requireServer(request);
      const result = await hostControlRequest(
        "POST",
        HOST_CONTROL_ROUTES.submitHostAction,
        {
          action: request.action,
          requestId: request.requestId,
        },
        1024,
      );
      if (!isSubmissionReceipt(result)) throw newPortError();
      return Object.freeze(result);
    },

    async cutAckNextSubmission(request) {
      if (!exactKeys(request, ["host", "sandboxRoot", "instanceId"]) ||
          cutAttempted) {
        throw newPortError();
      }
      const current = requireServer(request);
      cutAttempted = true;
      const confirmation = await validatedSnapshot(current.instanceId);
      if (confirmation.instance_id !== current.instanceId ||
          hostHarnessToken === null) {
        throw newPortError();
      }
      const result = await hostControlRequest(
        "POST",
        HOST_CONTROL_ROUTES.cutAckNextSubmission,
        { requestId: nextRequestId("cut") },
        256,
      );
      if (!exactKeys(result, ["cut"]) || result.cut !== true) {
        throw newPortError();
      }
      return Object.freeze({ cut: true });
    },
  };
  return Object.freeze(hostPort);
}

function parsePublicTarget(value) {
  if (typeof value !== "string" || value.length > 2048) return null;
  let url;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" ||
      url.username !== "" ||
      url.password !== "" ||
      (url.port !== "" && url.port !== "443") ||
      url.hash !== "" ||
      !isPublicDnsHostname(url.hostname)) {
    return null;
  }
  return Object.freeze({ hostname: url.hostname.toLowerCase() });
}

function createRealTunnelPort(sys, input, rootInfo) {
  const target = parsePublicTarget(input.targetUrl);
  const bookingId = input.bookingId;
  const runId = input.runId;
  let activeHost = null;
  let routeName = null;
  let profileName = null;
  let binaryPath = null;
  let pin = null;
  let childEnvironment = null;
  let tunnelRoot = null;
  let runtimeRoot = null;
  let processHandle = null;
  let stopped = true;
  let everStarted = false;
  let verifiedIdentityHash = null;
  const ownedDirectories = new Set();

  function targetMismatch() {
    return new N4RunError("tunnel_target_mismatch");
  }

  function isOwnedProcessAlive() {
    return processHandle !== null &&
      processHandle.exitResult === null &&
      processHandle.exitError == null;
  }

  function validExitResult(value) {
    return isRecord(value) &&
      (Number.isSafeInteger(value.exitCode) ||
        (typeof value.signal === "string" &&
          /^[A-Z0-9]{1,16}$/.test(value.signal))) &&
      isRecord(value.output) &&
      typeof value.output.text === "string" &&
      value.output.text.length <= REAL_PORTS_LIMITS.maxOutputBytes &&
      Number.isSafeInteger(value.output.bytes) &&
      value.output.bytes >= 0 &&
      value.output.bytes <= REAL_PORTS_LIMITS.maxOutputBytes &&
      typeof value.output.truncated === "boolean";
  }

  function validateStartRequest(request) {
    if (!exactKeys(request, [
      "host",
      "runId",
      "localPort",
      "playerPort",
      "targetHostname",
    ])) {
      throw newPortError();
    }
    openTunnelPin(request.host);
    if (request.host !== hostLane(sys)) {
      throw methodUnimplemented();
    }
    if (
      request.runId !== runId ||
      request.localPort !== HOST_PORT ||
      request.playerPort !== PLAYER_PORT ||
      target === null ||
      request.targetHostname !== target.hostname ||
      !target.hostname.endsWith(".opentunnel.xyz")
    ) {
      throw targetMismatch();
    }
  }

  async function inspectDirectory(path) {
    try {
      const metadata = await sys.fs.lstat(path);
      if (!isRecord(metadata) ||
          metadata.isDirectory !== true ||
          metadata.isSymbolicLink !== false ||
          await sys.fs.realpath(path) !== path) {
        throw newPortError();
      }
      return true;
    } catch (error) {
      if (error?.code === "ENOENT") return false;
      throw error;
    }
  }

  async function ensureDirectory(path, { mustBeNew = false } = {}) {
    const exists = await inspectDirectory(path);
    if (exists) {
      if (mustBeNew) throw newPortError();
      return;
    }
    await sys.fs.mkdir(path, { mode: 0o700 });
    if (!(await inspectDirectory(path))) throw newPortError();
    if (mustBeNew) ownedDirectories.add(path);
  }

  async function removeTunnelFiles() {
    let removed = true;
    for (const path of [tunnelRoot, runtimeRoot]) {
      if (path === null || !ownedDirectories.has(path)) continue;
      try {
        if (await inspectDirectory(path)) await sys.fs.removeTree(path);
        if (await inspectDirectory(path)) {
          removed = false;
          continue;
        }
        for (const ownedPath of [...ownedDirectories]) {
          if (ownedPath === path || ownedPath.startsWith(`${path}/`)) {
            ownedDirectories.delete(ownedPath);
          }
        }
      } catch {
        removed = false;
      }
    }
    if (removed) {
      tunnelRoot = null;
      runtimeRoot = null;
      childEnvironment = null;
      binaryPath = null;
      pin = null;
      profileName = null;
      routeName = null;
    }
    return removed;
  }

  async function prepareTunnelDirectories(identityHash) {
    tunnelRoot = join(rootInfo.tmpRoot, `n4t-${identityHash.slice(0, 16)}`);
    runtimeRoot = join(rootInfo.tmpRoot, `n4r-${identityHash.slice(0, 16)}`);
    const allowedPrefix = `${rootInfo.tmpRoot}/`;
    if (!tunnelRoot.startsWith(allowedPrefix) ||
        !runtimeRoot.startsWith(allowedPrefix) ||
        tunnelRoot === runtimeRoot) {
      throw new N4RunError("evidence_path_invalid");
    }
    const runtimeSocketPath = join(
      runtimeRoot,
      "opentunnel",
      `${profileName}.sock`,
    );
    if (new TextEncoder().encode(runtimeSocketPath).byteLength >= 104) {
      throw new N4RunError("evidence_path_invalid");
    }
    await ensureDirectory(rootInfo.root);
    await ensureDirectory(rootInfo.tmpRoot);
    await ensureDirectory(tunnelRoot, { mustBeNew: true });
    try {
      await ensureDirectory(runtimeRoot, { mustBeNew: true });
      for (const relativePath of [
        "home",
        "xdg",
        "xdg/config",
        "xdg/config/opentunnel",
        "xdg/data",
        "xdg/state",
      ]) {
        await ensureDirectory(join(tunnelRoot, relativePath), {
          mustBeNew: true,
        });
      }
      await ensureDirectory(join(runtimeRoot, "opentunnel"), {
        mustBeNew: true,
      });
    } catch (error) {
      await removeTunnelFiles();
      throw error;
    }
  }

  async function configureTunnel(request) {
    const selectedPin = openTunnelPin(request.host);
    const identityHash = await sys.crypto.sha256(
      textBytes(`${bookingId}\n${runId}\n${target.hostname}\n`),
    );
    if (!digest(identityHash)) throw newPortError();
    profileName = `n4-${identityHash.slice(0, 16)}`;
    routeName = target.hostname.split(".")[0];
    if (!/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(routeName)) {
      throw targetMismatch();
    }
    const sourcePath = resolve(rootInfo.root, selectedPin.relativePath);
    if (!sourcePath.startsWith(`${rootInfo.root}/`)) {
      throw new N4RunError("evidence_path_invalid");
    }
    activeHost = request.host;
    await prepareTunnelDirectories(identityHash);
    const sourceMetadata = await sys.fs.lstat(sourcePath);
    if (!isRecord(sourceMetadata) ||
        sourceMetadata.isFile !== true ||
        sourceMetadata.isSymbolicLink !== false ||
        await sys.fs.realpath(sourcePath) !== sourcePath) {
      throw newPortError();
    }
    const executableBytes = await sys.fs.readFileBounded(
      sourcePath,
      REAL_PORTS_LIMITS.maxDigestBytes,
    );
    if (!(executableBytes instanceof Uint8Array) ||
        executableBytes.byteLength > REAL_PORTS_LIMITS.maxDigestBytes ||
        await sys.crypto.sha256(executableBytes) !== selectedPin.sha256) {
      throw newPortError();
    }
    const stagedBinaryPath = join(
      runtimeRoot,
      "opentunnel",
      `opentunnel-${selectedPin.sha256.slice(0, 16)}`,
    );
    if (!stagedBinaryPath.startsWith(`${runtimeRoot}/opentunnel/`)) {
      throw new N4RunError("evidence_path_invalid");
    }
    await sys.fs.writeFile(stagedBinaryPath, executableBytes, {
      flag: "wx",
      mode: 0o500,
    });
    binaryPath = stagedBinaryPath;
    pin = selectedPin;
    if (!(await verifyExecutable())) throw newPortError();
    const home = join(tunnelRoot, "home");
    const config = join(tunnelRoot, "xdg", "config");
    const data = join(tunnelRoot, "xdg", "data");
    const state = join(tunnelRoot, "xdg", "state");
    childEnvironment = makeSafeEnvironment(
      sys.env,
      {
        HOME: home,
        TEMP: runtimeRoot,
        TMP: runtimeRoot,
        TMPDIR: runtimeRoot,
        XDG_CONFIG_HOME: config,
        XDG_DATA_HOME: data,
        XDG_STATE_HOME: state,
        XDG_RUNTIME_DIR: runtimeRoot,
      },
      TUNNEL_ENV_KEYS,
    );
    const configPath = join(config, "opentunnel", `${profileName}.toml`);
    const contents = `[routes]\n"${routeName}" = "127.0.0.1:${PLAYER_PORT}"\n`;
    await sys.fs.writeFile(configPath, contents, {
      encoding: "ascii",
      flag: "wx",
      mode: 0o600,
    });
    return identityHash;
  }

  async function verifyExecutable() {
    if (binaryPath === null ||
        pin === null ||
        runtimeRoot === null ||
        !binaryPath.startsWith(`${runtimeRoot}/opentunnel/`)) {
      return false;
    }
    try {
      const metadata = await sys.fs.lstat(binaryPath);
      if (!isRecord(metadata) ||
          metadata.isFile !== true ||
          metadata.isSymbolicLink !== false ||
          await sys.fs.realpath(binaryPath) !== binaryPath) {
        return false;
      }
    } catch {
      return false;
    }
    return verifyPinnedDigest(
      sys,
      binaryPath,
      pin.sha256,
      REAL_PORTS_LIMITS.maxDigestBytes,
    );
  }

  async function runTunnelCli(args, timeoutMs = TUNNEL_STATUS_TIMEOUT_MS) {
    if (!(await verifyExecutable()) ||
        childEnvironment === null ||
        binaryPath === null) {
      throw newPortError();
    }
    try {
      const result = await sys.process.runBounded(
        binaryPath,
        args,
        {
          cwd: rootInfo.sandboxRoot,
          env: childEnvironment,
          shell: false,
          timeoutMs,
          maxOutputBytes: REAL_PORTS_LIMITS.maxOutputBytes,
        },
      );
      if (!isRecord(result) ||
          !Number.isSafeInteger(result.exitCode) ||
          !isRecord(result.output) ||
          typeof result.output.text !== "string" ||
          result.output.text.length > REAL_PORTS_LIMITS.maxOutputBytes ||
          typeof result.output.truncated !== "boolean") {
        throw newPortError();
      }
      return result;
    } catch {
      throw newPortError();
    }
  }

  async function verifyStatus() {
    if (profileName === null ||
        routeName === null ||
        !isOwnedProcessAlive()) {
      return Object.freeze({
        ready: false,
        matchingCandidates: 0,
        result: "owned_host_unproven",
        identityHash: null,
      });
    }
    let result;
    try {
      result = await runTunnelCli(["status", "--profile", profileName]);
    } catch {
      return Object.freeze({
        ready: false,
        matchingCandidates: 0,
        result: "observation_unavailable",
        identityHash: null,
      });
    }
    if (result.exitCode !== 0 || result.output.truncated) {
      return Object.freeze({
        ready: false,
        matchingCandidates: 0,
        result: result.output.truncated ? "observation_invalid" : "observation_unavailable",
        identityHash: null,
      });
    }
    const output = result.output.text;
    const hostnameMatches = [...output.matchAll(/^\s*Hostname:\s*(\S+)\s*$/gim)];
    const tunnelIdMatches = [...output.matchAll(/^\s*Tunnel ID:\s*(\S+)\s*$/gim)];
    const serviceMatches = [...output.matchAll(/^\s*Service:\s*(.+?)\s*$/gim)];
    if (hostnameMatches.length > 1 ||
        tunnelIdMatches.length > 1 ||
        serviceMatches.length > 1) {
      const status = Object.freeze({
        ready: false,
        matchingCandidates: 0,
        result: "target_ambiguous",
        identityHash: null,
      });
      verifiedIdentityHash = null;
      return status;
    }
    const hostname = hostnameMatches[0]?.[1]?.toLowerCase() ?? "";
    const tunnelId = tunnelIdMatches[0]?.[1] ?? "";
    const hostnameValid = hostname.length > 0 &&
      hostname.endsWith(".opentunnel.xyz") &&
      isPublicDnsHostname(hostname);
    const connected = serviceMatches[0]?.[1]
      ?.toLowerCase()
      .startsWith("connected") === true;
    const routeLines = output.split(/\r?\n/).filter((line) =>
      line.includes("->") || line.includes("\u2192")
    );
    const parsedRoutes = routeLines.map((line) => {
      const match = line.match(/^\s*(\S+)\s+(?:->|\u2192)\s+(\S+)\s*$/);
      return match === null ? null : {
        hostname: match[1].toLowerCase(),
        target: match[2],
      };
    });
    const expectedRouteHost = hostnameValid
      ? `${routeName}.${hostname}`.toLowerCase()
      : "";
    const exactRouteCount = parsedRoutes.filter((route) =>
      route !== null &&
      route.hostname === expectedRouteHost &&
      route.target === `127.0.0.1:${PLAYER_PORT}`
    ).length;
    const routeMismatch = (routeLines.length > 0 &&
      (parsedRoutes.length !== 1 ||
        exactRouteCount !== 1 ||
        expectedRouteHost !== target.hostname)) ||
      (hostnameValid && expectedRouteHost !== target.hostname);
    if (routeMismatch) {
      const status = Object.freeze({
        ready: false,
        matchingCandidates: parsedRoutes.length,
        result: parsedRoutes.length > 1 ? "target_ambiguous" : "target_changed",
        identityHash: null,
      });
      verifiedIdentityHash = null;
      return status;
    }
    if (routeLines.length === 0 ||
        !hostnameValid ||
        !connected ||
        expectedRouteHost !== target.hostname ||
        tunnelId.length === 0 ||
        !/^[A-Za-z0-9._:-]{1,128}$/.test(tunnelId)) {
      const status = Object.freeze({
        ready: false,
        matchingCandidates: parsedRoutes.length,
        result: "target_unproven",
        identityHash: null,
      });
      verifiedIdentityHash = null;
      return status;
    }
    const identityHash = await sys.crypto.sha256(textBytes(
      `${bookingId}\n${runId}\n${processHandle.pid}\n${tunnelId}\n${expectedRouteHost}\n`,
    ));
    if (!digest(identityHash)) {
      return Object.freeze({
        ready: false,
        matchingCandidates: 0,
        result: "observation_invalid",
        identityHash: null,
      });
    }
    const status = Object.freeze({
      ready: true,
      matchingCandidates: 1,
      result: "target_verified",
      identityHash,
    });
    verifiedIdentityHash = identityHash;
    return status;
  }

  async function spawnOwnedCompanion() {
    if (!(await verifyExecutable()) ||
        binaryPath === null ||
        childEnvironment === null ||
        profileName === null) {
      throw newPortError();
    }
    let handle;
    try {
      handle = await sys.process.spawn(
        binaryPath,
        ["serve", "--profile", profileName],
        {
          cwd: rootInfo.sandboxRoot,
          env: childEnvironment,
          shell: false,
          timeoutMs: TUNNEL_START_TIMEOUT_SECONDS * 1000,
          maxOutputBytes: REAL_PORTS_LIMITS.maxOutputBytes,
        },
      );
    } catch {
      throw newPortError();
    }
    if (!isRecord(handle) ||
        !Number.isSafeInteger(handle.pid) ||
        handle.pid <= 0 ||
        handle.exitResult !== null) {
      throw newPortError();
    }
    processHandle = handle;
    stopped = false;
    return handle;
  }

  async function stopCompanion(signal = "SIGTERM") {
    if (processHandle === null) {
      stopped = true;
      return true;
    }
    const handle = processHandle;
    if (handle.exitResult === null) {
      let sent = false;
      try {
        sent = await sys.process.signal(handle, signal);
      } catch {
        return false;
      }
      if (sent !== true) return false;
      try {
        const result = await withRealPortTimeout(
          sys,
          () => sys.process.waitForExit(handle),
          signal === "SIGKILL" ? PROCESS_KILL_TIMEOUT_MS : PROCESS_STOP_TIMEOUT_MS,
        );
        if (!validExitResult(result)) return false;
      } catch {
        if (signal === "SIGKILL") return false;
        return stopCompanion("SIGKILL");
      }
    } else if (!validExitResult(handle.exitResult)) {
      return false;
    }
    processHandle = null;
    verifiedIdentityHash = null;
    stopped = true;
    return true;
  }

  async function waitForTarget(timeoutSeconds) {
    const deadline = (await sys.clock.monotonic()) + timeoutSeconds;
    while ((await sys.clock.monotonic()) < deadline) {
      if (!isOwnedProcessAlive()) throw newPortError();
      const status = await verifyStatus();
      if (status.result === "target_changed" ||
          status.result === "target_ambiguous") {
        throw targetMismatch();
      }
      if (status.ready) return status;
      await sys.clock.sleep(STARTUP_POLL_SECONDS);
    }
    throw newPortError();
  }

  const tunnelPort = {
    async start(request) {
      validateStartRequest(request);
      if (everStarted ||
          !stopped ||
          processHandle !== null ||
          tunnelRoot !== null ||
          runtimeRoot !== null) {
        throw newPortError();
      }
      let listening;
      try {
        listening = await withRealPortTimeout(
          sys,
          () => sys.net.probeLoopbackPort(PLAYER_PORT, 1000),
          1500,
        );
      } catch {
        throw unavailable();
      }
      if (!isRecord(listening) || listening.listening !== true) {
        throw newPortError();
      }
      try {
        await configureTunnel(request);
        await spawnOwnedCompanion();
        const status = await withRealPortTimeout(
          sys,
          () => waitForTarget(TUNNEL_START_TIMEOUT_SECONDS),
          (TUNNEL_START_TIMEOUT_SECONDS + 2) * 1000,
          async () => { await stopCompanion(); },
        );
        if (!status.ready ||
            status.result !== "target_verified") {
          throw targetMismatch();
        }
        everStarted = true;
        return Object.freeze({
          started: true,
          url: `https://${target.hostname}`,
          hostname: target.hostname,
        });
      } catch (error) {
        const stoppedProcess = await stopCompanion();
        if (stoppedProcess) await removeTunnelFiles();
        if (error?.code === "tunnel_target_mismatch") throw error;
        throw unavailable();
      }
    },

    async companionStatus(request) {
      if (!exactKeys(request, ["host", "runId"]) ||
          request.host !== activeHost ||
          request.runId !== runId ||
          processHandle === null ||
          stopped) {
        throw newPortError();
      }
      return verifyStatus();
    },

    async interruptOwnedCompanion(request) {
      if (!exactKeys(request, [
        "host",
        "runId",
        "maxSeconds",
        "expectedIdentityHash",
      ]) ||
          request.host !== activeHost ||
          request.runId !== runId ||
          !Number.isSafeInteger(request.maxSeconds) ||
          request.maxSeconds < 1 ||
          request.maxSeconds > 60 ||
          !digest(request.expectedIdentityHash) ||
          request.expectedIdentityHash !== verifiedIdentityHash ||
          !isOwnedProcessAlive()) {
        throw newPortError();
      }
      return Object.freeze({
        signalSent: await stopCompanion("SIGKILL"),
      });
    },

    async waitRecovered(request) {
      if (!exactKeys(request, [
        "host",
        "runId",
        "deadlineMonotonic",
        "maxSeconds",
      ]) ||
          request.host !== activeHost ||
          request.runId !== runId ||
          !Number.isFinite(request.deadlineMonotonic) ||
          !Number.isSafeInteger(request.maxSeconds) ||
          request.maxSeconds < 1 ||
          request.maxSeconds > 60) {
        throw newPortError();
      }
      if (!everStarted) throw newPortError();
      if (processHandle !== null) {
        if (processHandle.exitResult === null) {
          throw newPortError();
        }
        if (!validExitResult(processHandle.exitResult)) {
          throw newPortError();
        }
        processHandle = null;
        stopped = true;
        verifiedIdentityHash = null;
      }
      if (!stopped ||
          processHandle !== null ||
          profileName === null ||
          binaryPath === null ||
          childEnvironment === null) {
        throw newPortError();
      }
      const now = await sys.clock.monotonic();
      if (request.deadlineMonotonic < now ||
          request.deadlineMonotonic - now > request.maxSeconds) {
        return Object.freeze({ recovered: false });
      }
      const deadline = Math.min(
        request.deadlineMonotonic,
        now + request.maxSeconds,
      );
      try {
        await spawnOwnedCompanion();
        while ((await sys.clock.monotonic()) < deadline) {
          if (!isOwnedProcessAlive()) break;
          const status = await verifyStatus();
          if (status.ready && status.result === "target_verified") {
            return Object.freeze({ recovered: true });
          }
          if (status.result === "target_changed" ||
              status.result === "target_ambiguous") {
            await stopCompanion();
            return Object.freeze({ recovered: false });
          }
          await sys.clock.sleep(STARTUP_POLL_SECONDS);
        }
      } catch {
        // Recovery is reported only after a bounded positive observation.
      }
      await stopCompanion();
      return Object.freeze({ recovered: false });
    },

    async stopOwned(request) {
      if (!exactKeys(request, ["host", "runId"]) ||
          (activeHost !== null && request.host !== activeHost) ||
          request.runId !== runId) {
        throw newPortError();
      }
      if (stopped && processHandle === null) {
        const cleaned = await removeTunnelFiles();
        return Object.freeze({ stopped: cleaned });
      }
      const stoppedProcess = await stopCompanion();
      const cleaned = stoppedProcess && await removeTunnelFiles();
      stopped = cleaned;
      return Object.freeze({ stopped: cleaned });
    },

    async provePublicUrlUnreachable(request) {
      const neverStartedProof =
        everStarted === false &&
        request?.runId === null &&
        request?.host === null;
      if (!exactKeys(request, ["hostname", "runId", "host"]) ||
          request.hostname !== target?.hostname ||
          (!neverStartedProof && request.runId !== runId) ||
          (!neverStartedProof &&
            activeHost !== null &&
            request.host !== activeHost) ||
          !stopped ||
          processHandle !== null ||
          tunnelRoot !== null ||
          runtimeRoot !== null ||
          target === null) {
        throw newPortError();
      }
      const outcomes = [];
      for (let attempt = 0; attempt < 2; attempt += 1) {
        try {
          const response = await sys.net.request(`https://${target.hostname}/`, {
            method: "HEAD",
            headers: { Host: target.hostname },
            timeoutMs: TUNNEL_PROBE_TIMEOUT_MS,
            maxResponseBytes: 1024,
          });
          if (!isRecord(response) ||
              !Number.isSafeInteger(response.statusCode) ||
              response.statusCode < 100 ||
              response.statusCode > 599) {
            throw newPortError();
          }
          return Object.freeze({ unreachable: false, proofSha256: null });
        } catch (error) {
          const code = error?.code;
          if (![
            "ECONNREFUSED",
            "ECONNRESET",
            "ENOTFOUND",
            "EAI_AGAIN",
            "ETIMEDOUT",
            "ERR_SOCKET_TIMEOUT",
          ].includes(code)) {
            return Object.freeze({ unreachable: false, proofSha256: null });
          }
          outcomes.push(code);
        }
      }
      const proofSha256 = await sys.crypto.sha256(textBytes(
        `n4-public-url-unreachable\n${bookingId}\n${runId}\n${target.hostname}\n${outcomes.join(",")}\n`,
      ));
      if (!digest(proofSha256)) throw newPortError();
      return Object.freeze({ unreachable: true, proofSha256 });
    },
  };
  return Object.freeze(tunnelPort);
}

function createUnavailablePort(contract, code = HOST_UNAVAILABLE_CODE) {
  const port = {};
  for (const method of contract.methods) {
    port[method] = async () => {
      throw new N4RunError(code);
    };
  }
  return Object.freeze(port);
}

const EXTERNAL_CLIENT_BOOKING_DATA_KEYS = Object.freeze([
  "manifestPath",
  "secretFile",
  "bookingNotBeforeUtc",
  "bookingNotAfterUtc",
  "privateReturnChannel",
  "agentKeySha256",
  "client",
  "operatorLabel",
  "seedIdentity",
  "operationIds",
  "scenarioPlans",
]);

const EXTERNAL_CLIENT_BOUNDARY_KEYS = Object.freeze([
  "bookingData",
  "clock",
  "keySource",
  "outOfBandPresenter",
  "returnedBundle",
  "verifiedBundle",
  "runLedger",
  "agentTokenSys",
  "process",
  "fs",
  "env",
]);

function strictDataRecord(value, requiredKeys, optionalKeys = []) {
  if (value === null ||
      typeof value !== "object" ||
      Array.isArray(value)) {
    return false;
  }
  try {
    const prototype = Object.getPrototypeOf(value);
    if (prototype !== Object.prototype && prototype !== null) return false;
    const keys = Reflect.ownKeys(value);
    if (keys.some((key) => typeof key !== "string")) return false;
    const allowed = new Set([...requiredKeys, ...optionalKeys]);
    if (keys.some((key) => !allowed.has(key)) ||
        requiredKeys.some((key) => !keys.includes(key))) {
      return false;
    }
    return keys.every((key) => {
      const descriptor = Object.getOwnPropertyDescriptor(value, key);
      return descriptor !== undefined &&
        Object.hasOwn(descriptor, "value") &&
        descriptor.get === undefined &&
        descriptor.set === undefined;
    });
  } catch {
    return false;
  }
}

function externalClientBoundaryIsValid(boundary) {
  if (!strictDataRecord(boundary, EXTERNAL_CLIENT_BOUNDARY_KEYS) ||
      !strictDataRecord(boundary.bookingData, EXTERNAL_CLIENT_BOOKING_DATA_KEYS) ||
      !strictDataRecord(boundary.clock, ["nowUtc", "monotonic", "sleep"]) ||
      !strictDataRecord(boundary.keySource, ["getPrimarySigningKey"]) ||
      !strictDataRecord(boundary.outOfBandPresenter, ["present"]) ||
      !strictDataRecord(boundary.returnedBundle, ["locate"]) ||
      !strictDataRecord(boundary.verifiedBundle, ["read"]) ||
      !strictDataRecord(boundary.runLedger, ["recordLaneRequest"]) ||
      !strictDataRecord(boundary.process, ["runBounded"]) ||
       !strictDataRecord(
         boundary.fs,
         ["lstat", "realpath", "readlink", "readFileBounded"],
      ) ||
      !strictDataRecord(
        boundary.env,
        [],
        ["N4_VERIFIER_PYTHON", "PATH"],
      ) ||
      !strictDataRecord(boundary.agentTokenSys, ["clock", "crypto", "fs"]) ||
      !strictDataRecord(boundary.agentTokenSys.clock, ["nowUtc"]) ||
      !strictDataRecord(boundary.agentTokenSys.crypto, ["randomBytes"]) ||
      !strictDataRecord(
        boundary.agentTokenSys.fs,
        ["writeIssuerLedger"],
      )) {
    return false;
  }

  const verifierProcess = boundary.process;
  return typeof boundary.clock.nowUtc === "function" &&
    typeof boundary.clock.monotonic === "function" &&
    typeof boundary.clock.sleep === "function" &&
    typeof boundary.keySource.getPrimarySigningKey === "function" &&
    typeof boundary.outOfBandPresenter.present === "function" &&
    typeof boundary.returnedBundle.locate === "function" &&
    typeof boundary.verifiedBundle.read === "function" &&
    typeof boundary.runLedger.recordLaneRequest === "function" &&
    typeof verifierProcess.runBounded === "function" &&
    typeof boundary.fs.lstat === "function" &&
    typeof boundary.fs.realpath === "function" &&
    typeof boundary.fs.readlink === "function" &&
    typeof boundary.fs.readFileBounded === "function" &&
    (boundary.env.N4_VERIFIER_PYTHON === undefined ||
      typeof boundary.env.N4_VERIFIER_PYTHON === "string") &&
    (boundary.env.PATH === undefined ||
      typeof boundary.env.PATH === "string") &&
    typeof boundary.agentTokenSys.clock.nowUtc === "function" &&
    typeof boundary.agentTokenSys.crypto.randomBytes === "function" &&
    typeof boundary.agentTokenSys.fs.writeIssuerLedger === "function";
}

function externalClientBookingFromInput(input, bookingData) {
  if (!isRecord(input) ||
      !exactKeys(input.sourceIdentity, [
        "git_sha",
        "git_worktree_state",
        "git_worktree_clean",
      ]) ||
      typeof input.bookingId !== "string" ||
      typeof input.runId !== "string" ||
      !/^[a-f0-9]{40}$/.test(input.sourceIdentity.git_sha ?? "") ||
      input.sourceIdentity.git_worktree_state !== "clean" ||
      input.sourceIdentity.git_worktree_clean !== true ||
      !digest(input.manifestDigest) ||
      !digest(input.bookingDigest) ||
      !digest(input.preflightDigest) ||
      typeof input.targetUrl !== "string") {
    return null;
  }
  return {
    bookingId: input.bookingId,
    runId: input.runId,
    sourceSha: input.sourceIdentity.git_sha,
    manifestSha256: input.manifestDigest,
    manifestPath: bookingData.manifestPath,
    secretFile: bookingData.secretFile,
    bookingDigest: input.bookingDigest,
    preflightDigest: input.preflightDigest,
    bookingNotBeforeUtc: bookingData.bookingNotBeforeUtc,
    bookingNotAfterUtc: bookingData.bookingNotAfterUtc,
    targetUrl: input.targetUrl,
    privateReturnChannel: bookingData.privateReturnChannel,
    agentKeySha256: bookingData.agentKeySha256,
    client: bookingData.client,
    operatorLabel: bookingData.operatorLabel,
    seedIdentity: bookingData.seedIdentity,
    operationIds: bookingData.operationIds,
    scenarioPlans: bookingData.scenarioPlans,
  };
}

async function createExternalClientPorts(input, sys) {
  try {
    const descriptor = isRecord(sys)
      ? Object.getOwnPropertyDescriptor(sys, "externalClient")
      : undefined;
    if (descriptor === undefined ||
        !Object.hasOwn(descriptor, "value") ||
        !externalClientBoundaryIsValid(descriptor.value)) {
      return null;
    }
    const boundary = descriptor.value;
    const booking = externalClientBookingFromInput(input, boundary.bookingData);
    if (booking === null || !isValidRealExternalClientBooking(booking)) {
      return null;
    }
    const hasExplicitInterpreter = Object.hasOwn(
      boundary.env,
      "N4_VERIFIER_PYTHON",
    );
    const verifierInterpreter = await resolveVerifierInterpreter({
      checkoutRoot: input.repositoryRoot,
      explicitPath: hasExplicitInterpreter
        ? boundary.env.N4_VERIFIER_PYTHON
        : undefined,
      explicitPathSet: hasExplicitInterpreter,
      fs: boundary.fs,
    });
    if (verifierInterpreter === null) return null;

    const externalSys = {
      env: boundary.env,
      clock: boundary.clock,
      keySource: boundary.keySource,
      outOfBandPresenter: boundary.outOfBandPresenter,
      returnedBundle: boundary.returnedBundle,
      verifiedBundle: boundary.verifiedBundle,
      runLedger: boundary.runLedger,
      agentTokenSys: boundary.agentTokenSys,
      process: boundary.process,
      fs: boundary.fs,
      verifierInterpreter,
    };
    return createRealExternalClientPorts({ sys: externalSys, booking });
  } catch {
    return null;
  }
}

function createProviderPort(input) {
  return Object.freeze({
    async identity(request) {
      const identity = input.providerIdentity;
      const approvedRoute = input.manifest?.model_provider_route;
      if (!exactKeys(request, ["approvedRoute"]) ||
          typeof approvedRoute !== "string" ||
          request.approvedRoute !== approvedRoute ||
          !exactKeys(identity, ["approvedRoute", "model", "provider"]) ||
          identity.approvedRoute !== approvedRoute ||
          !safeProviderLabel(identity.model) ||
          !safeProviderLabel(identity.provider)) {
        throw unavailable();
      }
      return Object.freeze({
        model: identity.model,
        provider: identity.provider,
      });
    },
  });
}

/**
 * Build real local adapters only after the factory capability, both booking
 * guards, and the non-test runtime guard have all passed.
 *
 * @param {object} input
 * @param {{sys?: object, factoryToken?: symbol}} options
 * @returns {Promise<object>}
 */
export async function createRealPorts(input, {
  sys = createNodeRealPortsSys(),
  factoryToken,
} = {}) {
  assertRealPortsArmed({ input, sys, factoryToken });
  if (!isRecord(input) ||
      typeof input.repositoryRoot !== "string" ||
      typeof input.runId !== "string") {
    throw unavailable();
  }
  const rootInfo = rootPaths(input.repositoryRoot);
  const externalClientPorts = await createExternalClientPorts(input, sys);
  const ports = {
    HostPort: createRealHostPort(sys, input, rootInfo),
    TunnelPort: createRealTunnelPort(sys, input, rootInfo),
    PlayerPort: externalClientPorts?.PlayerPort ?? createUnavailablePort(
      LIVE_PORT_CONTRACTS.PlayerPort,
      "external_client_agent_unavailable",
    ),
    ExternalClientHandoffPort:
      externalClientPorts?.ExternalClientHandoffPort ?? createUnavailablePort(
        LIVE_PORT_CONTRACTS.ExternalClientHandoffPort,
        "external_client_agent_unavailable",
      ),
    ProviderPort: createProviderPort(input),
    ClockPort: createClockPort(sys),
  };
  return Object.freeze(ports);
}
