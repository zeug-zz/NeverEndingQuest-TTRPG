// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash } from "node:crypto";
import { canonicalize } from "./canonical-json.mjs";
import { isCanaryHandle, isCredentialHandle } from "../contracts.mjs";
import { validateBookedHostname } from "./real/pinned-origin.mjs";
import { isOperatorAgentAuthorization } from "./authorization.mjs";
import {
  validateStepOutput,
  validateStepScript,
} from "./step-script-schema.mjs";

const MAX_START_WAIT_MS = 120_000;
const CONDITION_POLL_MS = 250;
const OUTPUT_SHA256 = /^[a-f0-9]{64}$/;
const CLIENT_METHODS = Object.freeze({
  login: "login",
  snapshot: "snapshot",
  select_pc: "selectPc",
  submit: "submit",
  await_condition: "observeCondition",
  reconnect: "reconnect",
  stale_session_probe: "staleSessionProbe",
  stale_asset_probe: "staleAssetProbe",
  host_surface_probe: "probeHostSurface",
  canary_scan: "scanCanary",
  disconnect: "disconnect",
});

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function utcMilliseconds(value) {
  if (typeof value !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) {
    return null;
  }
  const milliseconds = Date.parse(value);
  if (!Number.isFinite(milliseconds) ||
      new Date(milliseconds).toISOString().replace(".000Z", "Z") !== value) {
    return null;
  }
  return milliseconds;
}

function digest(value) {
  return createHash("sha256").update(canonicalize(value), "utf8").digest("hex");
}

function isPublicDnsHostname(hostname) {
  try {
    validateBookedHostname(hostname);
    return true;
  } catch {
    return false;
  }
}

function hasMethod(receiver, method) {
  if (!isRecord(receiver)) return false;
  const descriptor = Object.getOwnPropertyDescriptor(receiver, method);
  return descriptor !== undefined &&
    Object.hasOwn(descriptor, "value") &&
    typeof descriptor.value === "function";
}

function frozenOutput(stepType, output) {
  if (!validateStepOutput(stepType, output)) return null;
  return Object.freeze({ ...output });
}

function makeResult(authorization, status, observations, blockedAt, reason) {
  const result = {
    status,
    script_sha256: authorization?.scriptSha256,
    booking_id: authorization?.claims?.booking_id,
    run_id: authorization?.claims?.run_id,
    cell: authorization?.claims?.cell,
    party_shape: authorization?.claims?.party_shape,
    target_hostname: authorization?.target?.hostname,
    observations: Object.freeze([...observations]),
  };
  if (blockedAt !== undefined) result.blocked_at_step = blockedAt;
  if (reason !== undefined) result.blocked_reason = reason;
  return Object.freeze(result);
}

function refusal(reason) {
  return Object.freeze({ status: "BLOCKED", blocked_reason: reason });
}

function validateAuthorization(authorization) {
  if (!isOperatorAgentAuthorization(authorization) ||
      !isRecord(authorization) ||
      typeof authorization.assertCurrent !== "function" ||
      authorization.tokenConsumption?.consumed !== true ||
      authorization.tokenConsumption?.uses !== 1 ||
      !isRecord(authorization.claims) ||
      !exactKeys(authorization.claims.client, [
        "os",
        "os_version",
        "browser",
        "browser_version",
      ]) ||
      !Array.isArray(authorization.claims.scenarios) ||
      !exactKeys(authorization.target, ["hostname", "origin"])) {
    return null;
  }
  let script;
  try {
    script = validateStepScript(authorization.script, {
      operationIds: authorization.claims.operation_ids,
    });
  } catch {
    return null;
  }
  const hostname = authorization.target.hostname;
  const expectedOrigin = `https://${hostname}`;
  let parsedOrigin;
  try {
    parsedOrigin = new URL(authorization.target.origin);
  } catch {
    return null;
  }
  if (typeof hostname !== "string" ||
      !isPublicDnsHostname(hostname) ||
      authorization.target.origin !== expectedOrigin ||
      parsedOrigin.protocol !== "https:" ||
      parsedOrigin.hostname !== hostname ||
      parsedOrigin.origin !== expectedOrigin ||
      script.target_hostname !== hostname ||
      script.script_sha256 !== authorization.scriptSha256 ||
      script.script_sha256 !== authorization.claims.script_sha256 ||
      script.booking_id !== authorization.claims.booking_id ||
      script.run_id !== authorization.claims.run_id ||
      script.source_sha !== authorization.claims.source_sha ||
      script.manifest_sha256 !== authorization.claims.manifest_sha256 ||
      script.cell !== authorization.claims.cell ||
      script.party_shape !== authorization.claims.party_shape ||
      [...script.scenarios].sort().join("\0") !==
        [...authorization.claims.scenarios].sort().join("\0")) {
    return null;
  }
  return Object.freeze({
    script,
    targetUrl: `${expectedOrigin}/`,
    startMs: utcMilliseconds(script.not_before_utc),
    endMs: utcMilliseconds(script.not_after_utc),
  });
}

