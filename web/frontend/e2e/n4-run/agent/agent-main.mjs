// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import * as https from "node:https";
import { lookup as nativeLookup } from "node:dns/promises";
import { randomBytes as nativeRandomBytes } from "node:crypto";
import { constants as fsConstants } from "node:fs";
import * as nativeFs from "node:fs/promises";
import { dirname, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { runOperatorAgentCli } from "./agent-cli.mjs";
import {
  APPROVED_AGENT_FILE_DIGESTS,
  verifyApprovedAgentFiles,
} from "./agent-integrity.mjs";
import {
  parseJsonStrict,
} from "./canonical-json.mjs";
import {
  createPrivateReplayLedgerFs,
  createDefaultPrivateReplayLedgerFs,
} from "./real/ledger-fs.mjs";
import { createPinnedHttpsClient } from "./real/https-client.mjs";
import { createPinnedPlayerClient } from "./real/player-client.mjs";
import {
  readAgentTokenNoEcho,
  readPlayerCredentialNoEcho,
} from "./real/tty-prompt.mjs";
import {
  assertRealAgentEnvironment,
  validateBookedHostname,
  validateBookedTargetUrl,
} from "./real/pinned-origin.mjs";
import { writeOperatorClientBundleNode } from "./real/bundle-writer.mjs";
import {
  createWindowsPrivateAclAdapter,
  WINDOWS_PRIVATE_ACL_ERROR_CODES,
  WINDOWS_PRIVATE_ACL_SCRIPT_SHA256,
} from "./real/windows-private-acl.mjs";

const SCRIPT_SCHEMA = "n4-operator-step-script.v1";
const SCRIPT_MAX_BYTES = 512 * 1024;
const CLAIMS_MAX_BYTES = 128 * 1024;
const TRUST_PIN = /^[a-f0-9]{64}$/;
const NODE_VERSION = /^([0-9]+)\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$/;
const TARGET_URL = /^https:\/\/[^/]+\/$/;
const AGENT_BUNDLE_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "..",
);
const MAX_AGENT_FILE_BYTES = 2 * 1024 * 1024;
const CLIENT_METHODS = Object.freeze([
  "login",
  "snapshot",
  "selectPc",
  "submit",
  "observeCondition",
  "reconnect",
  "staleSessionProbe",
  "staleAssetProbe",
  "probeHostSurface",
  "scanCanary",
  "disconnect",
]);

function mainError(code) {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

function safeReason(error, fallback = "agent_launcher_unavailable") {
  const value = error?.code ?? error?.message;
  return typeof value === "string" && /^[a-z][a-z0-9_]{0,63}$/.test(value)
    ? value
    : fallback;
}

function canonicalNow(now) {
  const milliseconds = now();
  if (!Number.isFinite(milliseconds) || milliseconds < 0) {
    throw mainError("agent_clock_unavailable");
  }
  return new Date(milliseconds).toISOString().replace(".000Z", "Z");
}

function assertSupportedNodeVersion(version) {
  const match = typeof version === "string"
    ? NODE_VERSION.exec(version)
    : null;
  if (match === null ||
      !Number.isSafeInteger(Number(match[1])) ||
      Number(match[1]) < 22) {
    throw mainError("agent_node_version_unsupported");
  }
}

async function readAgentBundleFile(path, fsModule = nativeFs) {
  if (typeof path !== "string" ||
      !Object.hasOwn(APPROVED_AGENT_FILE_DIGESTS, path) ||
      typeof fsModule?.lstat !== "function" ||
      typeof fsModule?.open !== "function") {
    throw mainError("agent_integrity_file_unavailable");
  }
  const fullPath = resolve(AGENT_BUNDLE_ROOT, path);
  const fromRoot = relative(AGENT_BUNDLE_ROOT, fullPath);
  if (fromRoot.startsWith("..") || resolve(AGENT_BUNDLE_ROOT, fromRoot) !== fullPath) {
    throw mainError("agent_integrity_file_invalid");
  }
  let before;
  try {
    before = await fsModule.lstat(fullPath);
  } catch {
    throw mainError("agent_integrity_file_unavailable");
  }
  if (before.isSymbolicLink?.() !== false ||
      (before.attributes & 0x400) !== 0 ||
      before.isFile?.() !== true ||
      before.size > MAX_AGENT_FILE_BYTES) {
    throw mainError("agent_integrity_file_invalid");
  }
  let handle;
  try {
    handle = await fsModule.open(
      fullPath,
      fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0),
    );
    const opened = await handle.stat();
    if (opened.isSymbolicLink?.() !== false ||
        (opened.attributes & 0x400) !== 0 ||
        opened.isFile?.() !== true ||
        opened.size > MAX_AGENT_FILE_BYTES ||
        before.dev !== opened.dev ||
        before.ino !== opened.ino ||
        before.size !== opened.size) {
      throw mainError("agent_integrity_file_invalid");
    }
    const bytes = await handle.readFile();
    if (!Buffer.isBuffer(bytes) ||
        bytes.length !== opened.size ||
        bytes.length > MAX_AGENT_FILE_BYTES) {
      throw mainError("agent_integrity_file_invalid");
    }
    return bytes;
  } catch (error) {
    if (error?.code?.startsWith("agent_integrity_")) throw error;
    throw mainError("agent_integrity_file_unavailable");
  } finally {
    await handle?.close().catch(() => {});
  }
}

