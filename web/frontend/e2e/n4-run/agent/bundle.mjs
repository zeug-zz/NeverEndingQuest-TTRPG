// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  closeSync,
  constants,
  lstatSync,
  mkdirSync,
  openSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { createHash } from "node:crypto";
import { basename, dirname, extname, join, resolve } from "node:path";
import { canonicalize, parseJsonStrict } from "./canonical-json.mjs";
import {
  authorizationReceiptSha256,
  isOperatorAgentAuthorization,
} from "./authorization.mjs";
import { sealClientBundle } from "./client-bundle-cli.mjs";

const SHA256 = /^[a-f0-9]{64}$/;
const SOURCE_SHA = /^[a-f0-9]{40}$/;
const UTC_SECOND = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const SCENARIO = /^S[1-8]$/;
const PARTY_SHAPES = new Set(["1pc", "4pc"]);
const CLIENT_FIELDS = Object.freeze([
  "os",
  "os_version",
  "browser",
  "browser_version",
]);
const RESULT_FIELDS = Object.freeze([
  "cell",
  "scenario",
  "party_shape",
  "seed_identity",
  "client",
  "external_network_proof",
  "assertions",
]);
const BINDING_FIELDS = Object.freeze([
  "schema_id",
  "booking_id",
  "run_id",
  "source_sha",
  "manifest_sha256",
  "booking_digest",
  "preflight_digest",
  "cell",
  "party_shape",
  "scenario",
  "script_sha256",
  "consumed_once",
  "uses",
  "agent_key_sha256",
  "primary_key_sha256",
  "consumed_at_utc",
  "receipt_sha256",
]);
const SENSITIVE_FIELD = /(?:password|passwd|secret|token|credential|cookie|invitation|invite|authorization|auth[_-]?header|api[_-]?key|private[_-]?key|session[_-]?id)/i;
const SENSITIVE_VALUE = /(?:\bpassword\b|\bpasswd\b|\bsecret\b|\btoken\b|\bcredential\b|\bcookie\b|\binvitation\b|\binvite\b|https?:\/\/|(?:^|\W)sk-[A-Za-z0-9]{12,}(?:$|\W)|(?:^|\W)gh[pousr]_[A-Za-z0-9]{12,}(?:$|\W))/i;
const ARTIFACT_EXTENSIONS = new Set([
  ".png",
  ".jpg",
  ".txt",
  ".log",
  ".json",
]);

export class OperatorBundleError extends Error {
  /**
   * @param {string} code
   */
  constructor(code) {
    super(code);
    this.name = "OperatorBundleError";
    this.code = code;
  }
}

function isRecord(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const prototype = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") ===
      [...keys].sort().join("\0");
}

function assertSafeJson(value) {
  const visit = (current) => {
    if (typeof current === "string") {
      if (SENSITIVE_VALUE.test(current)) {
        throw new OperatorBundleError("bundle_sensitive_content");
      }
      return;
    }
    if (Array.isArray(current)) {
      for (const item of current) visit(item);
      return;
    }
    if (!isRecord(current)) return;
    for (const [key, child] of Object.entries(current)) {
      if (SENSITIVE_FIELD.test(key)) {
        throw new OperatorBundleError("bundle_sensitive_field");
      }
      visit(child);
    }
  };
  visit(value);
}

function jsonBytes(value) {
  let canonical;
  try {
    canonical = canonicalize(value);
    const parsed = parseJsonStrict(canonical, { requireCanonical: true });
    assertSafeJson(parsed);
  } catch (error) {
    if (error instanceof OperatorBundleError) throw error;
    throw new OperatorBundleError("bundle_json_invalid");
  }
  return Buffer.from(canonical, "ascii");
}

function utcMilliseconds(value) {
  if (typeof value !== "string" || !UTC_SECOND.test(value)) return null;
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed) ||
      new Date(parsed).toISOString().replace(".000Z", "Z") !== value) {
    return null;
  }
  return parsed;
}