function resolveStepReferences(params, outputs) {
  const resolved = Object.create(null);
  for (const [key, value] of Object.entries(params)) {
    if (exactKeys(value, ["from_step", "field"])) {
      const prior = outputs.get(value.from_step);
      if (!prior || !Object.hasOwn(prior, value.field)) return null;
      resolved[key] = prior[value.field];
    } else {
      resolved[key] = value;
    }
  }
  return Object.freeze(resolved);
}

function safeObservations(outputs) {
  return Object.freeze(Object.fromEntries(outputs));
}

async function readCurrent(authorization) {
  try {
    const value = await authorization.assertCurrent();
    return utcMilliseconds(value);
  } catch {
    return null;
  }
}

async function waitUntilStart({
  authorization,
  clock,
  startMs,
  endMs,
}) {
  let nowMs = await readCurrent(authorization);
  if (nowMs === null || nowMs >= endMs) return "script_expired";
  if (startMs - nowMs > MAX_START_WAIT_MS) return "not_before_too_far";

  while (nowMs < startMs) {
    if (typeof clock?.sleep !== "function") return "clock_unavailable";
    const previousMs = nowMs;
    const sleepMs = Math.min(startMs - nowMs, endMs - nowMs);
    if (sleepMs <= 0) return "script_expired";
    try {
      await clock.sleep(sleepMs / 1000);
    } catch {
      return "clock_unavailable";
    }
    nowMs = await readCurrent(authorization);
    if (nowMs === null || nowMs >= endMs) return "script_expired";
    if (nowMs <= previousMs) return "clock_no_progress";
  }
  return null;
}

async function currentRequestBudget(authorization, endMs) {
  const nowMs = await readCurrent(authorization);
  const startMs = utcMilliseconds(authorization.script.not_before_utc);
  if (nowMs === null || nowMs < startMs || nowMs >= endMs) return null;
  return Object.freeze({
    nowMs,
    timeoutMs: endMs - nowMs,
  });
}

