// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { writeOperatorClientBundle } from "./bundle.mjs";
import { readAgentTokenNoEcho } from "./no-echo-prompt.mjs";
import { authorizeOperatorAgent } from "./authorization.mjs";
import { verifySignedScript } from "./verify-script.mjs";
import { runOperatorStepScript } from "./step-runner.mjs";

const VALUE_FLAGS = Object.freeze([
  "--script",
  "--claims",
  "--bundle-out",
]);
const SECRET_ARG = /(?:(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|(?:^|\s)Bearer\s+[A-Za-z0-9._~-]+|\b(?:token|secret|password|passwd|credential|invitation|invite|cookie|authorization|private[_ -]?key|api[_ -]?key|session[_ -]?id)\b|https?:\/\/|(?:^|\W)(?:sk-[A-Za-z0-9]{12,}|gh[pousr]_[A-Za-z0-9]{12,})(?:$|\W))/i;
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
const SAFE_REASON = /^[a-z][a-z0-9_]{0,63}$/;

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function safeReason(error, fallback) {
  const reason = error?.code ?? error?.message;
  return typeof reason === "string" && SAFE_REASON.test(reason)
    ? reason
    : fallback;
}

function blocked(reason) {
  return Object.freeze({ status: "BLOCKED", reason });
}

function validateBoundary(boundary) {
  return isRecord(boundary) &&
    typeof boundary.readFile === "function" &&
    typeof boundary.targetUrl === "string" &&
    typeof boundary.trustedPublicKeySha256 === "string" &&
    isRecord(boundary.promptIo) &&
    isRecord(boundary.sys) &&
    isRecord(boundary.sys.clock) &&
    typeof boundary.sys.clock.nowUtc === "function" &&
    isRecord(boundary.sys.fs) &&
    typeof boundary.sys.fs.consumeReplayLedger === "function" &&
    isRecord(boundary.runner) &&
    isRecord(boundary.runner.client) &&
    isRecord(boundary.runner.lane) &&
    isRecord(boundary.runner.clock) &&
    typeof boundary.runner.readBundleRows === "function";
}

function instrumentClient(client, nowUtc, timing) {
  const wrapped = Object.create(null);
  for (const method of CLIENT_METHODS) {
    const descriptor = Object.getOwnPropertyDescriptor(client, method);
    if (descriptor === undefined ||
        !Object.hasOwn(descriptor, "value") ||
        typeof descriptor.value !== "function") {
      continue;
    }
    wrapped[method] = async (...args) => {
      let started;
      try {
        started = await nowUtc();
      } catch {
        throw new TypeError("agent_cli_clock_unavailable");
      }
      if (typeof started !== "string") {
        throw new TypeError("agent_cli_clock_unavailable");
      }
      timing.startedUtc ??= started;
      try {
        return await descriptor.value.apply(client, args);
      } finally {
        try {
          const ended = await nowUtc();
          if (typeof ended !== "string") {
            throw new TypeError("agent_cli_clock_unavailable");
          }
          timing.endedUtc = ended;
        } catch {
          throw new TypeError("agent_cli_clock_unavailable");
        }
      }
    };
  }
  return wrapped;
}

/**
 * Parse only the three operator file/directory options. Secret material is
 * refused before paths are read or the token prompt is opened.
 *
 * @param {string[]} argv
 * @returns {Readonly<{script:string,claims:string,bundleOut:string}>}
 */
export function parseOperatorAgentArgv(argv) {
  if (!Array.isArray(argv) ||
      argv.some((value) => typeof value !== "string" ||
        value.length === 0 ||
        value.includes("\0") ||
        SECRET_ARG.test(value))) {
    throw new TypeError("agent_cli_arguments_invalid");
  }
  const parsed = Object.create(null);
  for (let index = 0; index < argv.length;) {
    const flag = argv[index];
    if (!VALUE_FLAGS.includes(flag) ||
        Object.hasOwn(parsed, flag) ||
        index + 1 >= argv.length) {
      throw new TypeError("agent_cli_arguments_invalid");
    }
    const value = argv[index + 1];
    if (value.startsWith("-") ||
        SECRET_ARG.test(value) ||
        value.trim() !== value) {
      throw new TypeError("agent_cli_arguments_invalid");
    }
    parsed[flag] = value;
    index += 2;
  }
  if (VALUE_FLAGS.some((flag) => !Object.hasOwn(parsed, flag))) {
    throw new TypeError("agent_cli_arguments_invalid");
  }
  return Object.freeze({
    script: parsed["--script"],
    claims: parsed["--claims"],
    bundleOut: parsed["--bundle-out"],
  });
}

/**
 * Run the verified operator protocol through injected local and public-client
 * boundaries. No default network, browser, filesystem, or process adapter is
 * created by this function.
 *
 * @param {{argv:string[],boundary:object}} input
 * @returns {Promise<object>}
 */
export async function runOperatorAgentCli({
  argv = process.argv.slice(2),
  boundary,
} = {}) {
  let paths;
  try {
    paths = parseOperatorAgentArgv(argv);
  } catch {
    return blocked("agent_cli_arguments_invalid");
  }
  if (!validateBoundary(boundary) ||
      typeof boundary.promptIo.input?.isTTY !== "boolean" ||
      typeof boundary.promptIo.output?.isTTY !== "boolean" ||
      typeof boundary.runner.credentials?.get !== "function" ||
      typeof boundary.runner.canaries?.get !== "function" ||
      typeof boundary.runner.local?.collect !== "function") {
    return blocked("agent_cli_boundary_unavailable");
  }

  let scriptBytes;
  let claimsBytes;
  try {
    [scriptBytes, claimsBytes] = await Promise.all([
      boundary.readFile(paths.script),
      boundary.readFile(paths.claims),
    ]);
  } catch {
    return blocked("agent_cli_input_unavailable");
  }

  let nowUtc;
  try {
    nowUtc = await boundary.sys.clock.nowUtc();
    verifySignedScript({
      scriptBytes,
      claimsBytes,
      targetUrl: boundary.targetUrl,
      trustedPublicKeySha256: boundary.trustedPublicKeySha256,
      nowUtc,
    });
  } catch (error) {
    return blocked(safeReason(error, "agent_cli_verification_failed"));
  }

  let token = "";
  let authorization;
  try {
    token = await readAgentTokenNoEcho({
      input: boundary.promptIo.input,
      output: boundary.promptIo.output,
    });
    authorization = await authorizeOperatorAgent({
      scriptBytes,
      claimsBytes,
      token,
      targetUrl: boundary.targetUrl,
      trustedPublicKeySha256: boundary.trustedPublicKeySha256,
      nowUtc,
      sys: boundary.sys,
    });
  } catch (error) {
    return blocked(safeReason(error, "agent_cli_authorization_failed"));
  } finally {
    token = "";
  }

  const timing = { startedUtc: null, endedUtc: null };
  const client = instrumentClient(
    boundary.runner.client,
    boundary.sys.clock.nowUtc,
    timing,
  );
  let runResult;
  try {
    runResult = await runOperatorStepScript({
      authorization,
      client,
      lane: boundary.runner.lane,
      credentials: boundary.runner.credentials,
      canaries: boundary.runner.canaries,
      local: boundary.runner.local,
      sys: {
        clock: boundary.runner.clock,
      },
    });
  } catch {
    return blocked("agent_cli_runner_failed");
  }
  if (!isRecord(runResult) ||
      runResult.status !== "READY_FOR_PRIMARY_REVIEW") {
    const reason = typeof runResult?.blocked_reason === "string" &&
      SAFE_REASON.test(runResult.blocked_reason)
      ? runResult.blocked_reason
      : "agent_cli_runner_blocked";
    return blocked(reason);
  }

  let rows;
  let endedUtc;
  try {
    rows = await boundary.runner.readBundleRows({
      authorization,
      runResult,
    });
    endedUtc = await boundary.sys.clock.nowUtc();
  } catch {
    return blocked("agent_cli_bundle_rows_unavailable");
  }
  const startedUtc = timing.startedUtc ?? authorization.script.not_before_utc;
  const segment = {
    authorization,
    started_utc: startedUtc,
    ended_utc: timing.endedUtc ?? endedUtc,
    rows,
  };
  const writeBundle = boundary.writeBundle ?? writeOperatorClientBundle;
  if (typeof writeBundle !== "function") {
    return blocked("agent_cli_bundle_unavailable");
  }
  let bundle;
  try {
    bundle = await writeBundle({
      segments: [segment],
      outputDirectory: paths.bundleOut,
    });
  } catch (error) {
    return blocked(safeReason(error, "agent_cli_bundle_failed"));
  }
  if (!isRecord(bundle) ||
      bundle.status !== "READY_FOR_PRIMARY_REVIEW" ||
      typeof bundle.bundle_sha256 !== "string" ||
      !/^[a-f0-9]{64}$/.test(bundle.bundle_sha256) ||
      !Number.isSafeInteger(bundle.row_count) ||
      bundle.row_count < 1) {
    return blocked("agent_cli_bundle_invalid");
  }
  return Object.freeze({
    status: "READY_FOR_PRIMARY_REVIEW",
    booking_id: authorization.claims.booking_id,
    run_id: authorization.claims.run_id,
    cell: authorization.claims.cell,
    script_sha256: authorization.scriptSha256,
    bundle_sha256: bundle.bundle_sha256,
    row_count: bundle.row_count,
  });
}