function publicIdentity(claims) {
  if (!isRecord(claims) ||
      typeof claims.booking_id !== "string" ||
      typeof claims.run_id !== "string" ||
      typeof claims.source_sha !== "string" ||
      !SOURCE_SHA.test(claims.source_sha) ||
      !SHA256.test(claims.manifest_sha256) ||
      !SHA256.test(claims.booking_digest) ||
      !SHA256.test(claims.preflight_digest) ||
      typeof claims.cell !== "string" ||
      !/^[A-Za-z0-9._-]+__[A-Za-z0-9._-]+$/.test(claims.cell) ||
      typeof claims.party_shape !== "string" ||
      !PARTY_SHAPES.has(claims.party_shape) ||
      !Array.isArray(claims.scenarios) ||
      claims.scenarios.length < 1 ||
      claims.scenarios.some((scenario) => !SCENARIO.test(scenario)) ||
      new Set(claims.scenarios).size !== claims.scenarios.length ||
      !exactKeys(claims.client, CLIENT_FIELDS) ||
      CLIENT_FIELDS.some((field) =>
        typeof claims.client[field] !== "string" ||
        claims.client[field].length === 0
      ) ||
      typeof claims.operator_label !== "string" ||
      claims.operator_label.length === 0 ||
      !isRecord(claims.seed_identity) ||
      typeof claims.seed_identity.fixture_id !== "string" ||
      !SHA256.test(claims.seed_identity.sha256)) {
    throw new OperatorBundleError("bundle_authorization_invalid");
  }
  const [host, client] = claims.cell.split("__");
  if (!host || !client || claims.cell.split("__").length !== 2) {
    throw new OperatorBundleError("bundle_authorization_invalid");
  }
  return Object.freeze({
    booking_id: claims.booking_id,
    run_id: claims.run_id,
    source_sha: claims.source_sha,
    manifest_sha256: claims.manifest_sha256,
    booking_digest: claims.booking_digest,
    preflight_digest: claims.preflight_digest,
    cell: claims.cell,
    host,
    client,
    party_shape: claims.party_shape,
    scenarios: Object.freeze([...claims.scenarios]),
    clientMetadata: claims.client,
    operatorLabel: claims.operator_label,
    seedIdentity: claims.seed_identity,
  });
}

function stepAssertions(script, scenario) {
  const collect = script.steps.filter((step) =>
    step.type === "collect" && step.params.scenario_id === scenario
  );
  if (collect.length !== 1) {
    throw new OperatorBundleError("bundle_collect_step_invalid");
  }
  return collect[0].params.assertion_ids;
}

function validateResult(result, identity, scenario, partyShape, claims) {
  if (!exactKeys(result, RESULT_FIELDS) ||
      result.cell !== identity.cell ||
      result.scenario !== scenario ||
      result.party_shape !== partyShape ||
      !exactKeys(result.seed_identity, ["fixture_id", "sha256"]) ||
      result.seed_identity.fixture_id !== claims.seed_identity.fixture_id ||
      result.seed_identity.sha256 !== claims.seed_identity.sha256 ||
      canonicalize(result.client) !== canonicalize(claims.client) ||
      !Array.isArray(result.assertions)) {
    throw new OperatorBundleError("bundle_result_identity_invalid");
  }
  const expectedAssertions = stepAssertions(claims.script, scenario);
  const ids = [];
  for (const assertion of result.assertions) {
    if (!exactKeys(assertion, ["id", "expected", "observed", "verdict"]) ||
        typeof assertion.id !== "string" ||
        typeof assertion.expected !== "string" ||
        typeof assertion.observed !== "string" ||
        !["ok", "fail", "blocked"].includes(assertion.verdict)) {
      throw new OperatorBundleError("bundle_result_invalid");
    }
    ids.push(assertion.id);
  }
  if (ids.length !== expectedAssertions.length ||
      new Set(ids).size !== ids.length ||
      [...ids].sort().join("\0") !== [...expectedAssertions].sort().join("\0")) {
    throw new OperatorBundleError("bundle_assertions_mismatch");
  }
}