function readOperatorFile({
  path,
  fsModule,
  uid,
  role,
}) {
  return (async () => {
    if (typeof path !== "string" || path.length === 0) {
      throw mainError("agent_input_path_invalid");
    }
    const fullPath = resolve(path);
    let before;
    try {
      before = await fsModule.lstat(fullPath);
    } catch {
      throw mainError("agent_input_unavailable");
    }
    const maxBytes = role === "script" ? SCRIPT_MAX_BYTES : CLAIMS_MAX_BYTES;
    if (before.isSymbolicLink?.() !== false ||
        (before.attributes & 0x400) !== 0 ||
        before.isFile?.() !== true ||
        before.size > maxBytes ||
        (Number.isSafeInteger(uid) && before.uid !== uid)) {
      throw mainError("agent_input_unsafe");
    }
    let handle;
    try {
      handle = await fsModule.open(
        fullPath,
        fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0),
      );
      const opened = await handle.stat();
      if (opened.isSymbolicLink?.() !== false ||
          (opened.attributes & 0x400) !== 0 ||
          opened.isFile?.() !== true ||
          opened.size > maxBytes ||
          before.dev !== opened.dev ||
          before.ino !== opened.ino ||
          (Number.isSafeInteger(uid) && opened.uid !== uid)) {
        throw mainError("agent_input_unsafe");
      }
      const bytes = await handle.readFile();
      if (!Buffer.isBuffer(bytes) ||
          bytes.length > maxBytes ||
          bytes.length !== opened.size) {
        throw mainError("agent_input_invalid");
      }
      return bytes;
    } catch (error) {
      if (error?.code?.startsWith("agent_input_")) throw error;
      throw mainError("agent_input_unavailable");
    } finally {
      await handle?.close().catch(() => {});
    }
  })();
}

function deriveTargetUrl(scriptBytes) {
  let parsed;
  try {
    parsed = parseJsonStrict(scriptBytes);
  } catch {
    throw mainError("agent_target_unavailable");
  }
  if (parsed?.schema_id !== SCRIPT_SCHEMA ||
      typeof parsed.target_hostname !== "string") {
    throw mainError("agent_target_unavailable");
  }
  try {
    const hostname = validateBookedHostname(parsed.target_hostname);
    return `https://${hostname}/`;
  } catch {
    throw mainError("agent_target_unavailable");
  }
}

function makeDefaultReplayConsumer({
  replayLedger,
  fsModule,
  platform,
  uid,
  ledgerDirectory,
  privateAcl,
  env,
}) {
  if (replayLedger !== undefined) {
    if (replayLedger === null ||
        typeof replayLedger.consumeReplayLedger !== "function") {
      throw mainError("agent_private_ledger_unavailable");
    }
    return replayLedger.consumeReplayLedger.bind(replayLedger);
  }
  if (platform === "win32" && ledgerDirectory !== undefined) {
    throw mainError("windows_private_ledger_unavailable");
  }
  const ledger = ledgerDirectory === undefined
    ? createDefaultPrivateReplayLedgerFs({
        fsModule,
        platform,
        uid,
        privateAcl,
        env,
      })
    : createPrivateReplayLedgerFs({
        directory: ledgerDirectory,
        fsModule,
        platform,
        uid,
      });
  let initialized;
  return async (input) => {
    initialized ??= ledger.initialize?.() ?? Promise.resolve(ledger);
    const store = await initialized;
    return store.consumeReplayLedger(input);
  };
}

