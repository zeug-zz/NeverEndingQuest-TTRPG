// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { canonicalize, parseJsonStrict } from "./canonical-json.mjs";
import { validateBookedHostname } from "./real/pinned-origin.mjs";

function isPublicDnsHostname(hostname) {
  try {
    validateBookedHostname(hostname);
    return true;
  } catch {
    return false;
  }
}

export const STEP_SCRIPT_SCHEMA_ID = "n4-operator-step-script.v1";

const TOP_LEVEL_KEYS = Object.freeze([
  "schema_id",
  "booking_id",
  "run_id",
  "source_sha",
  "manifest_sha256",
  "cell",
  "scenarios",
  "party_shape",
  "target_hostname",
  "not_before_utc",
  "not_after_utc",
  "script_sha256",
  "steps",
]);
const STEP_TYPES = new Set([
  "login",
  "snapshot",
  "select_pc",
  "submit",
  "await_condition",
  "reconnect",
  "stale_session_probe",
  "stale_asset_probe",
  "host_surface_probe",
  "canary_scan",
  "collect",
  "disconnect",
]);
const CONDITIONS = new Set([
  "public_ready",
  "player_connected",
  "event_cursor_at_least",
  "processing_state",
  "request_receipt",
  "access_denied",
  "snapshot_changed",
  "snapshot_resynchronized",
]);
const HOSTS = new Set(["linux-arm64", "macos-arm64"]);
const CLIENTS = new Set([
  "windows-chrome",
  "windows-edge",
  "linux-chrome",
  "linux-firefox",
  "macos-safari",
  "macos-chrome",
]);
const SCENARIOS = new Set(["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]);
const SHA256 = /^[a-f0-9]{64}$/;
const SOURCE_SHA = /^[a-f0-9]{40}$/;
const SAFE_ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const STEP_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const PRINTABLE_ASCII = /^[\x20-\x7e]+$/;
const HOST_SURFACE_ID = /^(?:http|inbound|emission):[A-Za-z0-9._:/<>-]{1,200}$/;
const URL_SCHEME_MARKER = /[A-Za-z][A-Za-z0-9+.-]*:\/\//;

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function isUtcSecond(value) {
  if (typeof value !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) {
    return false;
  }
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) &&
    new Date(timestamp).toISOString().replace(".000Z", "Z") === value;
}

function isPrintable(value, minimum, maximum) {
  return typeof value === "string" &&
    value.length >= minimum &&
    value.length <= maximum &&
    PRINTABLE_ASCII.test(value) &&
    !URL_SCHEME_MARKER.test(value);
}

function isReference(value) {
  return exactKeys(value, ["from_step", "field"]) &&
    typeof value.from_step === "string" &&
    STEP_ID.test(value.from_step) &&
    typeof value.field === "string";
}

function finiteInteger(value, minimum, maximum = Number.MAX_SAFE_INTEGER) {
  return Number.isSafeInteger(value) && value >= minimum && value <= maximum;
}

function stepOutputFields(stepType) {
  const fields = {
    login: {
      accepted: "boolean",
      status: "integer",
    },
    snapshot: {
      snapshot_sha256: "sha256",
      event_cursor: "integer",
      revision: "integer",
      processing_state: "processing_state",
      roster_count: "integer",
    },
    select_pc: {
      active_character_hash: "sha256",
      revision: "integer",
    },
    submit: {
      request_id: "request_id",
      status: "receipt_status",
      accepted: "boolean",
      mutation_count: "integer",
    },
    await_condition: {
      condition: "condition",
      observed: "boolean",
      elapsed_ms: "integer",
      evidence_sha256: "sha256",
    },
    reconnect: {
      outcome: "reconnect_outcome",
      event_cursor: "integer",
      snapshot_sha256: "sha256",
    },
    stale_session_probe: {
      outcome: "stale_session_outcome",
      status: "integer",
    },
    stale_asset_probe: {
      outcome: "stale_asset_outcome",
      status: "integer",
    },
    host_surface_probe: {
      denied_count: "integer",
      probe_sha256: "sha256",
    },
    canary_scan: {
      sha256: "sha256",
      count: "integer",
      canary_found: "boolean",
    },
    collect: {
      scenario_id: "scenario",
      rows_sha256: "sha256",
      observation_count: "integer",
    },
    disconnect: {
      disconnected: "boolean",
    },
  };
  return fields[stepType] ?? {};
}

function referenceType(reference, previousSteps) {
  const source = previousSteps.get(reference.from_step);
  if (!source) return null;
  return stepOutputFields(source.type)[reference.field] ?? null;
}

function valueHasType(value, expectedType, previousSteps) {
  if (isReference(value)) {
    return referenceType(value, previousSteps) === expectedType;
  }
  switch (expectedType) {
    case "boolean":
      return typeof value === "boolean";
    case "integer":
      return finiteInteger(value, 0);
    case "sha256":
      return typeof value === "string" && SHA256.test(value);
    case "request_id":
      return isPrintable(value, 1, 128);
    case "processing_state":
      return ["idle", "processing", "busy"].includes(value);
    case "receipt_status":
      return ["accepted", "busy", "stale", "rejected", "uncertain", "duplicate"].includes(value);
    case "condition":
      return typeof value === "string" && CONDITIONS.has(value);
    case "reconnect_outcome":
      return ["connected", "unavailable"].includes(value);
    case "stale_session_outcome":
      return ["refused", "reauth_required", "stale_accepted"].includes(value);
    case "stale_asset_outcome":
      return ["refused", "reload_required", "stale_accepted"].includes(value);
    case "scenario":
      return SCENARIOS.has(value);
    default:
      return false;
  }
}

function validateAwaitCondition(params, previousSteps) {
  if (typeof params.condition !== "string" || !CONDITIONS.has(params.condition) ||
      !finiteInteger(params.timeout_ms, 1, 60_000)) {
    return false;
  }
  const fieldForCondition = {
    event_cursor_at_least: ["event_cursor", "integer"],
    processing_state: ["processing_state", "processing_state"],
    request_receipt: ["request_id", "request_id"],
    snapshot_changed: ["prior_sha256", "sha256"],
    snapshot_resynchronized: ["prior_snapshot_step_id", "snapshot_step_id"],
  }[params.condition];
  const allowedKeys = ["condition", "timeout_ms"];
  if (!fieldForCondition) {
    return exactKeys(params, allowedKeys);
  }
  const [field, expectedType] = fieldForCondition;
  allowedKeys.push(field);
  if (!exactKeys(params, allowedKeys)) return false;
  if (expectedType === "snapshot_step_id") {
    const source = previousSteps.get(params[field]);
    return typeof params[field] === "string" &&
      source?.type === "snapshot";
  }
  return valueHasType(params[field], expectedType, previousSteps);
}

function validateParams(step, previousSteps, operationIds) {
  const params = step.params;
  if (!isRecord(params)) return false;
  switch (step.type) {
    case "login":
      return exactKeys(params, ["credential_ref"]) &&
        ["valid", "invalid"].includes(params.credential_ref);
    case "snapshot":
      return exactKeys(params, []) ||
        exactKeys(params, ["after_event_cursor"]) &&
          valueHasType(params.after_event_cursor, "integer", previousSteps);
    case "select_pc":
      return exactKeys(params, ["character_key"]) &&
        isPrintable(params.character_key, 1, 64);
    case "submit":
      return exactKeys(params, ["action", "request_id"]) &&
        isPrintable(params.action, 1, 4096) &&
        isPrintable(params.request_id, 1, 128);
    case "await_condition":
      return validateAwaitCondition(params, previousSteps);
    case "reconnect":
      return exactKeys(params, ["max_attempts", "backoff_ms"]) &&
        finiteInteger(params.max_attempts, 1, 5) &&
        finiteInteger(params.backoff_ms, 100, 5000);
    case "stale_session_probe":
      return exactKeys(params, ["prior_identity_ref"]) &&
        params.prior_identity_ref === "captured-session";
    case "stale_asset_probe":
      return exactKeys(params, ["prior_identity_ref"]) &&
        params.prior_identity_ref === "captured-assets";
    case "host_surface_probe":
      return exactKeys(params, ["operation_ids"]) &&
        Array.isArray(params.operation_ids) &&
        params.operation_ids.length >= 1 &&
        params.operation_ids.length <= 32 &&
        new Set(params.operation_ids).size === params.operation_ids.length &&
        params.operation_ids.every((id) =>
          typeof id === "string" &&
          HOST_SURFACE_ID.test(id) &&
          operationIds.has(id)
        );
    case "canary_scan":
      return exactKeys(params, ["canary_handle_ref", "scope"]) &&
        isPrintable(params.canary_handle_ref, 1, 128) &&
        SAFE_ID.test(params.canary_handle_ref) &&
        ["snapshot", "broadcast"].includes(params.scope);
    case "collect":
      return exactKeys(params, ["scenario_id", "assertion_ids"]) &&
        SCENARIOS.has(params.scenario_id) &&
        Array.isArray(params.assertion_ids) &&
        params.assertion_ids.length >= 1 &&
        params.assertion_ids.length <= 64 &&
        new Set(params.assertion_ids).size === params.assertion_ids.length &&
        params.assertion_ids.every((id) =>
          typeof id === "string" &&
          /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(id)
        );
    case "disconnect":
      return exactKeys(params, []);
    default:
      return false;
  }
}

/**
 * Validate the exact D19 step-script object. `operationIds` must be the frozen
 * N1-derived inventory carried by the signed booking claims.
 *
 * @param {unknown} value
 * @param {{operationIds?: Iterable<string>}} [options]
 * @returns {object}
 */
export function validateStepScript(value, { operationIds = [] } = {}) {
  const canonical = canonicalize(value);
  if (new TextEncoder().encode(canonical).byteLength > 1024 * 1024) {
    throw new TypeError("step_script_size_invalid");
  }
  const operationIdSet = new Set(operationIds);
  if (!exactKeys(value, TOP_LEVEL_KEYS) ||
      value.schema_id !== STEP_SCRIPT_SCHEMA_ID ||
      !isPrintable(value.booking_id, 1, 128) ||
      !SAFE_ID.test(value.booking_id) ||
      !isPrintable(value.run_id, 1, 128) ||
      !SAFE_ID.test(value.run_id) ||
      typeof value.source_sha !== "string" ||
      !SOURCE_SHA.test(value.source_sha) ||
      typeof value.manifest_sha256 !== "string" ||
      !SHA256.test(value.manifest_sha256) ||
      typeof value.cell !== "string" ||
      !/^(?:linux|macos)-arm64__(?:windows-chrome|windows-edge|linux-chrome|linux-firefox|macos-safari|macos-chrome)$/.test(value.cell) ||
      !Array.isArray(value.scenarios) ||
      value.scenarios.length < 1 ||
      value.scenarios.length > 8 ||
      new Set(value.scenarios).size !== value.scenarios.length ||
      !value.scenarios.every((scenario) => SCENARIOS.has(scenario)) ||
      !["1pc", "4pc"].includes(value.party_shape) ||
      typeof value.target_hostname !== "string" ||
      value.target_hostname !== value.target_hostname.toLowerCase() ||
      !isPublicDnsHostname(value.target_hostname) ||
      !isUtcSecond(value.not_before_utc) ||
      !isUtcSecond(value.not_after_utc) ||
      Date.parse(value.not_before_utc) >= Date.parse(value.not_after_utc) ||
      typeof value.script_sha256 !== "string" ||
      !SHA256.test(value.script_sha256) ||
      !Array.isArray(value.steps) ||
      value.steps.length < 1 ||
      value.steps.length > 128) {
    throw new TypeError("step_script_invalid");
  }
  const seenIds = new Set();
  const previousSteps = new Map();
  const submittedRequests = new Map();
  const declaredScenarios = new Set(value.scenarios);
  for (const step of value.steps) {
    if (!exactKeys(step, ["step_id", "type", "params"]) ||
        typeof step.step_id !== "string" ||
        !STEP_ID.test(step.step_id) ||
        seenIds.has(step.step_id) ||
        typeof step.type !== "string" ||
        !STEP_TYPES.has(step.type) ||
        !validateParams(step, previousSteps, operationIdSet)) {
      throw new TypeError("step_script_step_invalid");
    }
    if (step.type === "collect" &&
        !declaredScenarios.has(step.params.scenario_id)) {
      throw new TypeError("step_script_scope_invalid");
    }
    if (step.type === "submit") {
      const prior = submittedRequests.get(step.params.request_id);
      if (prior !== undefined && prior !== step.params.action) {
        throw new TypeError("step_script_request_replay_invalid");
      }
      submittedRequests.set(step.params.request_id, step.params.action);
    }
    seenIds.add(step.step_id);
    previousSteps.set(step.step_id, step);
  }
  return value;
}

/**
 * Validate one exact redacted observation against the output types used by
 * D19 references.
 *
 * @param {string} stepType
 * @param {unknown} value
 * @returns {boolean}
 */
export function validateStepOutput(stepType, value) {
  const fields = stepOutputFields(stepType);
  if (Object.keys(fields).length === 0 ||
      !exactKeys(value, Object.keys(fields))) {
    return false;
  }
  const noReferences = new Map();
  return Object.entries(fields).every(([field, expectedType]) =>
    valueHasType(value[field], expectedType, noReferences)
  );
}

/**
 * Parse a canonical UTF-8 script and apply exact D19 validation.
 *
 * @param {Uint8Array|string} bytes
 * @param {{operationIds?: Iterable<string>}} [options]
 * @returns {object}
 */
export function parseStepScript(bytes, options = {}) {
  const value = parseJsonStrict(bytes, { requireCanonical: true });
  return validateStepScript(value, options);
}

export function stepScriptKeys() {
  return [...TOP_LEVEL_KEYS];
}

export function stepTypes() {
  return [...STEP_TYPES];
}