function bindingFor(authorization, identity, scenario) {
  const claims = authorization.claims;
  const consumption = authorization.tokenConsumption;
  if (consumption?.consumed !== true || consumption?.uses !== 1 ||
      typeof consumption.consumedAt !== "string" ||
      !UTC_SECOND.test(consumption.consumedAt) ||
      !SHA256.test(claims.agent_key_sha256) ||
      !SHA256.test(authorization.primaryKeySha256) ||
      !SHA256.test(authorization.scriptSha256)) {
    throw new OperatorBundleError("bundle_consumption_invalid");
  }
  let receipt;
  try {
    receipt = authorizationReceiptSha256(authorization);
  } catch {
    throw new OperatorBundleError("bundle_consumption_invalid");
  }
  const binding = {
    schema_id: "n4-agent-evidence-binding.v1",
    booking_id: identity.booking_id,
    run_id: identity.run_id,
    source_sha: identity.source_sha,
    manifest_sha256: identity.manifest_sha256,
    booking_digest: identity.booking_digest,
    preflight_digest: identity.preflight_digest,
    cell: identity.cell,
    party_shape: identity.party_shape,
    scenario,
    script_sha256: authorization.scriptSha256,
    consumed_once: true,
    uses: 1,
    agent_key_sha256: claims.agent_key_sha256,
    primary_key_sha256: authorization.primaryKeySha256,
    consumed_at_utc: consumption.consumedAt,
    receipt_sha256: receipt,
  };
  assertSafeJson(binding);
  return Object.freeze(binding);
}

function validateSegment(segment) {
  if (!exactKeys(segment, [
    "authorization",
    "started_utc",
    "ended_utc",
    "rows",
  ]) ||
      !isOperatorAgentAuthorization(segment.authorization) ||
      !Array.isArray(segment.rows) ||
      segment.rows.length === 0) {
    throw new OperatorBundleError("bundle_segment_invalid");
  }
  const authorization = segment.authorization;
  const claims = authorization.claims;
  const identity = publicIdentity(claims);
  const startedMs = utcMilliseconds(segment.started_utc);
  const endedMs = utcMilliseconds(segment.ended_utc);
  const notBeforeMs = utcMilliseconds(authorization.script.not_before_utc);
  const notAfterMs = utcMilliseconds(authorization.script.not_after_utc);
  if (startedMs === null || endedMs === null || startedMs > endedMs ||
      notBeforeMs === null || notAfterMs === null ||
      startedMs < notBeforeMs || endedMs > notAfterMs ||
      authorization.tokenConsumption?.consumed !== true ||
      authorization.tokenConsumption?.uses !== 1) {
    throw new OperatorBundleError("bundle_segment_window_invalid");
  }
  if (authorization.script.script_sha256 !== authorization.scriptSha256 ||
      authorization.script.booking_id !== identity.booking_id ||
      authorization.script.run_id !== identity.run_id ||
      authorization.script.source_sha !== identity.source_sha ||
      authorization.script.manifest_sha256 !== identity.manifest_sha256 ||
      authorization.script.cell !== identity.cell ||
      authorization.script.party_shape !== identity.party_shape ||
      authorization.script.target_hostname !== authorization.target.hostname) {
    throw new OperatorBundleError("bundle_authorization_binding_invalid");
  }
  return Object.freeze({
    authorization,
    identity,
    rows: segment.rows,
    startedUtc: segment.started_utc,
    startedMs,
    endedUtc: segment.ended_utc,
    endedMs,
  });
}

function writeNewFile(path, bytes) {
  let descriptor;
  try {
    descriptor = openSync(path, constants.O_WRONLY | constants.O_CREAT |
      constants.O_EXCL, 0o600);
    writeFileSync(descriptor, bytes);
    closeSync(descriptor);
  } catch {
    if (descriptor !== undefined) {
      try {
        closeSync(descriptor);
      } catch {
        // The bounded failure is reported below.
      }
    }
    throw new OperatorBundleError("bundle_write_failed");
  }
}

function writeJson(root, relative, value) {
  const path = join(root, ...relative.split("/"));
  mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
  writeNewFile(path, jsonBytes(value));
}