function validateTargetUrl(targetUrl) {
  if (typeof targetUrl !== "string" || !TARGET_URL.test(targetUrl)) {
    throw mainError("agent_target_url_invalid");
  }
  let parsed;
  try {
    parsed = new URL(targetUrl);
    validateBookedTargetUrl(targetUrl, parsed.hostname);
  } catch {
    throw mainError("agent_target_url_invalid");
  }
  return targetUrl;
}

/**
 * Build the executable agent boundary from narrow runtime adapters. Production
 * defaults use Node built-ins; tests inject every filesystem, prompt, network,
 * identity, clock, ledger, and bundle side effect.
 *
 * @param {object} options
 * @returns {object}
 */
export function createOperatorAgentBoundary({
  env = process.env,
  platform = process.platform,
  uid = typeof process.getuid === "function" ? process.getuid() : -1,
  fsModule = nativeFs,
  ledgerDirectory,
  replayLedger,
  privateAcl: injectedPrivateAcl,
  trustedPublicKeySha256,
  targetUrl: configuredTargetUrl,
  readFile: readFileAdapter,
  promptIo = { input: process.stdin, output: process.stdout },
  nodeVersion = process.versions.node,
  readToken = readAgentTokenNoEcho,
  readCredential,
  laneIdentity,
  clientFactory,
  resolver = nativeLookup,
  requestFactory = https.request,
  randomBytes = nativeRandomBytes,
  now = Date.now,
  monotonic = () => performance.now(),
  sleep = (seconds) => new Promise((resolveSleep) => {
    setTimeout(resolveSleep, Math.ceil(seconds * 1000));
  }),
  timerApi = globalThis,
  localCollector,
  readBundleRows,
  writeBundle = writeOperatorClientBundleNode,
} = {}) {
  assertSupportedNodeVersion(nodeVersion);
  assertRealAgentEnvironment(env);
  const trustPin = trustedPublicKeySha256 ??
    env?.N4_AGENT_TRUSTED_PUBLIC_KEY_SHA256;
  if (typeof trustPin !== "string" || !TRUST_PIN.test(trustPin)) {
    throw mainError("agent_trust_pin_unavailable");
  }
  if (typeof now !== "function" ||
      typeof monotonic !== "function" ||
      typeof sleep !== "function" ||
      typeof resolver !== "function" ||
      typeof requestFactory !== "function" ||
      typeof randomBytes !== "function" ||
      typeof timerApi?.setTimeout !== "function" ||
      typeof timerApi?.clearTimeout !== "function" ||
      typeof fsModule?.lstat !== "function" ||
      typeof fsModule?.open !== "function" ||
      typeof promptIo?.input?.isTTY !== "boolean" ||
      typeof promptIo?.output?.isTTY !== "boolean" ||
      typeof readToken !== "function" ||
      typeof writeBundle !== "function") {
    throw mainError("agent_launcher_configuration_invalid");
  }
  if (typeof laneIdentity !== "function") {
    throw mainError("agent_operator_lane_unavailable");
  }
  if (localCollector === null ||
      typeof localCollector?.collect !== "function") {
    throw mainError("agent_local_collection_unavailable");
  }
  if (typeof readBundleRows !== "function") {
    throw mainError("agent_external_network_proof_unavailable");
  }
  if (configuredTargetUrl !== undefined) {
    validateTargetUrl(configuredTargetUrl);
  }
  const privateAcl = platform === "win32"
    ? injectedPrivateAcl ?? createWindowsPrivateAclAdapter({
        env,
        platform,
      })
    : undefined;
  const consumeReplayLedger = makeDefaultReplayConsumer({
    replayLedger,
    fsModule,
    platform,
    uid,
    ledgerDirectory,
    privateAcl,
    env,
  });
  const clock = Object.freeze({
    nowUtc: async () => canonicalNow(now),
    monotonic,
    sleep,
  });

  let targetUrl = configuredTargetUrl;
  const readInput = async (path, role) => {
    if (role !== "script" && role !== "claims") {
      throw mainError("agent_input_role_invalid");
    }
    let bytes;
    if (typeof readFileAdapter === "function") {
      bytes = await readFileAdapter(path, role);
    } else {
      bytes = await readOperatorFile({ path, fsModule, uid, role });
    }
    if (!(bytes instanceof Uint8Array) && typeof bytes !== "string") {
      throw mainError("agent_input_invalid");
    }
    if (role === "script" && targetUrl === undefined) {
      targetUrl = deriveTargetUrl(bytes);
    }
    return bytes;
  };

  const getClient = (candidate) => {
    if (typeof targetUrl !== "string") {
      throw mainError("agent_target_unavailable");
    }
    validateTargetUrl(targetUrl);
    if (candidate !== targetUrl) {
      throw mainError("agent_target_url_invalid");
    }
    const parsed = new URL(targetUrl);
    if (typeof clientFactory === "function") {
      return clientFactory({
        hostname: parsed.hostname,
        targetUrl,
        requestFactory,
        resolver,
        env,
        now,
        randomBytes,
        timerApi,
      });
    }
    const transport = createPinnedHttpsClient({
      hostname: parsed.hostname,
      targetUrl,
      resolver,
      requestFactory,
      env,
      now,
      randomBytes,
      timerApi,
    });
    return createPinnedPlayerClient({
      transport,
      hostname: parsed.hostname,
      targetUrl,
      now,
      timerApi,
    });
  };
  let cachedClient = null;
  const realClient = Object.create(null);
  for (const method of CLIENT_METHODS) {
    realClient[method] = async (args = {}) => {
      const candidate = args?.targetUrl;
      if (cachedClient === null) cachedClient = getClient(candidate);
      return cachedClient[method](args);
    };
  }

  const credentials = Object.freeze({
    async get(reference) {
      if (!["valid", "invalid"].includes(reference)) {
        throw mainError("agent_credential_reference_invalid");
      }
      if (typeof readCredential === "function") {
        return readCredential({ reference, promptIo });
      }
      const credential = await readPlayerCredentialNoEcho({
        input: promptIo.input,
        output: promptIo.output,
        credentialRef: reference,
      });
      return Object.freeze({
        kind: "credential-handle",
        handle: credential,
      });
    },
  });

  const lane = Object.freeze({
    async identity() {
      if (typeof laneIdentity !== "function") {
        throw mainError("agent_operator_lane_unavailable");
      }
      return laneIdentity();
    },
  });
  const canaries = Object.freeze({
    async get() {
      throw mainError("agent_canary_scan_unavailable");
    },
  });
  const local = Object.freeze({
    async collect(input) {
      if (localCollector === null ||
          typeof localCollector?.collect !== "function") {
        throw mainError("agent_local_collection_unavailable");
      }
      return localCollector.collect(input);
    },
  });
  const runner = Object.freeze({
    client: Object.freeze(realClient),
    lane,
    credentials,
    canaries,
    local,
    clock: Object.freeze({ monotonic, sleep }),
    async readBundleRows(input) {
      if (typeof readBundleRows !== "function") {
        throw mainError("agent_external_network_proof_unavailable");
      }
      return readBundleRows(input);
    },
  });
  const system = Object.freeze({
    clock,
    fs: Object.freeze({ consumeReplayLedger }),
  });
  const boundary = {
    readFile: readInput,
    trustedPublicKeySha256: trustPin,
    promptIo,
    readToken,
    sys: system,
    runner,
    writeBundle: (input) => writeBundle({
      ...input,
      privateAcl,
      platform,
    }),
  };
  Object.defineProperty(boundary, "targetUrl", {
    enumerable: true,
    get: () => targetUrl ?? "",
  });
  return Object.freeze(boundary);
}

