// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  closeSync,
  constants,
  fstatSync,
  lstatSync,
  openSync,
  readFileSync,
  readdirSync,
} from "node:fs";
import { createHash } from "node:crypto";
import { isAbsolute, join, relative, resolve, sep } from "node:path";
import { canonicalize, parseJsonStrict } from "./canonical-json.mjs";
import { runClientBundleCli } from "./client-bundle-cli.mjs";
import {
  stepTypes,
  validateStepOutput,
} from "./step-script-schema.mjs";

const SHA256 = /^[a-f0-9]{64}$/;
const SOURCE_SHA = /^[a-f0-9]{40}$/;
const SCENARIO = /^S[1-8]$/;
const PARTY_SHAPES = new Set(["1pc", "4pc"]);
const STEP_TYPES = new Set(stepTypes());
const AWAIT_CONDITIONS = new Set([
  "public_ready",
  "player_connected",
  "event_cursor_at_least",
  "processing_state",
  "request_receipt",
  "access_denied",
  "snapshot_changed",
  "snapshot_resynchronized",
]);
const VERDICTS = new Set([
  "READY_FOR_PRIMARY_REVIEW",
  "FAIL",
  "BLOCKED",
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
const CLIENT_FIELDS = Object.freeze([
  "run_id",
  "source_sha",
  "manifest_sha256",
  "booking_digest",
  "preflight_digest",
  "cell",
  "attempted",
  "client",
  "started_utc",
  "ended_utc",
  "operator_label",
]);
const REASONS = Object.freeze({
  input: "bundle_verification_input_invalid",
  path: "bundle_path_invalid",
  json: "bundle_binding_invalid",
  mismatch: "bundle_binding_mismatch",
  checksum: "bundle_binding_checksum_invalid",
  scan: "bundle_verification_failed",
});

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

function sameJson(left, right) {
  try {
    return canonicalize(left) === canonicalize(right);
  } catch {
    return false;
  }
}

function readRegularFile(path, maxBytes) {
  let descriptor;
  try {
    const beforePath = lstatSync(path);
    if (!beforePath.isFile() || beforePath.isSymbolicLink() ||
        beforePath.size > maxBytes) {
      return null;
    }
    const flags = constants.O_RDONLY |
      (constants.O_NOFOLLOW ?? 0) |
      (constants.O_NONBLOCK ?? 0);
    descriptor = openSync(path, flags);
    const before = fstatSync(descriptor);
    if (!before.isFile() ||
        before.dev !== beforePath.dev ||
        before.ino !== beforePath.ino ||
        before.size > maxBytes) {
      closeSync(descriptor);
      descriptor = undefined;
      return null;
    }
    const bytes = readFileSync(descriptor);
    const after = fstatSync(descriptor);
    const afterPath = lstatSync(path);
    if (bytes.length > maxBytes ||
        after.dev !== before.dev ||
        after.ino !== before.ino ||
        after.size !== before.size ||
        after.mtimeMs !== before.mtimeMs ||
        after.ctimeMs !== before.ctimeMs ||
        afterPath.isSymbolicLink() ||
        afterPath.dev !== before.dev ||
        afterPath.ino !== before.ino) {
      closeSync(descriptor);
      descriptor = undefined;
      return null;
    }
    closeSync(descriptor);
    descriptor = undefined;
    return bytes;
  } catch {
    if (descriptor !== undefined) {
      try {
        closeSync(descriptor);
      } catch {
        // Return only the closed verification result.
      }
    }
    return null;
  }
}

function parseCanonicalJson(bytes) {
  if (!(bytes instanceof Uint8Array)) return null;
  let text;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    if (!/^[\x00-\x7f]*$/.test(text)) return null;
    const parsed = parseJsonStrict(text, { requireCanonical: true });
    return isRecord(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

function validateExpectedBinding(value, identity) {
  return exactKeys(value, BINDING_FIELDS) &&
    value.schema_id === "n4-agent-evidence-binding.v1" &&
    value.booking_id === identity.booking_id &&
    value.run_id === identity.run_id &&
    value.source_sha === identity.source_sha &&
    value.manifest_sha256 === identity.manifest_sha256 &&
    value.booking_digest === identity.booking_digest &&
    value.preflight_digest === identity.preflight_digest &&
    value.cell === identity.cell &&
    PARTY_SHAPES.has(value.party_shape) &&
    SCENARIO.test(value.scenario) &&
    SHA256.test(value.script_sha256) &&
    value.consumed_once === true &&
    value.uses === 1 &&
    SHA256.test(value.agent_key_sha256) &&
    SHA256.test(value.primary_key_sha256) &&
    typeof value.consumed_at_utc === "string" &&
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value.consumed_at_utc) &&
    SHA256.test(value.receipt_sha256);
}

function enumerateBindingFiles(root) {
  const found = [];
  const artifacts = join(root, "artifacts");
  let rootMetadata;
  try {
    rootMetadata = lstatSync(artifacts);
  } catch (error) {
    if (error?.code === "ENOENT") return found;
    throw new TypeError(REASONS.path);
  }
  if (rootMetadata.isSymbolicLink() || !rootMetadata.isDirectory()) {
    throw new TypeError(REASONS.path);
  }

  const visit = (directory) => {
    let entries;
    try {
      entries = readdirSync(directory, { withFileTypes: true });
    } catch {
      throw new TypeError(REASONS.path);
    }
    for (const entry of entries) {
      if (!/^[A-Za-z0-9._-]+$/.test(entry.name)) {
        throw new TypeError(REASONS.path);
      }
      const path = join(directory, entry.name);
      let metadata;
      try {
        metadata = lstatSync(path);
      } catch {
        throw new TypeError(REASONS.path);
      }
      if (metadata.isSymbolicLink()) throw new TypeError(REASONS.path);
      if (metadata.isDirectory()) {
        visit(path);
      } else if (metadata.isFile() &&
          entry.name === "agent-binding.json") {
        found.push(path);
      } else if (!metadata.isFile()) {
        throw new TypeError(REASONS.path);
      }
    }
  };
  visit(artifacts);
  return found;
}

function readChecksumMap(root) {
  const bytes = readRegularFile(join(root, "SHA256SUMS"), 1024 * 1024);
  if (bytes === null || !bytes.toString("ascii").endsWith("\n") ||
      !/^[\x00-\x7f]+$/.test(bytes.toString("ascii"))) {
    return null;
  }
  const entries = new Map();
  for (const line of bytes.toString("ascii").slice(0, -1).split("\n")) {
    const match = /^([a-f0-9]{64})  ([A-Za-z0-9._/-]+)$/.exec(line);
    if (match === null || entries.has(match[2])) return null;
    entries.set(match[2], match[1]);
  }
  return entries;
}

function verifyListedFile(root, relativePath, bytes, checksums) {
  const expected = checksums.get(relativePath);
  return typeof expected === "string" &&
    createHash("sha256").update(bytes).digest("hex") === expected;
}

function verifyExpectedInput(input) {
  if (!isRecord(input) ||
      typeof input.bundleDirectory !== "string" ||
      typeof input.manifestPath !== "string" ||
      typeof input.bookingDigest !== "string" ||
      !SHA256.test(input.bookingDigest) ||
      typeof input.preflightDigest !== "string" ||
      !SHA256.test(input.preflightDigest) ||
      typeof input.runId !== "string" ||
      input.runId.length === 0 ||
      typeof input.cell !== "string" ||
      !/^[A-Za-z0-9._-]+__[A-Za-z0-9._-]+$/.test(input.cell) ||
      typeof input.sourceSha !== "string" ||
      !SOURCE_SHA.test(input.sourceSha) ||
      !Array.isArray(input.expectedBindings) ||
      input.expectedBindings.length === 0 ||
       !Array.isArray(input.secretFiles) ||
       input.secretFiles.length === 0 ||
       input.secretFiles.some((path) =>
         typeof path !== "string" || !isAbsolute(path)
       ) ||
       (Object.hasOwn(input, "expectedSteps") &&
         (!Array.isArray(input.expectedSteps) ||
           input.expectedSteps.length === 0 ||
           input.expectedSteps.length > 1024))) {
    return null;
  }

  const identity = {
    booking_id: null,
    run_id: input.runId,
    source_sha: input.sourceSha,
    manifest_sha256: null,
    booking_digest: input.bookingDigest,
    preflight_digest: input.preflightDigest,
    cell: input.cell,
  };
  const expectedBindings = [];
  const keys = new Set();
  for (const binding of input.expectedBindings) {
    if (!isRecord(binding) ||
        binding.run_id !== identity.run_id ||
        binding.source_sha !== identity.source_sha ||
        binding.booking_digest !== identity.booking_digest ||
        binding.preflight_digest !== identity.preflight_digest ||
        binding.cell !== identity.cell ||
        !SHA256.test(binding.manifest_sha256) ||
        !SHA256.test(binding.booking_digest) ||
        !SHA256.test(binding.preflight_digest)) {
      return null;
    }
    if (identity.manifest_sha256 === null) {
      identity.manifest_sha256 = binding.manifest_sha256;
      identity.booking_id = binding.booking_id;
    }
    if (binding.manifest_sha256 !== identity.manifest_sha256 ||
        binding.booking_id !== identity.booking_id ||
        !validateExpectedBinding(binding, identity)) {
      return null;
    }
    const rowKey = `${binding.scenario}\0${binding.party_shape}`;
    if (keys.has(rowKey)) return null;
    keys.add(rowKey);
    expectedBindings.push(binding);
  }
  if (!expectedBindings.length) return null;

  let expectedSteps;
  if (Object.hasOwn(input, "expectedSteps")) {
    expectedSteps = [];
    const stepKeys = new Set();
    for (const step of input.expectedSteps) {
      const stepKeysExpected = [
        "scenario",
        "party_shape",
        "step_id",
        "type",
      ];
      if (step?.type === "await_condition") {
        stepKeysExpected.push("condition");
      } else if (step?.type === "collect") {
        stepKeysExpected.push("scenario_id");
      }
      if (!exactKeys(step, stepKeysExpected) ||
          !SCENARIO.test(step.scenario) ||
          !PARTY_SHAPES.has(step.party_shape) ||
          typeof step.step_id !== "string" ||
          !/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(step.step_id) ||
          typeof step.type !== "string" ||
          !STEP_TYPES.has(step.type) ||
          (step.type === "await_condition" &&
           !AWAIT_CONDITIONS.has(step.condition)) ||
          (step.type === "collect" &&
           step.scenario_id !== step.scenario) ||
          !keys.has(`${step.scenario}\0${step.party_shape}`)) {
        return null;
      }
      const key = `${step.scenario}\0${step.party_shape}\0${step.step_id}`;
      if (stepKeys.has(key)) return null;
      stepKeys.add(key);
      expectedSteps.push(Object.freeze({ ...step }));
    }
    expectedSteps = Object.freeze(expectedSteps);
  }

  const root = resolve(input.bundleDirectory);
  const manifestPath = resolve(input.manifestPath);
  if (!isAbsolute(root) || !isAbsolute(manifestPath) ||
      input.secretFiles.some((path) => {
        const secretPath = resolve(path);
        const relativePath = relative(root, secretPath);
        return relativePath === "" ||
          (!relativePath.startsWith(`..${sep}`) &&
           relativePath !== ".." &&
           !isAbsolute(relativePath));
      })) {
    return null;
  }
  return {
    root,
    manifestPath,
    identity,
    expectedBindings,
    secretFiles: input.secretFiles.map((path) => resolve(path)),
    expectedSteps,
  };
}

function runPythonVerification(parameters, secretFile) {
  return runClientBundleCli([
    "verify",
    parameters.root,
    "--manifest",
    parameters.manifestPath,
    "--booking-digest",
    parameters.identity.booking_digest,
    "--preflight-digest",
    parameters.identity.preflight_digest,
    "--run-id",
    parameters.identity.run_id,
    "--cell",
    parameters.identity.cell,
    "--sha",
    parameters.identity.source_sha,
    "--secret-file",
    secretFile,
  ]);
}

function verificationArguments(parameters, secretFile) {
  return [
    "verify",
    parameters.root,
    "--manifest",
    parameters.manifestPath,
    "--booking-digest",
    parameters.identity.booking_digest,
    "--preflight-digest",
    parameters.identity.preflight_digest,
    "--run-id",
    parameters.identity.run_id,
    "--cell",
    parameters.identity.cell,
    "--sha",
    parameters.identity.source_sha,
    "--secret-file",
    secretFile,
  ];
}

function parseArgvVerification(result) {
  try {
    if (!exactKeys(result, ["exitCode", "signal", "output"]) ||
        !exactKeys(result.output, ["text", "bytes", "truncated"]) ||
        !Number.isSafeInteger(result.exitCode) ||
        result.exitCode < 0 ||
        result.signal !== null ||
        typeof result.output.text !== "string" ||
        result.output.text.length > 32_768 ||
        !/^[\x00-\x7f]*$/.test(result.output.text) ||
        !Number.isSafeInteger(result.output.bytes) ||
        result.output.bytes !==
          Buffer.byteLength(result.output.text, "ascii") ||
        result.output.truncated !== false) {
      return {
        status: "BLOCKED",
        reasons: ["bundle_python_unavailable"],
        exitCode: null,
      };
    }
    const normalized = result.output.text.replace(/\r\n/g, "\n");
    if (!normalized.endsWith("\n")) {
      return {
        status: "BLOCKED",
        reasons: ["bundle_cli_output_invalid"],
        exitCode: result.exitCode,
      };
    }
    const lines = normalized.slice(0, -1).split("\n");
    const status = lines.shift();
    if (!VERDICTS.has(status) ||
        lines.some((reason) => !/^[a-z][a-z0-9_]{0,63}$/.test(reason))) {
      return {
        status: "BLOCKED",
        reasons: ["bundle_cli_output_invalid"],
        exitCode: result.exitCode,
      };
    }
    return { status, reasons: lines, exitCode: result.exitCode };
  } catch {
    return {
      status: "BLOCKED",
      reasons: ["bundle_cli_output_invalid"],
      exitCode: null,
    };
  }
}

function verifiedRows(parameters) {
  const sums = readChecksumMap(parameters.root);
  if (sums === null) return null;
  const rows = [];
  for (const binding of parameters.expectedBindings) {
    const relativePath =
      `results/${binding.scenario}/${binding.party_shape}/result.json`;
    const bytes = readRegularFile(
      join(parameters.root, ...relativePath.split("/")),
      8 * 1024 * 1024,
    );
    if (bytes === null || !verifyListedFile(parameters.root, relativePath, bytes, sums)) {
      return null;
    }
    const result = parseCanonicalJson(bytes);
    if (!exactKeys(result, [
      "cell",
      "scenario",
      "party_shape",
      "seed_identity",
      "client",
      "external_network_proof",
      "assertions",
    ]) ||
        result.cell !== parameters.identity.cell ||
        result.scenario !== binding.scenario ||
        result.party_shape !== binding.party_shape ||
        !Array.isArray(result.assertions)) {
      return null;
    }

    const artifactPath =
      `artifacts/${binding.scenario}/${binding.party_shape}/step-observations.json`;
    let observations = null;
    if (Array.isArray(parameters.expectedSteps)) {
      if (!sums.has(artifactPath)) return null;
      const artifactBytes = readRegularFile(
        join(parameters.root, ...artifactPath.split("/")),
        1024 * 1024,
      );
      const artifact = artifactBytes === null ||
          !verifyListedFile(parameters.root, artifactPath, artifactBytes, sums)
        ? null
        : parseCanonicalJson(artifactBytes);
      const expectedForRow = Array.isArray(parameters.expectedSteps)
        ? parameters.expectedSteps.filter((step) =>
          step.scenario === binding.scenario &&
          step.party_shape === binding.party_shape
        )
        : [];
      if (!exactKeys(artifact, [
        "schema_id",
        "cell",
        "scenario",
        "party_shape",
        "observations",
      ]) ||
          artifact.schema_id !== "neq.n4.step-observations.v1" ||
          artifact.cell !== parameters.identity.cell ||
          artifact.scenario !== binding.scenario ||
          artifact.party_shape !== binding.party_shape ||
          !Array.isArray(artifact.observations) ||
          expectedForRow.length === 0 ||
          expectedForRow.length !== artifact.observations.length ||
          artifact.observations.some((observation, index) =>
            !exactKeys(observation, ["step_id", "type", "result"]) ||
            observation.step_id !== expectedForRow[index].step_id ||
            observation.type !== expectedForRow[index].type ||
            !validateStepOutput(observation.type, observation.result) ||
            (observation.type === "await_condition" &&
             observation.result.condition !==
               expectedForRow[index].condition) ||
            (observation.type === "collect" &&
             observation.result.scenario_id !==
               expectedForRow[index].scenario_id)
          )) {
        return null;
      }
      observations = Object.freeze(
        artifact.observations.map((observation) =>
          Object.freeze({
            step_id: observation.step_id,
            type: observation.type,
            result: Object.freeze({ ...observation.result }),
          })
        ),
      );
    }
    rows.push(Object.freeze({
      scenario: binding.scenario,
      party_shape: binding.party_shape,
      result: Object.freeze(result),
      observations,
    }));
  }
  return Object.freeze(rows);
}

function verifyBundleBindings(parameters) {
  const clientBytes = readRegularFile(
    join(parameters.root, "client.json"),
    8 * 1024 * 1024,
  );
  if (clientBytes === null) return REASONS.path;
  const client = parseCanonicalJson(clientBytes);
  if (!exactKeys(client, CLIENT_FIELDS)) return REASONS.json;
  const identity = parameters.identity;
  if (client.run_id !== identity.run_id ||
      client.source_sha !== identity.source_sha ||
      client.manifest_sha256 !== identity.manifest_sha256 ||
      client.booking_digest !== identity.booking_digest ||
      client.preflight_digest !== identity.preflight_digest ||
      !isRecord(client.cell) ||
      client.cell.host !== identity.cell.split("__")[0] ||
      client.cell.client !== identity.cell.split("__")[1]) {
    return REASONS.mismatch;
  }

  const expectedRows = parameters.expectedBindings
    .map((binding) => `${binding.scenario}\0${binding.party_shape}`)
    .sort();
  const observedRows = [];
  const observedRowSet = new Set();
  if (!Array.isArray(client.attempted)) return REASONS.json;
  for (const row of client.attempted) {
    if (!exactKeys(row, ["scenario", "party_shape"]) ||
        !SCENARIO.test(row.scenario) ||
        !PARTY_SHAPES.has(row.party_shape)) {
      return REASONS.json;
    }
    const rowKey = `${row.scenario}\0${row.party_shape}`;
    if (observedRowSet.has(rowKey)) return REASONS.mismatch;
    observedRowSet.add(rowKey);
    observedRows.push(rowKey);
  }
  observedRows.sort();
  if (observedRows.join("\n") !== expectedRows.join("\n")) {
    return REASONS.mismatch;
  }

  let bindingFiles;
  try {
    bindingFiles = enumerateBindingFiles(parameters.root);
  } catch {
    return REASONS.path;
  }
  if (bindingFiles.length !== parameters.expectedBindings.length) {
    return REASONS.mismatch;
  }
  const checksumMap = readChecksumMap(parameters.root);
  if (checksumMap === null ||
      !verifyListedFile(parameters.root, "client.json", clientBytes, checksumMap)) {
    return REASONS.checksum;
  }

  const byPath = new Map();
  for (const expected of parameters.expectedBindings) {
    const relativePath =
      `artifacts/${expected.scenario}/${expected.party_shape}/agent-binding.json`;
    byPath.set(resolve(parameters.root, ...relativePath.split("/")), {
      relativePath,
      expected,
    });
  }
  for (const path of bindingFiles) {
    const entry = byPath.get(resolve(path));
    if (entry === undefined) return REASONS.mismatch;
    const bytes = readRegularFile(path, 16 * 1024);
    if (bytes === null) return REASONS.path;
    if (!verifyListedFile(parameters.root, entry.relativePath, bytes, checksumMap)) {
      return REASONS.checksum;
    }
    const observed = parseCanonicalJson(bytes);
    if (!exactKeys(observed, BINDING_FIELDS)) return REASONS.json;
    if (!sameJson(observed, entry.expected)) return REASONS.mismatch;
    byPath.delete(resolve(path));
  }
  if (byPath.size !== 0) return REASONS.mismatch;
  return null;
}

/**
 * Check only the primary-side row and agent-binding records.
 *
 * This deliberately does not run the Python collector, verify result payloads,
 * or perform the N3 leak scan, so `valid` is not a bundle acceptance verdict.
 *
 * @param {object} input
 * @returns {Readonly<{valid:boolean,reason:string|null}>}
 */
export function verifyOperatorClientBundleBindingRecords(input = {}) {
  const parameters = verifyExpectedInput(input);
  if (parameters === null) {
    return Object.freeze({ valid: false, reason: REASONS.input });
  }
  const reason = verifyBundleBindings(parameters);
  return Object.freeze({ valid: reason === null, reason });
}

function blocked(reason) {
  return Object.freeze({
    status: "BLOCKED",
    reasons: Object.freeze([reason]),
  });
}

/**
 * Verify a returned bundle with the existing Python N4 verifier and compare
 * each row's agent binding and typed observations against independent
 * primary-side expectations.
 *
 * @param {object} input
 * @returns {Readonly<{status:string,reasons:readonly string[],bundle_sha256?:string}>}
 */
export function verifyOperatorClientBundle(input = {}) {
  const parameters = verifyExpectedInput(input);
  if (parameters === null) return blocked(REASONS.input);

  let verifiedOnce = false;
  for (const secretFile of parameters.secretFiles) {
    const result = runPythonVerification(parameters, secretFile);
    if (result.status !== "READY_FOR_PRIMARY_REVIEW" ||
        result.exitCode !== 0 ||
        result.reasons.length !== 0) {
      return Object.freeze({
        status: result.status === "FAIL" ? "FAIL" : "BLOCKED",
        reasons: Object.freeze(
          result.reasons.length > 0
            ? [...result.reasons]
            : ["bundle_verification_failed"],
        ),
      });
    }
    verifiedOnce = true;
  }
  if (!verifiedOnce) return blocked(REASONS.input);

  const bindingError = verifyBundleBindings(parameters);
  if (bindingError !== null) {
    return Object.freeze({
      status: bindingError === REASONS.mismatch
        ? "FAIL"
        : "BLOCKED",
      reasons: Object.freeze([bindingError]),
    });
  }
  const sumsBytes = readRegularFile(
    join(parameters.root, "SHA256SUMS"),
    1024 * 1024,
  );
  if (sumsBytes === null) {
    return blocked(REASONS.path);
  }
  return Object.freeze({
    status: "READY_FOR_PRIMARY_REVIEW",
    reasons: Object.freeze([]),
    bundle_sha256: createHash("sha256").update(sumsBytes).digest("hex"),
  });
}

/**
 * Verify a returned bundle through an injected argv-only Python boundary.
 * The returned row data is exposed only after the Python verdict, binding
 * records, row checksums, and the required typed-observation artifacts all
 * pass.
 *
 * @param {object} input
 * @param {(argumentsList:string[]) => Promise<object>} runArgv
 * @returns {Promise<Readonly<object>>}
 */
export async function verifyOperatorClientBundleWithArgv(
  input = {},
  { runArgv } = {},
) {
  const parameters = verifyExpectedInput(input);
  if (parameters === null ||
      !Array.isArray(parameters.expectedSteps) ||
      typeof runArgv !== "function") {
    return blocked(REASONS.input);
  }

  let verifiedOnce = false;
  for (const secretFile of parameters.secretFiles) {
    let raw;
    try {
      raw = await runArgv(verificationArguments(parameters, secretFile));
    } catch {
      return blocked("bundle_python_unavailable");
    }
    const result = parseArgvVerification(raw);
    if (result.status !== "READY_FOR_PRIMARY_REVIEW" ||
        result.exitCode !== 0 ||
        result.reasons.length !== 0) {
      return Object.freeze({
        status: result.status === "FAIL" ? "FAIL" : "BLOCKED",
        reasons: Object.freeze(
          result.reasons.length > 0
            ? [...result.reasons]
            : ["bundle_verification_failed"],
        ),
      });
    }
    verifiedOnce = true;
  }
  if (!verifiedOnce) return blocked(REASONS.input);

  const bindingError = verifyBundleBindings(parameters);
  if (bindingError !== null) {
    return Object.freeze({
      status: bindingError === REASONS.mismatch ? "FAIL" : "BLOCKED",
      reasons: Object.freeze([bindingError]),
    });
  }
  const sumsBytes = readRegularFile(
    join(parameters.root, "SHA256SUMS"),
    1024 * 1024,
  );
  const rows = verifiedRows(parameters);
  if (sumsBytes === null || rows === null) return blocked(REASONS.checksum);
  return Object.freeze({
    status: "READY_FOR_PRIMARY_REVIEW",
    reasons: Object.freeze([]),
    bundle_sha256: createHash("sha256").update(sumsBytes).digest("hex"),
    rows,
  });
}
