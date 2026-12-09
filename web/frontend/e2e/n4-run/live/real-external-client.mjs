// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  createHash,
  sign as signBytes,
} from "node:crypto";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import {
  isExternalNetworkProof,
  N4RunError,
} from "../contracts.mjs";
import {
  canonicalize,
  parseJsonStrict,
} from "../agent/canonical-json.mjs";
import { generateOperatorInstructionSheet } from "../agent/instructions.mjs";
import { issueOneTimeToken } from "../agent/token.mjs";
import {
  digestScriptPayload,
  primaryKeySha256,
} from "../agent/verify-script.mjs";
import {
  parseStepScript,
  validateStepOutput,
} from "../agent/step-script-schema.mjs";
import { assertLivePorts } from "./ports.contract.mjs";
import { isPublicDnsHostname } from "./public-host.mjs";

const HOST_LANES = new Set(["linux-arm64", "macos-arm64"]);
const CLIENT_LANES = Object.freeze({
  "linux-chrome": Object.freeze({ os: "linux", browser: "chrome" }),
  "linux-firefox": Object.freeze({ os: "linux", browser: "firefox" }),
  "macos-safari": Object.freeze({ os: "macos", browser: "safari" }),
  "macos-chrome": Object.freeze({ os: "macos", browser: "chrome" }),
});
const SCENARIO_PATTERN = /^S[1-8]$/;
const PARTY_SHAPES = new Set(["1pc", "4pc"]);
const SHA256_PATTERN = /^[a-f0-9]{64}$/;
const SOURCE_SHA_PATTERN = /^[a-f0-9]{40}$/;
const TIMEOUT_SECONDS = 300;
const POLL_SECONDS = 0.25;
const MAX_BUNDLE_POLLS = 1200;
const MAX_VERIFIER_OUTPUT_BYTES = 64 * 1024;
const MAX_BUNDLE_FILE_BYTES = 16 * 1024 * 1024;
const MAX_CHECKSUM_FILE_BYTES = 1024 * 1024;
const MAX_OBSERVATION_FILE_BYTES = 1024 * 1024;
const REPO_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../../../../..");
const VERIFIER_PATH = resolve(REPO_ROOT, "scripts/n4_gate/client_bundle.py");
const PLAYER_METHODS = Object.freeze([
  "identity",
  "login",
  "snapshot",
  "selectPc",
  "submit",
  "reconnect",
  "attemptStaleSession",
  "attemptStaleAsset",
  "probeHostOnlySurface",
  "scanSnapshotCanaries",
  "collectBroadcasts",
  "probeUnsafeRendering",
  "disconnect",
  "exportBundle",
]);
const METHOD_EXTRA_KEYS = Object.freeze({
  identity: [],
  login: ["url", "credentialHandle"],
  snapshot: [],
  selectPc: ["characterKey"],
  submit: ["action", "requestId"],
  reconnect: [],
  attemptStaleSession: ["priorIdentity"],
  attemptStaleAsset: ["priorIdentity"],
  probeHostOnlySurface: ["operation"],
  scanSnapshotCanaries: ["canaryHandle"],
  collectBroadcasts: ["canaryHandle"],
  probeUnsafeRendering: [],
  disconnect: [],
  exportBundle: ["rows"],
});
const METHOD_STEP_TYPES = Object.freeze({
  login: ["login"],
  snapshot: ["snapshot"],
  selectPc: ["select_pc"],
  submit: ["submit"],
  reconnect: ["reconnect"],
  attemptStaleSession: ["stale_session_probe"],
  attemptStaleAsset: ["stale_asset_probe"],
  probeHostOnlySurface: ["host_surface_probe"],
  scanSnapshotCanaries: ["canary_scan"],
  collectBroadcasts: ["canary_scan"],
  probeUnsafeRendering: [],
  disconnect: ["disconnect"],
  exportBundle: ["collect"],
});
function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  if (!isRecord(value)) return false;
  try {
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
  } catch {
    return false;
  }
}

function failClosed() {
  throw new N4RunError("external_client_agent_unavailable");
}

async function injected(operation) {
  try {
    return await operation();
  } catch {
    failClosed();
  }
}

