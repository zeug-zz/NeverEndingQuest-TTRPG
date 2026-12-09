// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { authorizeOperatorAgent } from "./authorization.mjs";
import { readAgentTokenNoEcho } from "./no-echo-prompt.mjs";
import { runOperatorStepScript } from "./step-runner.mjs";
import { verifySignedScript } from "./verify-script.mjs";

const FLAGS = new Set(["--script", "--claims", "--bundle-out"]);
const SHA256 = /^[a-f0-9]{64}$/;
const SAFE_REASON = /^[a-z][a-z0-9_]{0,63}$/;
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
const VERDICTS = new Set([
  "READY_FOR_PRIMARY_REVIEW",
  "FAIL",
  "BLOCKED",
]);
const SECRET_ARGUMENT_PATTERNS = Object.freeze([
  /-----BEGIN [A-Z ]*PRIVATE KEY-----/,
  /\b(?:sk-[A-Za-z0-9]{12,}|gh[pousr]_[A-Za-z0-9]{12,})\b/,
  /\b(?:token|secret|password|passwd|credential|invitation|invite|cookie|authorization|private[_ -]?key|api[_ -]?key|session[_ -]?id)\b/i,
  /(?:^|\s)Bearer\s+[A-Za-z0-9._~-]+/i,
  /(?:^|[?&])(?:token|secret|password|credential|invitation|invite|cookie|authorization)=/i,
  /(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])/,
  /(?:^|[\\/])[A-Za-z0-9_-]{32,128}(?:$|[\\/])/,
  /^[A-Za-z0-9_-]{43}$/,
  /https?:\/\//i,
]);

function isRecord(value) {
  return value !== null &&
    typeof value === "object" &&
    !Array.isArray(value);
}

function exactKeys(value, keys) {
  if (!isRecord(value)) return false;
  const prototype = Object.getPrototypeOf(value);
  const ownKeys = Reflect.ownKeys(value);
  return (prototype === Object.prototype || prototype === null) &&
    ownKeys.length === keys.length &&
    ownKeys.every((key) => typeof key === "string") &&
    [...ownKeys].sort().join("\0") === [...keys].sort().join("\0") &&
    keys.every((key) => {
      const descriptor = Object.getOwnPropertyDescriptor(value, key);
      return descriptor !== undefined &&
        Object.hasOwn(descriptor, "value") &&
        descriptor.enumerable === true;
  });
}

function observationsByScenario(script, observations) {
  if (!Array.isArray(script?.scenarios) ||
      script.scenarios.length === 0 ||
      new Set(script.scenarios).size !== script.scenarios.length ||
      !Array.isArray(script.steps) ||
      !Array.isArray(observations) ||
      observations.length !== script.steps.length) {
    return null;
  }
  const declaredScenarios = new Set(script.scenarios);
  const groups = new Map();
  let current = [];
  for (let index = 0; index < script.steps.length; index += 1) {
    const step = script.steps[index];
    const observation = observations[index];
    if (!exactKeys(observation, ["step_id", "type", "result"]) ||
        observation.step_id !== step.step_id ||
        observation.type !== step.type) {
      return null;
    }
    current.push(observation);
    if (step.type === "collect") {
      const scenario = step.params?.scenario_id;
      if (!declaredScenarios.has(scenario) || groups.has(scenario)) {
        return null;
      }
      groups.set(scenario, Object.freeze([...current]));
      current = [];
    }
  }
  if (current.length !== 0 ||
      groups.size !== script.scenarios.length ||
      script.scenarios.some((scenario) => !groups.has(scenario))) {
    return null;
  }
  return groups;
}

function secretLooking(value) {
  return SECRET_ARGUMENT_PATTERNS.some((pattern) => pattern.test(value));
}

/**
 * Parse only the three approved path flags. This function performs no I/O.
 *
 * @param {string[]} argv
 * @returns {Readonly<object>}
 */
export function parseOperatorAgentCliArguments(argv) {
  if (!Array.isArray(argv) ||
      argv.some((value) => typeof value !== "string" || value.includes("\0"))) {
    return Object.freeze({
      valid: false,
      reason: "agent_cli_arguments_invalid",
    });
  }
  const values = Object.create(null);
  for (let index = 0; index < argv.length; index += 1) {
    const flag = argv[index];
    if (!FLAGS.has(flag)) {
      return Object.freeze({
        valid: false,
        reason: "agent_cli_flag_unknown",
      });
    }
    if (Object.hasOwn(values, flag)) {
      return Object.freeze({
        valid: false,
        reason: "agent_cli_flag_duplicate",
      });
    }
    const value = argv[index + 1];
    if (typeof value !== "string" ||
        value.length === 0 ||
        value.startsWith("-") ||
        value.trim() !== value) {
      return Object.freeze({
        valid: false,
        reason: "agent_cli_flag_value_missing",
      });
    }
    if (secretLooking(value)) {
      return Object.freeze({
        valid: false,
        reason: "agent_cli_secret_argv",
      });
    }
    values[flag] = value;
    index += 1;
  }
  if (Object.keys(values).length !== FLAGS.size) {
    return Object.freeze({
      valid: false,
      reason: "agent_cli_arguments_incomplete",
    });
  }
  return Object.freeze({
    valid: true,
    reason: null,
    scriptPath: values["--script"],
    claimsPath: values["--claims"],
    bundleOut: values["--bundle-out"],
  });
}