function writeArtifact(root, scenario, partyShape, artifact) {
  if (!exactKeys(artifact, ["name", "content"]) ||
      typeof artifact.name !== "string" ||
      artifact.name === "agent-binding.json" ||
      !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(artifact.name) ||
      !ARTIFACT_EXTENSIONS.has(extname(artifact.name).toLowerCase()) ||
      !(typeof artifact.content === "string" ||
        artifact.content instanceof Uint8Array)) {
    throw new OperatorBundleError("bundle_artifact_invalid");
  }
  const bytes = typeof artifact.content === "string"
    ? Buffer.from(artifact.content, "ascii")
    : Buffer.from(artifact.content);
  if (typeof artifact.content === "string" &&
      bytes.toString("ascii") !== artifact.content) {
    throw new OperatorBundleError("bundle_artifact_invalid");
  }
  if ([".json", ".txt", ".log"].includes(extname(artifact.name).toLowerCase())) {
    const text = bytes.toString("ascii");
    if (Buffer.from(text, "ascii").compare(bytes) !== 0 ||
        SENSITIVE_VALUE.test(text)) {
      throw new OperatorBundleError("bundle_sensitive_content");
    }
    if (extname(artifact.name).toLowerCase() === ".json") {
      try {
        assertSafeJson(parseJsonStrict(text));
      } catch (error) {
        if (error instanceof OperatorBundleError) throw error;
        throw new OperatorBundleError("bundle_artifact_invalid");
      }
    }
  }
  const path = join(
    root,
    "artifacts",
    scenario,
    partyShape,
    artifact.name,
  );
  mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
  writeNewFile(path, bytes);
}

/**
 * Write one or more independently signed party-shape runs into the established
 * N4 remote-client bundle layout, then seal it through the existing N3 helper.
 *
 * @param {{segments:object[],outputDirectory:string}} input
 * @returns {{status:string,bundle_path:string,bundle_sha256:string,row_count:number}}
 */