function parseTarget(value) {
  if (typeof value !== "string" || value.length > 2048) failClosed();
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    failClosed();
  }
  if (parsed.protocol !== "https:" ||
      parsed.username !== "" ||
      parsed.password !== "" ||
      (parsed.port !== "" && parsed.port !== "443") ||
      parsed.hash !== "" ||
      parsed.search !== "" ||
      parsed.pathname !== "/" ||
      !isPublicDnsHostname(parsed.hostname)) {
    failClosed();
  }
  return parsed;
}

function validateBooking(booking) {
  const required = [
    "bookingId",
    "runId",
    "sourceSha",
    "manifestSha256",
    "manifestPath",
    "secretFile",
    "bookingDigest",
    "preflightDigest",
    "bookingNotBeforeUtc",
    "bookingNotAfterUtc",
    "targetUrl",
    "privateReturnChannel",
    "agentKeySha256",
    "client",
    "operatorLabel",
    "seedIdentity",
    "operationIds",
    "scenarioPlans",
  ];
  if (!exactKeys(booking, required) ||
      typeof booking.bookingId !== "string" ||
      !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(booking.bookingId) ||
      typeof booking.runId !== "string" ||
      !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(booking.runId) ||
      typeof booking.sourceSha !== "string" ||
      !SOURCE_SHA_PATTERN.test(booking.sourceSha) ||
      typeof booking.manifestSha256 !== "string" ||
      !SHA256_PATTERN.test(booking.manifestSha256) ||
      typeof booking.secretFile !== "string" ||
      !booking.secretFile.startsWith("/") ||
      typeof booking.bookingDigest !== "string" ||
      !SHA256_PATTERN.test(booking.bookingDigest) ||
      typeof booking.preflightDigest !== "string" ||
      !SHA256_PATTERN.test(booking.preflightDigest) ||
      typeof booking.agentKeySha256 !== "string" ||
      !SHA256_PATTERN.test(booking.agentKeySha256) ||
      typeof booking.manifestPath !== "string" ||
      !booking.manifestPath.startsWith("/") ||
      typeof booking.privateReturnChannel !== "string" ||
      typeof booking.operatorLabel !== "string" ||
      !exactKeys(booking.client, [
        "os",
        "os_version",
        "browser",
        "browser_version",
      ]) ||
      !exactKeys(booking.seedIdentity, ["fixture_id", "sha256"]) ||
      typeof booking.seedIdentity.fixture_id !== "string" ||
      !SHA256_PATTERN.test(booking.seedIdentity.sha256) ||
      !Array.isArray(booking.operationIds) ||
      booking.operationIds.some((item) => typeof item !== "string") ||
      !isRecord(booking.scenarioPlans)) {
    failClosed();
  }
  const target = parseTarget(booking.targetUrl);
  if (booking.targetUrl !== `https://${target.hostname}` &&
      booking.targetUrl !== `https://${target.hostname}/`) {
    failClosed();
  }
  return Object.freeze({
    ...booking,
    targetHostname: target.hostname,
  });
}

/**
 * Validate booking input before the real-port factory enables these ports.
 *
 * @param {unknown} booking
 * @returns {boolean}
 */
export function isValidRealExternalClientBooking(booking) {
  try {
    validateBooking(booking);
    return true;
  } catch {
    return false;
  }
}

function validateRequest(request, booking) {
  if (!exactKeys(request, ["host", "client", "scenario", "partyShape", "targetUrl"]) ||
      !HOST_LANES.has(request.host) ||
      typeof request.client !== "string" ||
      !Object.hasOwn(CLIENT_LANES, request.client) ||
      typeof request.scenario !== "string" ||
      !SCENARIO_PATTERN.test(request.scenario) ||
      !PARTY_SHAPES.has(request.partyShape)) {
    failClosed();
  }
  const expectedClient = CLIENT_LANES[request.client];
  if (booking.client.os !== expectedClient.os ||
      booking.client.browser !== expectedClient.browser ||
      typeof booking.client.os_version !== "string" ||
      booking.client.os_version.length === 0 ||
      typeof booking.client.browser_version !== "string" ||
      booking.client.browser_version.length === 0) {
    failClosed();
  }
  const target = parseTarget(request.targetUrl);
  if (target.hostname !== booking.targetHostname ||
      request.targetUrl !== booking.targetUrl) {
    throw new N4RunError("tunnel_target_mismatch");
  }
  return Object.freeze({
    host: request.host,
    client: request.client,
    scenario: request.scenario,
    partyShape: request.partyShape,
    targetUrl: request.targetUrl,
    cell: `${request.host}__${request.client}`,
  });
}