/**
 * Parse the approved command-line paths and normalize every refusal to the
 * CLI's stable, non-sensitive error code.
 *
 * @param {string[]} argv
 * @returns {Readonly<object>}
 */
export function parseOperatorAgentArgv(argv) {
  const parsed = parseOperatorAgentCliArguments(argv);
  if (!parsed.valid) {
    throw new TypeError("agent_cli_arguments_invalid");
  }
  return Object.freeze({
    script: parsed.scriptPath,
    claims: parsed.claimsPath,
    bundleOut: parsed.bundleOut,
  });
}

function validBoundary(boundary) {
  return isRecord(boundary) &&
    typeof boundary.readFile === "function" &&
    typeof boundary.targetUrl === "string" &&
    typeof boundary.trustedPublicKeySha256 === "string" &&
    SHA256.test(boundary.trustedPublicKeySha256) &&
    isRecord(boundary.promptIo) &&
    isRecord(boundary.sys) &&
    isRecord(boundary.sys.clock) &&
    typeof boundary.sys.clock.nowUtc === "function" &&
    isRecord(boundary.sys.fs) &&
    typeof boundary.sys.fs.consumeReplayLedger === "function" &&
    typeof boundary.writeBundle === "function" &&
    isRecord(boundary.runner) &&
    isRecord(boundary.runner.client) &&
    isRecord(boundary.runner.lane) &&
    isRecord(boundary.runner.clock) &&
    typeof boundary.runner.readBundleRows === "function";
}

function blocked(reason) {
  return Object.freeze({
    status: "BLOCKED",
    reason,
  });
}

function safeFailureReason(error, fallback) {
  const code = error?.code ?? error?.message;
  return typeof code === "string" && SAFE_REASON.test(code)
    ? code
    : fallback;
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
 * Execute the operator agent using argv paths and injected I/O/runtime ports.
 * No secret is read from argv or returned, and no default network port exists.
 *
 * @param {string[]} argv
 * @param {object} ports
 * @returns {Promise<Readonly<object>>}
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
  if (!validBoundary(boundary) ||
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
      boundary.readFile(paths.script, "script"),
      boundary.readFile(paths.claims, "claims"),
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
    return blocked(safeFailureReason(error, "agent_cli_verification_failed"));
  }

  let token = "";
  let authorization;
  try {
    token = typeof boundary.readToken === "function"
      ? await boundary.readToken({
        input: boundary.promptIo.input,
        output: boundary.promptIo.output,
      })
      : await readAgentTokenNoEcho({
        input: boundary.promptIo.input,
        output: boundary.promptIo.output,
      });
    authorization = await authorizeOperatorAgent({
      scriptBytes,
      claimsBytes,
      token,
      targetUrl: boundary.targetUrl,
      trustedPublicKeySha256: boundary.trustedPublicKeySha256,
      sys: boundary.sys,
    });
  } catch (error) {
    return blocked(safeFailureReason(error, "agent_cli_authorization_failed"));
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
      !VERDICTS.has(runResult.status) ||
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
    const groupedObservations = observationsByScenario(
      authorization.script,
      runResult.observations,
    );
    const expectedScenarios = authorization.script.scenarios;
    const observedScenarios = new Set();
    if (groupedObservations === null ||
        !Array.isArray(rows) ||
        rows.length !== expectedScenarios.length) {
      throw new TypeError("agent_cli_observations_invalid");
    }
    for (const row of rows) {
      if (!exactKeys(row, ["scenario", "party_shape", "result"]) ||
          !expectedScenarios.includes(row.scenario) ||
          observedScenarios.has(row.scenario) ||
          row.party_shape !== authorization.claims.party_shape) {
        throw new TypeError("agent_cli_observations_invalid");
      }
      observedScenarios.add(row.scenario);
    }
    if (expectedScenarios.some((scenario) => !observedScenarios.has(scenario))) {
      throw new TypeError("agent_cli_observations_invalid");
    }
    rows = rows.map((row) => Object.freeze({
      ...row,
      observations: groupedObservations.get(row.scenario),
    }));
  } catch (error) {
    return blocked(safeFailureReason(error, "agent_cli_bundle_rows_unavailable"));
  }
  const startedUtc = timing.startedUtc ?? authorization.script.not_before_utc;
  const segment = {
    authorization,
    started_utc: startedUtc,
    ended_utc: timing.endedUtc ?? endedUtc,
    rows,
  };
  let bundle;
  try {
    bundle = await boundary.writeBundle({
      segments: [segment],
      outputDirectory: paths.bundleOut,
    });
  } catch (error) {
    return blocked(safeFailureReason(error, "agent_cli_bundle_failed"));
  }
  if (!isRecord(bundle) ||
      bundle.status !== "READY_FOR_PRIMARY_REVIEW" ||
      typeof bundle.bundle_sha256 !== "string" ||
      !SHA256.test(bundle.bundle_sha256) ||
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

/**
 * Main argv-only entry. A runtime must inject all filesystem, prompt, and
 * operator-lane ports; importing or invoking this module creates no I/O.
 *
 * @param {string[]} argv
 * @param {object} ports
 * @returns {Promise<Readonly<object>>}
 */
export const main = runOperatorAgentCli;