export async function runPrivateLedgerSelfCheck({
  platform = process.platform,
  env = process.env,
  fsModule = nativeFs,
  privateAcl: injectedPrivateAcl,
  execFile,
} = {}) {
  try {
    if (platform !== "win32") {
      throw mainError("windows_private_ledger_unavailable");
    }
    const privateAcl = injectedPrivateAcl ?? createWindowsPrivateAclAdapter({
      env,
      platform,
      execFile,
    });
    const result = await privateAcl.selfCheck();
    if (typeof result?.resultSha256 !== "string" ||
        !/^[a-f0-9]{64}$/.test(result.resultSha256)) {
      throw mainError("windows_private_acl_output_invalid");
    }
    return Object.freeze({
      status: "PASS",
      reason: "windows_private_ledger_self_check_pass",
      scriptSha256: WINDOWS_PRIVATE_ACL_SCRIPT_SHA256,
      resultSha256: result.resultSha256,
    });
  } catch (error) {
    const reason = WINDOWS_PRIVATE_ACL_ERROR_CODES.includes(error?.code)
      ? error.code
      : "windows_private_ledger_unavailable";
    return Object.freeze({
      status: "FAIL",
      reason,
      scriptSha256: WINDOWS_PRIVATE_ACL_SCRIPT_SHA256,
      resultSha256: null,
    });
  }
}