function validatePlan(plan, scenario, partyShape) {
  if (!exactKeys(plan, ["steps", "playerPortSteps"]) ||
      !Array.isArray(plan.steps) ||
      !isRecord(plan.playerPortSteps) ||
      Reflect.ownKeys(plan.playerPortSteps).some((method) =>
        typeof method !== "string" || !PLAYER_METHODS.includes(method)
      )) {
    failClosed();
  }
  for (const [method, stepId] of Object.entries(plan.playerPortSteps)) {
    if (!PLAYER_METHODS.includes(method) ||
        typeof stepId !== "string" ||
        !/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(stepId)) {
      failClosed();
    }
  }
  void scenario;
  void partyShape;
  return plan;
}

function canonicalUtcMilliseconds(value) {
  if (typeof value !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) {
    return null;
  }
  const result = Date.parse(value);
  return Number.isFinite(result) &&
    new Date(result).toISOString().replace(".000Z", "Z") === value
    ? result
    : null;
}

function buildSignedScript(request, booking, plan, keyPair, nowUtc) {
  const now = canonicalUtcMilliseconds(nowUtc);
  const bookingStart = canonicalUtcMilliseconds(booking.bookingNotBeforeUtc);
  const bookingEnd = canonicalUtcMilliseconds(booking.bookingNotAfterUtc);
  if (now === null || bookingStart === null || bookingEnd === null ||
      bookingStart >= bookingEnd || now < bookingStart || now >= bookingEnd) {
    failClosed();
  }
  const notAfter = Math.min(bookingEnd, now + TIMEOUT_SECONDS * 1000);
  if (notAfter <= now) failClosed();
  const script = {
    schema_id: "n4-operator-step-script.v1",
    booking_id: booking.bookingId,
    run_id: booking.runId,
    source_sha: booking.sourceSha,
    manifest_sha256: booking.manifestSha256,
    cell: request.cell,
    scenarios: [request.scenario],
    party_shape: request.partyShape,
    target_hostname: booking.targetHostname,
    not_before_utc: nowUtc,
    not_after_utc: new Date(notAfter).toISOString().replace(".000Z", "Z"),
    script_sha256: "0".repeat(64),
    steps: plan.steps,
  };
  script.script_sha256 = digestScriptPayload(script);
  const scriptBytes = Buffer.from(canonicalize(script), "utf8");
  const signature = signBytes(
    null,
    new TextEncoder().encode(canonicalize(script)),
    keyPair.privateKey,
  ).toString("base64url");
  parseStepScript(scriptBytes, { operationIds: booking.operationIds });
  return Object.freeze({
    script,
    scriptBytes,
    signature,
  });
}

function parseVerifierResult(result) {
  const output = result?.output?.text;
  if (!exactKeys(result, ["exitCode", "signal", "output"]) ||
      !exactKeys(result.output, ["text", "bytes", "truncated"]) ||
      result.exitCode !== 0 ||
      result.signal !== null ||
      typeof output !== "string" ||
      !Number.isSafeInteger(result.output.bytes) ||
      result.output.bytes !== Buffer.byteLength(output, "ascii") ||
      result.output.truncated !== false ||
      output.length > MAX_VERIFIER_OUTPUT_BYTES ||
      !/^[\x00-\x7f]*$/.test(output)) {
    failClosed();
  }
  const normalized = output.replace(/\r\n/g, "\n");
  if (normalized !== "READY_FOR_PRIMARY_REVIEW\n") failClosed();
  return Object.freeze({
    status: "READY_FOR_PRIMARY_REVIEW",
  });
}

function validBundleRelativePath(value) {
  return typeof value === "string" &&
    /^[A-Za-z0-9._/-]+$/.test(value) &&
    !value.startsWith("/") &&
    !value.includes("//") &&
    value.split("/").every((part) => part !== "." && part !== "..");
}

async function readBundleFile(sys, bundlePath, relativePath, maxBytes) {
  if (!validBundleRelativePath(relativePath)) failClosed();
  const path = join(bundlePath, ...relativePath.split("/"));
  let before;
  try {
    before = await injected(() => sys.fs.lstat(path));
    if (before?.isFile !== true ||
        before.isSymbolicLink !== false ||
        !Number.isSafeInteger(before.size) ||
        before.size < 1 ||
        before.size > maxBytes ||
        await injected(() => sys.fs.realpath(path)) !== path) {
      failClosed();
    }
  } catch {
    failClosed();
  }
  const bytes = await injected(() => sys.fs.readFileBounded(path, maxBytes));
  let after;
  try {
    after = await injected(() => sys.fs.lstat(path));
    if (!(bytes instanceof Uint8Array) ||
        bytes.byteLength !== before.size ||
        after?.isFile !== true ||
        after.isSymbolicLink !== false ||
        after.size !== before.size ||
        await injected(() => sys.fs.realpath(path)) !== path) {
      failClosed();
    }
  } catch {
    failClosed();
  }
  return Buffer.from(bytes);
}