async function executeCondition({
  authorization,
  clock,
  client,
  targetUrl,
  step,
  outputs,
  endMs,
}) {
  if (typeof clock?.monotonic !== "function" ||
      typeof clock?.sleep !== "function") {
    return { reason: "clock_unavailable" };
  }
  const params = resolveStepReferences(step.params, outputs);
  if (params === null) return { reason: "step_reference_invalid" };

  let started;
  try {
    started = await clock.monotonic();
  } catch {
    return { reason: "clock_unavailable" };
  }
  if (typeof started !== "number" || !Number.isFinite(started) || started < 0) {
    return { reason: "clock_unavailable" };
  }
  const deadline = started + step.params.timeout_ms / 1000;
  let lastEvidenceSha256 = null;
  let elapsedMs = 0;

  while (true) {
    const budget = await currentRequestBudget(authorization, endMs);
    if (budget === null) return { reason: "script_expired" };
    let nowMonotonic;
    try {
      nowMonotonic = await clock.monotonic();
    } catch {
      return { reason: "clock_unavailable" };
    }
    if (typeof nowMonotonic !== "number" ||
        !Number.isFinite(nowMonotonic) ||
        nowMonotonic < started) {
      return { reason: "clock_unavailable" };
    }
    elapsedMs = Math.min(
      step.params.timeout_ms,
      Math.max(0, Math.floor((nowMonotonic - started) * 1000)),
    );
    const remainingMs = Math.min(
      step.params.timeout_ms - elapsedMs,
      budget.timeoutMs,
    );
    if (remainingMs <= 0 || nowMonotonic >= deadline) {
      return {
        timedOut: true,
        output: lastEvidenceSha256 === null
          ? null
          : Object.freeze({
              condition: step.params.condition,
              observed: false,
              elapsed_ms: step.params.timeout_ms,
              evidence_sha256: lastEvidenceSha256,
            }),
      };
    }

    let observation;
    try {
      observation = await client.observeCondition({
        targetUrl,
        condition: step.params.condition,
        params,
        previous_steps: safeObservations(outputs),
        timeout_ms: Math.max(1, Math.floor(remainingMs)),
      });
    } catch {
      return { reason: "client_step_failed" };
    }
    if (!exactKeys(observation, ["observed", "evidence_sha256"]) ||
        typeof observation.observed !== "boolean" ||
        typeof observation.evidence_sha256 !== "string" ||
        !OUTPUT_SHA256.test(observation.evidence_sha256)) {
      return { reason: "client_observation_invalid" };
    }
    lastEvidenceSha256 = observation.evidence_sha256;

    const afterBudget = await currentRequestBudget(authorization, endMs);
    if (afterBudget === null) return { reason: "script_expired" };
    try {
      nowMonotonic = await clock.monotonic();
    } catch {
      return { reason: "clock_unavailable" };
    }
    if (typeof nowMonotonic !== "number" ||
        !Number.isFinite(nowMonotonic) ||
        nowMonotonic < started) {
      return { reason: "clock_unavailable" };
    }
    elapsedMs = Math.min(
      step.params.timeout_ms,
      Math.max(0, Math.floor((nowMonotonic - started) * 1000)),
    );
    if (nowMonotonic >= deadline || elapsedMs >= step.params.timeout_ms) {
      return {
        timedOut: true,
        output: Object.freeze({
          condition: step.params.condition,
          observed: false,
          elapsed_ms: step.params.timeout_ms,
          evidence_sha256: lastEvidenceSha256,
        }),
      };
    }
    if (observation.observed) {
      return {
        output: Object.freeze({
          condition: step.params.condition,
          observed: true,
          elapsed_ms: elapsedMs,
          evidence_sha256: observation.evidence_sha256,
        }),
      };
    }

    const remainingWaitMs = Math.min(
      (deadline - nowMonotonic) * 1000,
      afterBudget.timeoutMs,
    );
    const sleepSeconds = Math.max(
      0,
      Math.min(CONDITION_POLL_MS, remainingWaitMs) / 1000,
    );
    if (sleepSeconds <= 0) {
      return {
        timedOut: true,
        output: Object.freeze({
          condition: step.params.condition,
          observed: false,
          elapsed_ms: step.params.timeout_ms,
          evidence_sha256: lastEvidenceSha256,
        }),
      };
    }
    let beforeSleep;
    try {
      beforeSleep = nowMonotonic;
      await clock.sleep(sleepSeconds);
      nowMonotonic = await clock.monotonic();
    } catch {
      return { reason: "clock_unavailable" };
    }
    if (typeof nowMonotonic !== "number" ||
        !Number.isFinite(nowMonotonic) ||
        nowMonotonic <= beforeSleep) {
      return { reason: "clock_no_progress" };
    }
  }
}

async function executeReconnect({
  authorization,
  clock,
  client,
  targetUrl,
  step,
  endMs,
}) {
  let lastOutput = null;
  for (let attempt = 1; attempt <= step.params.max_attempts; attempt += 1) {
    const budget = await currentRequestBudget(authorization, endMs);
    if (budget === null) return { reason: "script_expired" };
    let output;
    try {
      output = await client.reconnect({
        targetUrl,
        attempt,
        max_attempts: step.params.max_attempts,
        timeout_ms: budget.timeoutMs,
      });
    } catch {
      return { reason: "client_step_failed" };
    }
    const safe = frozenOutput(step.type, output);
    if (!safe) return { reason: "client_observation_invalid" };
    const after = await currentRequestBudget(authorization, endMs);
    if (after === null) return { reason: "script_expired" };
    lastOutput = safe;
    if (safe.outcome === "connected" ||
        attempt === step.params.max_attempts) {
      return { output: safe };
    }

    if (typeof clock?.monotonic !== "function" ||
        typeof clock?.sleep !== "function") {
      return { reason: "clock_unavailable" };
    }
    const sleepMs = Math.min(step.params.backoff_ms, after.timeoutMs);
    if (sleepMs <= 0) return { reason: "script_expired" };
    let beforeSleep;
    let afterSleep;
    try {
      beforeSleep = await clock.monotonic();
      await clock.sleep(sleepMs / 1000);
      afterSleep = await clock.monotonic();
    } catch {
      return { reason: "clock_unavailable" };
    }
    if (typeof beforeSleep !== "number" ||
        typeof afterSleep !== "number" ||
        !Number.isFinite(beforeSleep) ||
        !Number.isFinite(afterSleep) ||
        afterSleep <= beforeSleep) {
      return { reason: "clock_no_progress" };
    }
  }
  return { output: lastOutput };
}