export function renderPrivateLedgerSelfCheck(result) {
  const scriptDigest = WINDOWS_PRIVATE_ACL_SCRIPT_SHA256;
  const hasResultDigest = /^[a-f0-9]{64}$/.test(result?.resultSha256 ?? "");
  const passed = result?.status === "PASS" &&
    result.reason === "windows_private_ledger_self_check_pass" &&
    hasResultDigest &&
    result.scriptSha256 === WINDOWS_PRIVATE_ACL_SCRIPT_SHA256;
  const status = passed ? "[PASS]" : "[FAIL]";
  const reason = passed
    ? "windows_private_ledger_self_check_pass"
    : result?.status !== "PASS" &&
        WINDOWS_PRIVATE_ACL_ERROR_CODES.includes(result?.reason)
      ? result.reason
      : "windows_private_acl_output_invalid";
  const resultDigest = passed
    ? ` result_sha256=${result.resultSha256}`
    : "";
  return `${status} ${reason} script_sha256=${scriptDigest}${resultDigest}\n`;
}

/**
 * Run the primary-signed operator workflow and return only a bounded status.
 *
 * @param {object} input
 * @returns {Promise<object>}
 */
export async function runOperatorAgentMain({
  argv = process.argv.slice(2),
  dependencies = {},
} = {}) {
  try {
    assertSupportedNodeVersion(
      dependencies.nodeVersion ?? process.versions.node,
    );
    const fileReader = dependencies.agentFileReader ??
      ((path) => readAgentBundleFile(path, dependencies.fsModule ?? nativeFs));
    await verifyApprovedAgentFiles({ readFile: fileReader });
    if (argv.length === 1 && argv[0] === "--check-private-ledger") {
      return runPrivateLedgerSelfCheck(dependencies);
    }
    const {
      agentFileReader: _agentFileReader,
      nodeVersion: _nodeVersion,
      ...boundaryDependencies
    } = dependencies;
    const boundary = createOperatorAgentBoundary(boundaryDependencies);
    return await runOperatorAgentCli({ argv, boundary });
  } catch (error) {
    return Object.freeze({
      status: "BLOCKED",
      reason: safeReason(error),
    });
  }
}

function isDirectExecution() {
  const entry = process.argv[1];
  if (typeof entry !== "string" || entry.length === 0) return false;
  return resolve(entry) === fileURLToPath(import.meta.url);
}

if (isDirectExecution()) {
  const argv = process.argv.slice(2);
  const result = await runOperatorAgentMain({
    argv,
    dependencies: {
      env: process.env,
      trustedPublicKeySha256:
        process.env.N4_AGENT_TRUSTED_PUBLIC_KEY_SHA256,
    },
  });
  const selfCheck = argv.length === 1 &&
    argv[0] === "--check-private-ledger";
  process.stdout.write(selfCheck
    ? renderPrivateLedgerSelfCheck(result)
    : `${JSON.stringify(result)}\n`);
  if (selfCheck
    ? result.status !== "PASS"
    : result.status !== "READY_FOR_PRIMARY_REVIEW") process.exitCode = 2;
}