async function readChecksumManifest(sys, bundlePath) {
  const bytes = await readBundleFile(
    sys,
    bundlePath,
    "SHA256SUMS",
    MAX_CHECKSUM_FILE_BYTES,
  );
  let text;
  try {
    text = new TextDecoder("ascii", { fatal: true }).decode(bytes);
  } catch {
    failClosed();
  }
  if (!/^[\x00-\x7f]+$/.test(text) || !text.endsWith("\n")) failClosed();
  const entries = new Map();
  for (const line of text.slice(0, -1).split("\n")) {
    const match = line.match(/^([a-f0-9]{64})  ([A-Za-z0-9._/-]+)$/);
    if (match === null ||
        !validBundleRelativePath(match[2]) ||
        entries.has(match[2])) {
      failClosed();
    }
    entries.set(match[2], match[1]);
  }
  return Object.freeze({
    bundleSha256: createHash("sha256").update(bytes).digest("hex"),
    entries,
  });
}

function parseCanonicalArtifact(bytes) {
  try {
    const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    if (!/^[\x00-\x7f]*$/.test(text)) failClosed();
    return parseJsonStrict(text, { requireCanonical: true });
  } catch {
    failClosed();
  }
}

async function readTypedObservations({
  sys,
  bundlePath,
  checksumManifest,
  request,
  script,
}) {
  const relativePath =
    `artifacts/${request.scenario}/${request.partyShape}/step-observations.json`;
  const expectedSha256 = checksumManifest.entries.get(relativePath);
  if (typeof expectedSha256 !== "string" ||
      !SHA256_PATTERN.test(expectedSha256)) {
    failClosed();
  }
  const bytes = await readBundleFile(
    sys,
    bundlePath,
    relativePath,
    MAX_OBSERVATION_FILE_BYTES,
  );
  const observationsSha256 = createHash("sha256").update(bytes).digest("hex");
  if (observationsSha256 !== expectedSha256) failClosed();
  const artifact = parseCanonicalArtifact(bytes);
  if (!exactKeys(artifact, [
    "schema_id",
    "cell",
    "scenario",
    "party_shape",
    "observations",
  ]) ||
      artifact.schema_id !== "neq.n4.step-observations.v1" ||
      artifact.cell !== request.cell ||
      artifact.scenario !== request.scenario ||
      artifact.party_shape !== request.partyShape ||
      !Array.isArray(artifact.observations) ||
      artifact.observations.length !== script.steps.length ||
      script.steps.some((step, index) => {
        const observation = artifact.observations[index];
        return !exactKeys(observation, ["step_id", "type", "result"]) ||
          observation.step_id !== step.step_id ||
          observation.type !== step.type ||
          !validateStepOutput(step.type, observation.result) ||
          (step.type === "await_condition" &&
           observation.result.condition !== step.params.condition) ||
          (step.type === "collect" &&
           observation.result.scenario_id !== request.scenario);
      })) {
    failClosed();
  }
  return Object.freeze({
    relativePath,
    sha256: observationsSha256,
    observations: Object.freeze(artifact.observations.map((observation) =>
      Object.freeze({
        step_id: observation.step_id,
        type: observation.type,
        result: Object.freeze({ ...observation.result }),
      })
    )),
  });
}