export function writeOperatorClientBundle({
  segments,
  outputDirectory,
} = {}) {
  if (!Array.isArray(segments) || segments.length === 0 ||
      typeof outputDirectory !== "string" || outputDirectory.length === 0) {
    throw new OperatorBundleError("bundle_input_invalid");
  }
  const normalizedSegments = segments.map(validateSegment);
  const firstIdentity = normalizedSegments[0].identity;
  const agentKey = normalizedSegments[0].authorization.claims.agent_key_sha256;
  const commonFields = [
    "booking_id",
    "run_id",
    "source_sha",
    "manifest_sha256",
    "booking_digest",
    "preflight_digest",
    "cell",
    "host",
    "client",
    "operatorLabel",
  ];
  for (const segment of normalizedSegments) {
    const identity = segment.identity;
    if (commonFields.some((field) =>
      field === "operatorLabel"
        ? segment.authorization.claims.operator_label !==
          normalizedSegments[0].authorization.claims.operator_label
        : identity[field] !== firstIdentity[field]
    ) ||
        segment.authorization.claims.agent_key_sha256 !== agentKey) {
      throw new OperatorBundleError("bundle_segment_binding_mismatch");
    }
  }

  const rows = new Map();
  const bindings = new Map();
  let startedMs = Number.POSITIVE_INFINITY;
  let endedMs = Number.NEGATIVE_INFINITY;
  for (const segment of normalizedSegments) {
    const authorization = segment.authorization;
    const identity = segment.identity;
    startedMs = Math.min(startedMs, segment.startedMs);
    endedMs = Math.max(endedMs, segment.endedMs);
    for (const row of segment.authorization.script.steps
      .filter((step) => step.type === "collect")) {
      if (!identity.scenarios.includes(row.params.scenario_id)) {
        throw new OperatorBundleError("bundle_collect_step_invalid");
      }
    }
    for (const row of segment.rows) {
      if (!exactKeys(row, ["scenario", "party_shape", "result", "artifacts"]) &&
          !exactKeys(row, ["scenario", "party_shape", "result"])) {
        throw new OperatorBundleError("bundle_row_invalid");
      }
      const scenario = row.scenario;
      const partyShape = row.party_shape;
      if (!SCENARIO.test(scenario) ||
          !PARTY_SHAPES.has(partyShape) ||
          partyShape !== identity.party_shape ||
          !identity.scenarios.includes(scenario)) {
        throw new OperatorBundleError("bundle_row_identity_invalid");
      }
      const rowKey = `${scenario}\0${partyShape}`;
      if (rows.has(rowKey)) {
        throw new OperatorBundleError("bundle_row_duplicate");
      }
      validateResult(
        row.result,
        identity,
        scenario,
        partyShape,
        {
          seed_identity: identity.seedIdentity,
          client: identity.clientMetadata,
          script: authorization.script,
        },
      );
      const binding = bindingFor(authorization, identity, scenario);
      rows.set(rowKey, Object.freeze({
        scenario,
        partyShape,
        result: row.result,
        artifacts: row.artifacts ?? [],
      }));
      bindings.set(rowKey, binding);
    }
  }

  if (rows.size === 0) {
    throw new OperatorBundleError("bundle_rows_missing");
  }
  const orderedRows = [...rows.values()].sort((left, right) =>
    left.scenario < right.scenario
      ? -1
      : left.scenario > right.scenario
        ? 1
        : left.partyShape < right.partyShape
          ? -1
          : left.partyShape > right.partyShape
            ? 1
            : 0
  );
  const startedUtc = new Date(startedMs).toISOString().replace(".000Z", "Z");
  const endedUtc = new Date(endedMs).toISOString().replace(".000Z", "Z");
  const outputPath = resolve(outputDirectory);
  const outputName = basename(outputPath);
  if (!outputName || outputName === "." || outputName === "..") {
    throw new OperatorBundleError("bundle_path_invalid");
  }

  let rootCreated = false;
  try {
    mkdirSync(outputPath, { recursive: false, mode: 0o700 });
    rootCreated = true;
    const rootMetadata = lstatSync(outputPath);
    if (!rootMetadata.isDirectory() || rootMetadata.isSymbolicLink()) {
      throw new OperatorBundleError("bundle_path_invalid");
    }

    const clientDocument = {
      run_id: firstIdentity.run_id,
      source_sha: firstIdentity.source_sha,
      manifest_sha256: firstIdentity.manifest_sha256,
      booking_digest: firstIdentity.booking_digest,
      preflight_digest: firstIdentity.preflight_digest,
      cell: {
        host: firstIdentity.host,
        client: firstIdentity.client,
      },
      attempted: orderedRows.map((row) => ({
        scenario: row.scenario,
        party_shape: row.partyShape,
      })),
      client: normalizedSegments[0].authorization.claims.client,
      started_utc: startedUtc,
      ended_utc: endedUtc,
      operator_label:
        normalizedSegments[0].authorization.claims.operator_label,
    };
    writeJson(outputPath, "client.json", clientDocument);

    for (const row of orderedRows) {
      writeJson(
        outputPath,
        `results/${row.scenario}/${row.partyShape}/result.json`,
        row.result,
      );
      const binding = bindings.get(`${row.scenario}\0${row.partyShape}`);
      writeJson(
        outputPath,
        `artifacts/${row.scenario}/${row.partyShape}/agent-binding.json`,
        binding,
      );
      if (!Array.isArray(row.artifacts)) {
        throw new OperatorBundleError("bundle_artifact_invalid");
      }
      const artifactNames = new Set();
      for (const artifact of row.artifacts) {
        if (artifactNames.has(artifact?.name)) {
          throw new OperatorBundleError("bundle_artifact_duplicate");
        }
        artifactNames.add(artifact?.name);
        writeArtifact(
          outputPath,
          row.scenario,
          row.partyShape,
          artifact,
        );
      }
    }

    const sealed = sealClientBundle(outputPath);
    if (sealed.status !== "READY_FOR_PRIMARY_REVIEW" ||
        sealed.exitCode !== 0 ||
        sealed.reasons.length !== 0) {
      throw new OperatorBundleError("bundle_seal_failed");
    }
    const sums = readFileSync(join(outputPath, "SHA256SUMS"));
    return Object.freeze({
      status: "READY_FOR_PRIMARY_REVIEW",
      bundle_path: outputPath,
      bundle_sha256: createHash("sha256").update(sums).digest("hex"),
      row_count: rows.size,
    });
  } catch (error) {
    if (rootCreated) {
      try {
        rmSync(outputPath, { recursive: true, force: true });
      } catch {
        // Preserve only the bounded public error code.
      }
    }
    if (error instanceof OperatorBundleError) throw error;
    throw new OperatorBundleError("bundle_write_failed");
  }
}

/**
 * Produce the row-scoped public binding expected by the primary verifier.
 *
 * @param {object} authorization
 * @param {string} scenario
 * @returns {object}
 */
export function expectedAgentBundleBinding(authorization, scenario) {
  if (!isOperatorAgentAuthorization(authorization) ||
      !SCENARIO.test(scenario)) {
    throw new OperatorBundleError("bundle_authorization_invalid");
  }
  const identity = publicIdentity(authorization.claims);
  if (!identity.scenarios.includes(scenario)) {
    throw new OperatorBundleError("bundle_scenario_unbound");
  }
  return bindingFor(authorization, identity, scenario);
}