/**
 * Run a verified D19 script through explicitly allowlisted public-client
 * methods. The only URL passed to those methods is the booked HTTPS origin.
 *
 * @param {{authorization:object,client:object,lane:object,credentials?:object,canaries?:object,local?:object,sys:object}} input
 * @returns {Promise<object>}
 */
export async function runOperatorStepScript({
  authorization,
  client,
  lane,
  credentials,
  canaries,
  local,
  sys,
} = {}) {
  const verified = validateAuthorization(authorization);
  if (!verified) return refusal("authorization_invalid");
  const { script, targetUrl, startMs, endMs } = verified;
  if (startMs === null || endMs === null || startMs >= endMs) {
    return refusal("script_window_invalid");
  }
  if (typeof sys?.clock?.sleep !== "function" ||
      !hasMethod(lane, "identity")) {
    return makeResult(authorization, "BLOCKED", [], undefined, "runner_unavailable");
  }
  for (const step of script.steps) {
    const method = CLIENT_METHODS[step.type];
    if (method !== undefined && !hasMethod(client, method)) {
      return makeResult(
        authorization,
        "BLOCKED",
        [],
        step.step_id,
        "client_unavailable",
      );
    }
    if (step.type === "login" && !hasMethod(credentials, "get")) {
      return makeResult(
        authorization,
        "BLOCKED",
        [],
        step.step_id,
        "credential_unavailable",
      );
    }
    if (step.type === "canary_scan" && !hasMethod(canaries, "get")) {
      return makeResult(
        authorization,
        "BLOCKED",
        [],
        step.step_id,
        "canary_unavailable",
      );
    }
    if (step.type === "collect" && !hasMethod(local, "collect")) {
      return makeResult(
        authorization,
        "BLOCKED",
        [],
        step.step_id,
        "collector_unavailable",
      );
    }
  }

  const observations = [];
  const outputs = new Map();
  let laneIdentity;
  try {
    laneIdentity = await lane.identity();
  } catch {
    return makeResult(authorization, "BLOCKED", [], undefined, "lane_unavailable");
  }
  if (!exactKeys(laneIdentity, [
    "os",
    "os_version",
    "browser",
    "browser_version",
  ]) ||
      Object.keys(authorization.claims.client).some((key) =>
        laneIdentity[key] !== authorization.claims.client[key]
      )) {
    return makeResult(authorization, "BLOCKED", [], undefined, "lane_mismatch");
  }

  const startFailure = await waitUntilStart({
    authorization,
    clock: sys.clock,
    startMs,
    endMs,
  });
  if (startFailure !== null) {
    return makeResult(
      authorization,
      "BLOCKED",
      observations,
      undefined,
      startFailure,
    );
  }

  const recordOutput = (step, output) => {
    const safe = frozenOutput(step.type, output);
    if (!safe) return false;
    if (step.type === "await_condition" &&
        safe.condition !== step.params.condition) {
      return false;
    }
    if (step.type === "collect" &&
        (safe.scenario_id !== step.params.scenario_id ||
         safe.observation_count > script.steps.length)) {
      return false;
    }
    observations.push(Object.freeze({
      step_id: step.step_id,
      type: step.type,
      result: safe,
    }));
    outputs.set(step.step_id, safe);
    return true;
  };
  const runClientStep = async (step, method, args) => {
    const budget = await currentRequestBudget(authorization, endMs);
    if (budget === null) return { reason: "script_expired" };
    let output;
    try {
      output = await client[method]({
        targetUrl,
        timeout_ms: budget.timeoutMs,
        ...args,
      });
    } catch {
      return { reason: "client_step_failed" };
    }
    const after = await currentRequestBudget(authorization, endMs);
    if (after === null) return { reason: "script_expired" };
    const safe = frozenOutput(step.type, output);
    return safe ? { output: safe } : { reason: "client_observation_invalid" };
  };

  for (let index = 0; index < script.steps.length;) {
    const step = script.steps[index];
    if (step.type === "submit") {
      const batch = [];
      while (index < script.steps.length &&
             script.steps[index].type === "submit") {
        batch.push(script.steps[index]);
        index += 1;
      }
      const pending = [];
      let batchFailure = null;
      const prepared = [];
      for (const submitStep of batch) {
        const budget = await currentRequestBudget(authorization, endMs);
        if (budget === null) {
          batchFailure = {
            stepId: submitStep.step_id,
            reason: "script_expired",
          };
          break;
        }
        prepared.push({ step: submitStep, timeoutMs: budget.timeoutMs });
      }
      for (const preparedStep of prepared) {
        if (batchFailure !== null) break;
        try {
          // No await, condition poll, or delay separates adjacent submit calls.
          pending.push({
            step: preparedStep.step,
            promise: Promise.resolve(client.submit({
              targetUrl,
              timeout_ms: preparedStep.timeoutMs,
              action: preparedStep.step.params.action,
              request_id: preparedStep.step.params.request_id,
            })),
          });
        } catch {
          batchFailure = {
            stepId: preparedStep.step.step_id,
            reason: "client_step_failed",
          };
        }
      }
      const settled = await Promise.allSettled(
        pending.map((item) => item.promise),
      );
      for (let offset = 0; offset < settled.length; offset += 1) {
        const item = pending[offset];
        const settledItem = settled[offset];
        if (settledItem.status !== "fulfilled") {
          batchFailure ??= {
            stepId: item.step.step_id,
            reason: "client_step_failed",
          };
          continue;
        }
        const safe = frozenOutput(item.step.type, settledItem.value);
        if (!safe ||
            safe.request_id !== item.step.params.request_id) {
          batchFailure ??= {
            stepId: item.step.step_id,
            reason: "client_observation_invalid",
          };
          continue;
        }
        observations.push(Object.freeze({
          step_id: item.step.step_id,
          type: item.step.type,
          result: safe,
        }));
        outputs.set(item.step.step_id, safe);
      }
      const batchBudget = await currentRequestBudget(authorization, endMs);
      if (batchBudget === null) {
        batchFailure ??= {
          stepId: batch.at(-1)?.step_id,
          reason: "script_expired",
        };
      }
      if (batchFailure) {
        return makeResult(
          authorization,
          "BLOCKED",
          observations,
          batchFailure.stepId,
          batchFailure.reason,
        );
      }
      continue;
    }

    if (await currentRequestBudget(authorization, endMs) === null) {
      return makeResult(
        authorization,
        "BLOCKED",
        observations,
        step.step_id,
        "script_expired",
      );
    }

    let execution;
    if (step.type === "await_condition") {
      execution = await executeCondition({
        authorization,
        clock: sys.clock,
        client,
        targetUrl,
        step,
        outputs,
        endMs,
      });
    } else if (step.type === "reconnect") {
      execution = await executeReconnect({
        authorization,
        clock: sys.clock,
        client,
        targetUrl,
        step,
        endMs,
      });
    } else if (step.type === "login") {
      let credentialHandle;
      try {
        credentialHandle = await credentials.get(step.params.credential_ref);
      } catch {
        return makeResult(
          authorization,
          "BLOCKED",
          observations,
          step.step_id,
          "credential_unavailable",
        );
      }
      if (!isCredentialHandle(credentialHandle)) {
        return makeResult(
          authorization,
          "BLOCKED",
          observations,
          step.step_id,
          "credential_unavailable",
        );
      }
      execution = await runClientStep(step, "login", {
        credentialHandle,
        credential_ref: step.params.credential_ref,
      });
    } else if (step.type === "snapshot") {
      const params = resolveStepReferences(step.params, outputs);
      if (params === null) {
        return makeResult(
          authorization,
          "BLOCKED",
          observations,
          step.step_id,
          "step_reference_invalid",
        );
      }
      execution = await runClientStep(step, "snapshot", {
        ...(Object.hasOwn(params, "after_event_cursor")
          ? { after_event_cursor: params.after_event_cursor }
          : {}),
      });
    } else if (step.type === "select_pc") {
      execution = await runClientStep(step, "selectPc", {
        character_key: step.params.character_key,
      });
    } else if (step.type === "stale_session_probe") {
      execution = await runClientStep(step, "staleSessionProbe", {
        prior_identity_ref: step.params.prior_identity_ref,
      });
    } else if (step.type === "stale_asset_probe") {
      execution = await runClientStep(step, "staleAssetProbe", {
        prior_identity_ref: step.params.prior_identity_ref,
      });
    } else if (step.type === "host_surface_probe") {
      const rows = [];
      let failure = null;
      for (const operationId of step.params.operation_ids) {
        const budget = await currentRequestBudget(authorization, endMs);
        if (budget === null) {
          failure = "script_expired";
          break;
        }
        let row;
        try {
          row = await client.probeHostSurface({
            targetUrl,
            timeout_ms: budget.timeoutMs,
            operation_id: operationId,
          });
        } catch {
          failure = "client_step_failed";
          break;
        }
        if (!exactKeys(row, ["outcome", "status", "response_sha256"]) ||
            !["denied", "not_denied"].includes(row.outcome) ||
            !Number.isSafeInteger(row.status) ||
            row.status < 100 ||
            row.status > 599 ||
            typeof row.response_sha256 !== "string" ||
            !OUTPUT_SHA256.test(row.response_sha256)) {
          failure = "client_observation_invalid";
          break;
        }
        if (await currentRequestBudget(authorization, endMs) === null) {
          failure = "script_expired";
          break;
        }
        rows.push(Object.freeze({
          operation_id: operationId,
          outcome: row.outcome,
          status: row.status,
          response_sha256: row.response_sha256,
        }));
      }
      if (failure !== null) {
        execution = { reason: failure };
      } else {
        execution = {
          output: Object.freeze({
            denied_count: rows.filter((row) => row.outcome === "denied").length,
            probe_sha256: digest(rows),
          }),
        };
      }
    } else if (step.type === "canary_scan") {
      let canaryHandle;
      try {
        canaryHandle = await canaries.get(step.params.canary_handle_ref);
      } catch {
        return makeResult(
          authorization,
          "BLOCKED",
          observations,
          step.step_id,
          "canary_unavailable",
        );
      }
      if (!isCanaryHandle(canaryHandle)) {
        return makeResult(
          authorization,
          "BLOCKED",
          observations,
          step.step_id,
          "canary_unavailable",
        );
      }
      execution = await runClientStep(step, "scanCanary", {
        canaryHandle,
        scope: step.params.scope,
      });
    } else if (step.type === "collect") {
      let output;
      try {
        output = await local.collect({
          scenario_id: step.params.scenario_id,
          assertion_ids: Object.freeze([...step.params.assertion_ids]),
          observations: safeObservations(outputs),
        });
      } catch {
        execution = { reason: "collector_failed" };
      }
      if (execution === undefined) {
        if (await currentRequestBudget(authorization, endMs) === null) {
          execution = { reason: "script_expired" };
        }
      }
      if (execution === undefined) {
        const safe = frozenOutput(step.type, output);
        execution = safe
          ? { output: safe }
          : { reason: "client_observation_invalid" };
      }
    } else if (step.type === "disconnect") {
      execution = await runClientStep(step, "disconnect", {});
    } else {
      execution = { reason: "step_type_unavailable" };
    }

    if (execution.reason !== undefined) {
      return makeResult(
        authorization,
        "BLOCKED",
        observations,
        step.step_id,
        execution.reason,
      );
    }
    if (!recordOutput(step, execution.output)) {
      return makeResult(
        authorization,
        "BLOCKED",
        observations,
        step.step_id,
        "client_observation_invalid",
      );
    }
    if (execution.timedOut) {
      return makeResult(
        authorization,
        "BLOCKED",
        observations,
        step.step_id,
        "condition_timeout",
      );
    }
    index += 1;
  }

  return makeResult(
    authorization,
    "READY_FOR_PRIMARY_REVIEW",
    observations,
  );
}