function validateReturnedBundle(bundle, request, booking, script) {
  const identityKeys = [
    "bookingId",
    "runId",
    "sourceSha",
    "manifestSha256",
    "bookingDigest",
    "preflightDigest",
    "cell",
    "scenario",
    "partyShape",
  ];
  if (!exactKeys(bundle, [
    "identity",
    "observations",
    "client",
    "externalNetworkProof",
  ]) ||
      !exactKeys(bundle.identity, identityKeys) ||
      bundle.identity.bookingId !== booking.bookingId ||
      bundle.identity.runId !== booking.runId ||
      bundle.identity.sourceSha !== booking.sourceSha ||
      bundle.identity.manifestSha256 !== booking.manifestSha256 ||
      bundle.identity.bookingDigest !== booking.bookingDigest ||
      bundle.identity.preflightDigest !== booking.preflightDigest ||
      bundle.identity.cell !== request.cell ||
      bundle.identity.scenario !== request.scenario ||
      bundle.identity.partyShape !== request.partyShape ||
       !Array.isArray(bundle.observations) ||
       bundle.observations.length !== script.steps.length ||
       !exactKeys(bundle.client, [
         "os",
         "os_version",
         "browser",
         "browser_version",
       ]) ||
       Object.keys(booking.client).some((key) =>
         bundle.client[key] !== booking.client[key]
       ) ||
       !isExternalNetworkProof(bundle.externalNetworkProof) ||
       bundle.externalNetworkProof.client_target_hostname !==
         booking.targetHostname ||
       script.steps.some((step, index) => {
         const observation = bundle.observations[index];
         return !exactKeys(observation, ["step_id", "type", "result"]) ||
           observation.step_id !== step.step_id ||
           observation.type !== step.type ||
           !validateStepOutput(step.type, observation.result);
       })) {
    failClosed();
  }
  return Object.freeze({
    identity: Object.freeze({ ...bundle.identity }),
    observations: Object.freeze(bundle.observations.map((observation) =>
      Object.freeze({
        step_id: observation.step_id,
        type: observation.type,
        result: Object.freeze({ ...observation.result }),
      })
    )),
    client: Object.freeze({ ...bundle.client }),
    externalNetworkProof: Object.freeze({ ...bundle.externalNetworkProof }),
  });
}

function expectedVerifierPath() {
  return VERIFIER_PATH;
}

function verifierEnvironment(sys) {
  const env = {};
  if (typeof sys.env?.PATH === "string" && sys.env.PATH.length > 0) {
    env.PATH = sys.env.PATH;
  }
  env.PYTHONPATH = REPO_ROOT;
  env.PYTHONDONTWRITEBYTECODE = "1";
  return Object.freeze(env);
}

function playerPortForLane(state, booking, request, laneId) {
  const assertLane = (method, context) => {
    const contextKeys = [
      "host",
      "client",
      "laneId",
      "targetUrl",
      ...METHOD_EXTRA_KEYS[method],
    ];
    if (!exactKeys(context, contextKeys) ||
        context.host !== request.host ||
        context.client !== request.client ||
        context.laneId !== laneId ||
        context.targetUrl !== request.targetUrl ||
        (method === "login" && context.url !== request.targetUrl)) {
      failClosed();
    }
    return state.bundle;
  };
  const readObservation = (method, context) => {
    const bundle = assertLane(method, context);
    const stepId = state.plan.playerPortSteps[method];
    const step = state.script.steps.find((item) => item.step_id === stepId);
    if (typeof stepId !== "string" ||
        !step ||
        !METHOD_STEP_TYPES[method]?.includes(step.type) ||
        !Array.isArray(bundle.observations)) {
      failClosed();
    }
    const observation = bundle.observations.find((item) =>
      item.step_id === stepId
    );
    if (!observation ||
        observation.type !== step.type ||
        !validateStepOutput(observation.type, observation.result)) {
      failClosed();
    }
    if (method === "selectPc" &&
        step.params.character_key !== context.characterKey) failClosed();
    if (method === "submit" &&
        (step.params.action !== context.action ||
         step.params.request_id !== context.requestId)) failClosed();
    if ((method === "scanSnapshotCanaries" ||
         method === "collectBroadcasts") &&
         step.params.canary_handle_ref !== context.canaryHandle?.handle) {
      failClosed();
    }
    if (method === "collectBroadcasts" &&
        step.params.scope !== "broadcast") {
      failClosed();
    }
    if (method === "scanSnapshotCanaries" &&
        step.params.scope !== "snapshot") {
      failClosed();
    }
    return observation.result;
  };
  const readResult = (method, context) => {
    const result = readObservation(method, context);
    if (method === "login" &&
        exactKeys(result, ["accepted", "status"]) &&
        typeof result.accepted === "boolean" &&
        Number.isSafeInteger(result.status) &&
        result.status >= 100 &&
        result.status <= 599) {
      return result;
    }
    if (method === "collectBroadcasts" &&
        exactKeys(result, ["sha256", "count", "canary_found"]) &&
        SHA256_PATTERN.test(result.sha256) &&
        Number.isSafeInteger(result.count) &&
        result.count >= 0 &&
        typeof result.canary_found === "boolean") {
      return result;
    }
    if (method === "scanSnapshotCanaries" &&
        exactKeys(result, ["sha256", "count", "canary_found"]) &&
        SHA256_PATTERN.test(result.sha256) &&
        Number.isSafeInteger(result.count) &&
        result.count >= 0 &&
        typeof result.canary_found === "boolean") {
      return result.canary_found;
    }
    if (method === "disconnect" &&
        exactKeys(result, ["disconnected"]) &&
        typeof result.disconnected === "boolean") {
      return result;
    }
    failClosed();
  };

  return Object.freeze({
    identity: async (context) => {
      const bundle = assertLane("identity", context);
      if (!exactKeys(bundle.client, [
        "os",
        "os_version",
        "browser",
        "browser_version",
      ])) failClosed();
      return Object.freeze({ ...bundle.client });
    },
    login: async (context) => readResult("login", context),
    snapshot: async (context) => readResult("snapshot", context),
    selectPc: async (context) => readResult("selectPc", context),
    submit: async (context) => readResult("submit", context),
    reconnect: async (context) => readResult("reconnect", context),
    attemptStaleSession: async (context) =>
      readResult("attemptStaleSession", context),
    attemptStaleAsset: async (context) =>
      readResult("attemptStaleAsset", context),
    probeHostOnlySurface: async (context) =>
      readResult("probeHostOnlySurface", context),
    scanSnapshotCanaries: async (context) =>
      readResult("scanSnapshotCanaries", context),
    collectBroadcasts: async (context) =>
      readResult("collectBroadcasts", context),
    probeUnsafeRendering: async (context) =>
      readResult("probeUnsafeRendering", context),
    disconnect: async (context) => readResult("disconnect", context),
    exportBundle: async (context) => {
      assertLane("exportBundle", context);
      failClosed();
    },
  });
}

/**
 * Build real external-client ports exclusively from injected trust and
 * out-of-band boundaries. This module never opens a network client or process.
 *
 * @param {{sys: object, booking: object}} options
 * @returns {{PlayerPort: object, ExternalClientHandoffPort: object}}
 */
export function createRealExternalClientPorts({ sys, booking: rawBooking } = {}) {
  let booking;
  try {
    booking = validateBooking(rawBooking);
  } catch {
    booking = null;
  }
  const lanes = new Map();

  const playerPort = {};
  for (const method of PLAYER_METHODS) {
    playerPort[method] = async (...args) => {
      const context = args[0];
      if (!isRecord(context) || typeof context.laneId !== "string") {
        failClosed();
      }
      const lane = lanes.get(context.laneId);
      if (!lane) failClosed();
      return playerPortForLane(lane, booking, lane.request, context.laneId)[method](
        ...args,
      );
    };
  }

  const externalClientHandoffPort = Object.freeze({
    async requestLane(rawRequest) {
      if (!booking ||
          !isRecord(sys) ||
          typeof sys.clock?.nowUtc !== "function" ||
          typeof sys.clock?.monotonic !== "function" ||
          typeof sys.clock?.sleep !== "function" ||
          typeof sys.keySource?.getPrimarySigningKey !== "function" ||
          typeof sys.outOfBandPresenter?.present !== "function" ||
          typeof sys.returnedBundle?.locate !== "function" ||
          typeof sys.verifiedBundle?.read !== "function" ||
          typeof sys.runLedger?.recordLaneRequest !== "function" ||
           typeof sys.process?.runBounded !== "function" ||
           typeof sys.fs?.lstat !== "function" ||
           typeof sys.fs?.realpath !== "function" ||
           typeof sys.fs?.readlink !== "function" ||
           typeof sys.fs?.readFileBounded !== "function" ||
          typeof sys.verifierInterpreter !== "string" ||
          !isAbsolute(sys.verifierInterpreter) ||
          resolve(sys.verifierInterpreter) !== sys.verifierInterpreter ||
          /[\0\r\n]/.test(sys.verifierInterpreter)) {
        failClosed();
      }
      const request = validateRequest(rawRequest, booking);
      const plan = validatePlan(
        booking.scenarioPlans[request.scenario]?.[request.partyShape],
        request.scenario,
        request.partyShape,
      );
      const keyPair = await injected(() => sys.keySource.getPrimarySigningKey({
        bookingId: booking.bookingId,
        runId: booking.runId,
      }));
      if (!exactKeys(keyPair, ["privateKey", "publicKeyPem"]) ||
          typeof keyPair.publicKeyPem !== "string" ||
          !keyPair.privateKey ||
          keyPair.privateKey.type !== "private" ||
          keyPair.privateKey.asymmetricKeyType !== "ed25519") {
        failClosed();
      }
      const issuedAt = await injected(() => sys.clock.nowUtc());
      let signed;
      try {
        signed = buildSignedScript(request, booking, plan, keyPair, issuedAt);
      } catch {
        failClosed();
      }
      const tokenSys = sys.agentTokenSys;
      if (!isRecord(tokenSys)) failClosed();
      let tokenRecord = await injected(() => issueOneTimeToken({
          scriptBytes: signed.scriptBytes,
          scriptSignature: signed.signature,
          scope: {
            booking_digest: booking.bookingDigest,
            preflight_digest: booking.preflightDigest,
            agent_key_sha256: booking.agentKeySha256,
            booking_not_before_utc: booking.bookingNotBeforeUtc,
            booking_not_after_utc: booking.bookingNotAfterUtc,
            client: booking.client,
            operator_label: booking.operatorLabel,
            seed_identity: booking.seedIdentity,
            operation_ids: booking.operationIds,
          },
          primaryPrivateKey: keyPair.privateKey,
          primaryPublicKeyPem: keyPair.publicKeyPem,
          sys: tokenSys,
        }));
      const tokenId = tokenRecord.tokenId;
      const tokenSha256 = tokenRecord.tokenSha256;
      const claimsBytes = tokenRecord.claimsBytes;
      let operatorToken = tokenRecord.token;
      const laneId = `${booking.runId}-${request.cell}-${request.scenario}-${request.partyShape}-${tokenId}`;
      try {
        let instructionSheet;
        try {
          instructionSheet = generateOperatorInstructionSheet({
            scriptBytes: signed.scriptBytes,
            claimsBytes,
            targetUrl: booking.targetUrl,
            trustedPublicKeySha256: primaryKeySha256(keyPair.publicKeyPem),
            nowUtc: issuedAt,
            privateReturnChannel: booking.privateReturnChannel,
          });
        } catch {
          failClosed();
        }
        await injected(() => sys.runLedger.recordLaneRequest(Object.freeze({
          laneId,
          bookingId: booking.bookingId,
          runId: booking.runId,
          sourceSha: booking.sourceSha,
          manifestSha256: booking.manifestSha256,
          cell: request.cell,
          scenario: request.scenario,
          partyShape: request.partyShape,
          targetHostname: booking.targetHostname,
          scriptSha256: signed.script.script_sha256,
          tokenId,
          tokenSha256,
          status: "issued",
        })));
        await injected(() => sys.outOfBandPresenter.present({
          laneId,
          targetUrl: booking.targetUrl,
          scriptBytes: signed.scriptBytes,
          claimsBytes,
          instructionSheet,
          token: operatorToken,
        }));
      } finally {
        operatorToken = "";
        tokenRecord = null;
      }

      const started = await injected(() => sys.clock.monotonic());
      let bundlePath = null;
      for (let poll = 0; poll < MAX_BUNDLE_POLLS; poll += 1) {
        const now = await injected(() => sys.clock.monotonic());
        if (!Number.isFinite(now) || now - started >= TIMEOUT_SECONDS) break;
        bundlePath = await injected(() =>
          sys.returnedBundle.locate({ laneId })
        );
        if (typeof bundlePath === "string" && bundlePath.length > 0) break;
        await injected(() => sys.clock.sleep(POLL_SECONDS));
      }
      if (typeof bundlePath !== "string" || bundlePath.length === 0) {
        failClosed();
      }
      if (!isAbsolute(bundlePath) ||
          resolve(bundlePath) !== bundlePath ||
          /[\0\r\n]/.test(bundlePath)) {
        failClosed();
      }
      let rootInfo;
      try {
        rootInfo = await injected(() => sys.fs.lstat(bundlePath));
        if (rootInfo.isDirectory !== true ||
            rootInfo.isSymbolicLink !== false ||
            await injected(() => sys.fs.realpath(bundlePath)) !== bundlePath) {
          failClosed();
        }
      } catch {
        failClosed();
      }
      const checksumBefore = await readChecksumManifest(sys, bundlePath);
      const python = sys.verifierInterpreter;
      const result = await injected(() =>
        sys.process.runBounded(
          python,
          [
            expectedVerifierPath(),
            "verify",
            bundlePath,
            "--manifest",
            booking.manifestPath,
            "--secret-file",
            booking.secretFile,
            "--booking-digest",
            booking.bookingDigest,
            "--preflight-digest",
            booking.preflightDigest,
            "--run-id",
            booking.runId,
            "--cell",
            request.cell,
            "--sha",
            booking.sourceSha,
          ],
          {
            cwd: REPO_ROOT,
            env: verifierEnvironment(sys),
            shell: false,
            timeoutMs: 120_000,
            maxOutputBytes: MAX_VERIFIER_OUTPUT_BYTES,
          },
        )
      );
      const verified = parseVerifierResult(result);
      const checksumAfter = await readChecksumManifest(sys, bundlePath);
      if (checksumAfter.bundleSha256 !== checksumBefore.bundleSha256) {
        failClosed();
      }
      const verifiedObservations = await readTypedObservations({
        sys,
        bundlePath,
        checksumManifest: checksumAfter,
        request,
        script: signed.script,
      });
      const expectedIdentity = Object.freeze({
        bookingId: booking.bookingId,
        runId: booking.runId,
        sourceSha: booking.sourceSha,
        manifestSha256: booking.manifestSha256,
        bookingDigest: booking.bookingDigest,
        preflightDigest: booking.preflightDigest,
        cell: request.cell,
        scenario: request.scenario,
        partyShape: request.partyShape,
      });
      const expectedSteps = Object.freeze(signed.script.steps.map((step) =>
        Object.freeze({
          step_id: step.step_id,
          type: step.type,
          ...(step.type === "await_condition"
            ? { condition: step.params.condition }
            : {}),
          ...(step.type === "collect"
            ? { scenario_id: step.params.scenario_id }
            : {}),
        })
      ));
      // The projection reader is advisory for observations: the typed result
      // comes from the checksummed bytes verified above and must match exactly.
      const returned = await injected(() => sys.verifiedBundle.read({
        bundlePath,
        scenario: request.scenario,
        partyShape: request.partyShape,
        maxFileBytes: MAX_BUNDLE_FILE_BYTES,
        observationRelativePath: verifiedObservations.relativePath,
        expectedIdentity,
        expectedSteps,
        verifierReceipt: Object.freeze({
          ...verified,
          bundle_sha256: checksumAfter.bundleSha256,
          observation_sha256: verifiedObservations.sha256,
        }),
      }));
      let projectionMatches = false;
      try {
        projectionMatches = isRecord(returned) &&
          Array.isArray(returned.observations) &&
          canonicalize(returned.observations) ===
            canonicalize(verifiedObservations.observations);
      } catch {
        failClosed();
      }
      if (!projectionMatches) {
        failClosed();
      }
      let bundle;
      try {
        bundle = validateReturnedBundle(
          { ...returned, observations: verifiedObservations.observations },
          request,
          booking,
          signed.script,
        );
      } catch {
        failClosed();
      }
      const lane = {
        request,
        plan,
        script: signed.script,
        bundle,
      };
      lanes.set(laneId, lane);
      await injected(() => sys.runLedger.recordLaneRequest(Object.freeze({
        laneId,
        bookingId: booking.bookingId,
        runId: booking.runId,
        sourceSha: booking.sourceSha,
        manifestSha256: booking.manifestSha256,
        cell: request.cell,
        scenario: request.scenario,
        partyShape: request.partyShape,
        targetHostname: booking.targetHostname,
        scriptSha256: signed.script.script_sha256,
        tokenId,
        tokenSha256,
        bundlePathSha256: checksumAfter.bundleSha256,
        status: "verified",
      })));
      return Object.freeze({
        laneId,
        url: booking.targetUrl,
      });
    },
  });

  return Object.freeze({
    PlayerPort: Object.freeze(playerPort),
    ExternalClientHandoffPort: externalClientHandoffPort,
  });
}

/**
 * Export only the verifier environment builder for deterministic boundary
 * tests; no secret-bearing values are accepted or returned.
 *
 * @param {object} sys
 * @returns {Readonly<object>}
 */
export function realExternalVerifierEnvironment(sys) {
  return verifierEnvironment(sys);
}
