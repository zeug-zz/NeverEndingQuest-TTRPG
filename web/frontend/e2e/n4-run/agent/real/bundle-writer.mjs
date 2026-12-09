// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  createHash,
} from "node:crypto";
import {
  constants as fsConstants,
} from "node:fs";
import * as nativeFsSync from "node:fs";
import * as nodePath from "node:path";
import { win32 as win32Path } from "node:path";
import { authorizationReceiptSha256 } from "../authorization.mjs";
import { canonicalize } from "../canonical-json.mjs";
import { validateStepOutput } from "../step-script-schema.mjs";
import { validateWindowsPrivatePath } from "./windows-private-acl.mjs";

const DIRECTORY_MODE = 0o700;
const FILE_MODE = 0o600;
const OPEN_CREATE =
  fsConstants.O_WRONLY |
  fsConstants.O_CREAT |
  fsConstants.O_EXCL |
  (fsConstants.O_NOFOLLOW ?? 0);
const SCENARIO = /^S[1-8]$/;
const PARTY_SHAPE = /^(?:1pc|4pc)$/;
const SHA256 = /^[a-f0-9]{64}$/;
const SOURCE_SHA = /^[a-f0-9]{40}$/;
const UTC_SECOND = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const SAFE_ARTIFACT_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;

function bundleError(code) {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

function exactKeys(value, keys) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const own = Reflect.ownKeys(value);
  return own.length === keys.length &&
    own.every((key) => typeof key === "string") &&
    [...own].sort().join("\0") === [...keys].sort().join("\0");
}

function digest(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

function canonicalUtc(value) {
  if (typeof value !== "string" || !UTC_SECOND.test(value)) return null;
  const milliseconds = Date.parse(value);
  if (!Number.isFinite(milliseconds) ||
      new Date(milliseconds).toISOString().replace(".000Z", "Z") !== value) {
    return null;
  }
  return milliseconds;
}

function safeJson(value, seen = new Set()) {
  if (value === null ||
      typeof value === "string" ||
      typeof value === "boolean" ||
      (typeof value === "number" && Number.isFinite(value))) {
    return;
  }
  if (typeof value !== "object" || seen.has(value)) {
    throw bundleError("agent_bundle_json_invalid");
  }
  seen.add(value);
  if (Array.isArray(value)) {
    for (const child of value) safeJson(child, seen);
  } else {
    for (const key of Reflect.ownKeys(value)) {
      if (typeof key !== "string") {
        throw bundleError("agent_bundle_json_invalid");
      }
      safeJson(value[key], seen);
    }
  }
  seen.delete(value);
}

function assertMode(path, kind, platform, fsModule) {
  const stat = fsModule.lstatSync(path);
  const expected = kind === "directory" ? DIRECTORY_MODE : FILE_MODE;
  if (stat.isSymbolicLink() ||
      (platform === "win32" && !Number.isInteger(stat.attributes)) ||
      (stat.attributes & 0x400) !== 0 ||
      (kind === "directory" ? !stat.isDirectory() : !stat.isFile()) ||
      (platform !== "win32" &&
       (stat.uid !== process.getuid() ||
        (stat.mode & 0o7777) !== expected))) {
    throw bundleError("agent_bundle_path_unsafe");
  }
}

function ensureDirectory(root, target, platform, fsModule, pathModule) {
  const relativePath = pathModule.relative(root, target);
  if (relativePath === ".." ||
      relativePath.startsWith(`..${pathModule.sep}`) ||
      pathModule.isAbsolute(relativePath)) {
    throw bundleError("agent_bundle_path_unsafe");
  }
  let current = root;
  for (const component of relativePath.split(pathModule.sep).filter(Boolean)) {
    current = pathModule.join(current, component);
    try {
      fsModule.mkdirSync(current, { mode: DIRECTORY_MODE });
    } catch (error) {
      if (error?.code !== "EEXIST") {
        throw bundleError("agent_bundle_directory_unavailable");
      }
    }
    assertMode(current, "directory", platform, fsModule);
  }
}

function writeNewFile(path, value, platform, fsModule) {
  const text = canonicalize(value);
  if (/[^\x00-\x7f]/.test(text)) {
    throw bundleError("agent_bundle_non_ascii");
  }
  const bytes = Buffer.from(text, "ascii");
  let descriptor;
  try {
    descriptor = fsModule.openSync(path, OPEN_CREATE, FILE_MODE);
    fsModule.writeFileSync(descriptor, bytes);
    fsModule.closeSync(descriptor);
    descriptor = undefined;
    assertMode(path, "file", platform, fsModule);
  } catch {
    if (descriptor !== undefined) {
      try {
        fsModule.closeSync(descriptor);
      } catch {
        // A bounded failure is returned below.
      }
    }
    throw bundleError("agent_bundle_write_failed");
  }
}

function writeJson(root, pathParts, value, platform, fsModule, pathModule) {
  const fullPath = pathModule.join(root, ...pathParts);
  ensureDirectory(root, pathModule.dirname(fullPath), platform, fsModule, pathModule);
  writeNewFile(fullPath, value, platform, fsModule);
}

function bindingFor(authorization, claims, scenario) {
  const consumption = authorization.tokenConsumption;
  if (consumption?.consumed !== true ||
      consumption?.uses !== 1 ||
      canonicalUtc(consumption.consumedAt) === null ||
      !SHA256.test(claims.agent_key_sha256) ||
      !SHA256.test(authorization.primaryKeySha256) ||
      !SHA256.test(authorization.scriptSha256)) {
    throw bundleError("agent_bundle_binding_invalid");
  }
  return Object.freeze({
    schema_id: "n4-agent-evidence-binding.v1",
    booking_id: claims.booking_id,
    run_id: claims.run_id,
    source_sha: claims.source_sha,
    manifest_sha256: claims.manifest_sha256,
    booking_digest: claims.booking_digest,
    preflight_digest: claims.preflight_digest,
    cell: claims.cell,
    party_shape: claims.party_shape,
    scenario,
    script_sha256: authorization.scriptSha256,
    consumed_once: true,
    uses: 1,
    agent_key_sha256: claims.agent_key_sha256,
    primary_key_sha256: authorization.primaryKeySha256,
    consumed_at_utc: consumption.consumedAt,
    receipt_sha256: authorizationReceiptSha256(authorization),
  });
}

function stepGroupsByScenario(script) {
  if (!Array.isArray(script?.scenarios) ||
      script.scenarios.length === 0 ||
      new Set(script.scenarios).size !== script.scenarios.length ||
      !Array.isArray(script.steps)) {
    throw bundleError("agent_bundle_observations_invalid");
  }
  const declaredScenarios = new Set(script.scenarios);
  const groups = new Map();
  let current = [];
  for (const step of script.steps) {
    current.push(step);
    if (step.type === "collect") {
      const scenario = step.params?.scenario_id;
      if (!declaredScenarios.has(scenario) || groups.has(scenario)) {
        throw bundleError("agent_bundle_observations_invalid");
      }
      groups.set(scenario, Object.freeze([...current]));
      current = [];
    }
  }
  if (current.length !== 0 ||
      groups.size !== script.scenarios.length ||
      script.scenarios.some((scenario) => !groups.has(scenario))) {
    throw bundleError("agent_bundle_observations_invalid");
  }
  return groups;
}

function validateSegment(segment) {
  if (!exactKeys(segment, [
    "authorization",
    "started_utc",
    "ended_utc",
    "rows",
  ]) ||
      !segment.authorization ||
      !Array.isArray(segment.rows) ||
      segment.rows.length === 0) {
    throw bundleError("agent_bundle_segment_invalid");
  }
  const authorization = segment.authorization;
  const claims = authorization.claims;
  const started = canonicalUtc(segment.started_utc);
  const ended = canonicalUtc(segment.ended_utc);
  const notBefore = canonicalUtc(authorization.script?.not_before_utc);
  const notAfter = canonicalUtc(authorization.script?.not_after_utc);
  if (started === null ||
      ended === null ||
      started > ended ||
      notBefore === null ||
      notAfter === null ||
      started < notBefore ||
      ended > notAfter ||
      authorization.tokenConsumption?.consumed !== true ||
      authorization.tokenConsumption?.uses !== 1 ||
      typeof claims?.booking_id !== "string" ||
      typeof claims?.run_id !== "string" ||
      !SOURCE_SHA.test(claims.source_sha) ||
      !SHA256.test(claims.manifest_sha256) ||
      !SHA256.test(claims.booking_digest) ||
       !SHA256.test(claims.preflight_digest) ||
       typeof claims.cell !== "string" ||
       !/^[A-Za-z0-9._-]+__[A-Za-z0-9._-]+$/.test(claims.cell) ||
       !PARTY_SHAPE.test(claims.party_shape) ||
       !Array.isArray(claims.scenarios) ||
       !Array.isArray(authorization.script.steps) ||
       !Array.isArray(authorization.script.scenarios) ||
       authorization.script.target_hostname !== authorization.target?.hostname) {
    throw bundleError("agent_bundle_binding_invalid");
  }
  const scriptScenarios = authorization.script.scenarios;
  const claimScenarios = claims.scenarios;
  const stepsByScenario = stepGroupsByScenario(authorization.script);
  if (new Set(claimScenarios).size !== claimScenarios.length ||
      claimScenarios.length !== scriptScenarios.length ||
      claimScenarios.some((scenario) => !scriptScenarios.includes(scenario))) {
    throw bundleError("agent_bundle_binding_invalid");
  }
  return {
    authorization,
    claims,
    started,
    ended,
    stepsByScenario,
  };
}

function validateRow(row, { authorization, claims, stepsByScenario }) {
  if (!exactKeys(row, [
    "scenario",
    "party_shape",
    "result",
    "observations",
  ])) {
    throw bundleError("agent_bundle_row_invalid");
  }
  const scenarioSteps = stepsByScenario.get(row.scenario);
  if (!SCENARIO.test(row.scenario) ||
      row.party_shape !== claims.party_shape ||
      !claims.scenarios.includes(row.scenario) ||
      !scenarioSteps ||
      !Array.isArray(row.observations) ||
      row.observations.length !== scenarioSteps.length ||
      !exactKeys(row.result, [
        "cell",
        "scenario",
        "party_shape",
        "seed_identity",
        "client",
        "external_network_proof",
        "assertions",
      ]) ||
      row.result.cell !== claims.cell ||
      row.result.scenario !== row.scenario ||
      row.result.party_shape !== row.party_shape ||
      !exactKeys(row.result.seed_identity, ["fixture_id", "sha256"]) ||
      row.result.seed_identity.fixture_id !== claims.seed_identity?.fixture_id ||
      row.result.seed_identity.sha256 !== claims.seed_identity?.sha256 ||
      canonicalize(row.result.client) !== canonicalize(claims.client) ||
      !Array.isArray(row.result.assertions)) {
    throw bundleError("agent_bundle_row_invalid");
  }
  const collect = authorization.script.steps.filter((step) =>
    step.type === "collect" &&
    step.params?.scenario_id === row.scenario);
  if (collect.length !== 1 ||
      !Array.isArray(collect[0].params.assertion_ids) ||
      row.result.assertions.length !== collect[0].params.assertion_ids.length) {
    throw bundleError("agent_bundle_assertions_invalid");
  }
  const ids = new Set();
  for (let index = 0; index < row.result.assertions.length; index += 1) {
    const assertion = row.result.assertions[index];
    if (!exactKeys(assertion, ["id", "expected", "observed", "verdict"]) ||
        assertion.id !== collect[0].params.assertion_ids[index] ||
        typeof assertion.expected !== "string" ||
        typeof assertion.observed !== "string" ||
        !["ok", "fail", "blocked"].includes(assertion.verdict) ||
        ids.has(assertion.id)) {
      throw bundleError("agent_bundle_assertions_invalid");
    }
    ids.add(assertion.id);
  }
  for (let index = 0; index < scenarioSteps.length; index += 1) {
    const step = scenarioSteps[index];
    const observation = row.observations[index];
    if (!exactKeys(observation, ["step_id", "type", "result"]) ||
        observation.step_id !== step.step_id ||
        observation.type !== step.type ||
        !validateStepOutput(observation.type, observation.result) ||
        (step.type === "await_condition" &&
         observation.result.condition !== step.params.condition) ||
        (step.type === "collect" &&
         observation.result.scenario_id !== row.scenario)) {
      throw bundleError("agent_bundle_observations_invalid");
    }
  }
  safeJson(row.result);
  safeJson(row.observations);
}

function writeSums(root, platform, fsModule, pathModule) {
  const files = [];
  const visit = (directory) => {
    for (const entry of fsModule.readdirSync(directory, { withFileTypes: true })) {
      const fullPath = pathModule.join(directory, entry.name);
      const stat = fsModule.lstatSync(fullPath);
      if (stat.isSymbolicLink()) {
        throw bundleError("agent_bundle_path_unsafe");
      }
      if (stat.isDirectory()) {
        visit(fullPath);
      } else if (stat.isFile()) {
        const relativePath = pathModule.relative(root, fullPath).split("\\").join("/");
        if (relativePath !== "SHA256SUMS" &&
            !/^[A-Za-z0-9._/-]+$/.test(relativePath)) {
          throw bundleError("agent_bundle_filename_invalid");
        }
        files.push([relativePath, fullPath]);
      } else {
        throw bundleError("agent_bundle_path_unsafe");
      }
    }
  };
  visit(root);
  files.sort(([left], [right]) => left < right ? -1 : left > right ? 1 : 0);
  const content = `${files.map(([relativePath, path]) =>
    `${digest(fsModule.readFileSync(path))}  ${relativePath}`).join("\n")}\n`;
  const bytes = Buffer.from(content, "ascii");
  let descriptor;
  try {
    descriptor = fsModule.openSync(pathModule.join(root, "SHA256SUMS"), OPEN_CREATE, FILE_MODE);
    fsModule.writeFileSync(descriptor, bytes);
    fsModule.closeSync(descriptor);
    descriptor = undefined;
    assertMode(pathModule.join(root, "SHA256SUMS"), "file", platform, fsModule);
  } catch {
    if (descriptor !== undefined) {
      try {
        fsModule.closeSync(descriptor);
      } catch {
        // A bounded failure is returned below.
      }
    }
    throw bundleError("agent_bundle_checksum_failed");
  }
  return bytes;
}

/**
 * Node-only writer for the existing remote-client bundle layout. The primary
 * still performs the authoritative N3 checksum and leak verification.
 *
 * @param {{segments:object[],outputDirectory:string}} input
 * @returns {object}
 */
export async function writeOperatorClientBundleNode({
  segments,
  outputDirectory,
  privateAcl,
  platform = process.platform,
  fsModule = nativeFsSync,
  pathModule,
} = {}) {
  if (!Array.isArray(segments) ||
      segments.length !== 1 ||
      typeof outputDirectory !== "string" ||
      outputDirectory.length === 0 ||
      (platform !== "win32" && !fsConstants.O_NOFOLLOW) ||
      !fsConstants.O_EXCL) {
    throw bundleError("agent_bundle_input_invalid");
  }
  const normalized = segments.map(validateSegment);
  const { authorization, claims, started, ended } = normalized[0];
  if (platform === "win32" &&
      (!privateAcl ||
       typeof privateAcl.checkParent !== "function" ||
       typeof privateAcl.protectDirectory !== "function" ||
       typeof privateAcl.verifyDirectory !== "function" ||
       typeof privateAcl.verifyTree !== "function")) {
    throw bundleError("windows_private_bundle_unavailable");
  }
  const paths = pathModule ?? (platform === "win32" ? win32Path : nodePath);
  const outputPath = platform === "win32"
    ? validateWindowsPrivatePath(outputDirectory)
    : paths.resolve(outputDirectory);
  if (paths.basename(outputPath) === "" ||
      paths.basename(outputPath) === "." ||
      paths.basename(outputPath) === "..") {
    throw bundleError("agent_bundle_path_invalid");
  }
  let rootCreated = false;
  try {
    if (platform === "win32") {
      await privateAcl.checkParent(paths.dirname(outputPath));
      const siblings = fsModule.readdirSync(paths.dirname(outputPath));
      const foldedLeaf = paths.basename(outputPath).toLowerCase();
      if (siblings.some((name) => name.toLowerCase() === foldedLeaf)) {
        throw bundleError("windows_private_bundle_unavailable");
      }
    }
    fsModule.mkdirSync(outputPath, { mode: DIRECTORY_MODE });
    rootCreated = true;
    assertMode(outputPath, "directory", platform, fsModule);
    if (platform === "win32") {
      await privateAcl.protectDirectory(outputPath);
      await privateAcl.verifyDirectory(outputPath);
    }
    const rows = segments[0].rows;
    if (rows.length !== normalized[0].stepsByScenario.size) {
      throw bundleError("agent_bundle_row_invalid");
    }
    const seen = new Set();
    for (const row of rows) {
      validateRow(row, normalized[0]);
      const key = `${row.scenario.toLowerCase()}\0${row.party_shape.toLowerCase()}`;
      if (seen.has(key)) throw bundleError("agent_bundle_row_duplicate");
      seen.add(key);
    }
    const orderedRows = [...rows].sort((left, right) =>
      left.scenario < right.scenario
        ? -1
        : left.scenario > right.scenario
          ? 1
          : left.party_shape < right.party_shape
            ? -1
            : left.party_shape > right.party_shape
              ? 1
              : 0);
    writeNewFile(paths.join(outputPath, "client.json"), {
      run_id: claims.run_id,
      source_sha: claims.source_sha,
      manifest_sha256: claims.manifest_sha256,
      booking_digest: claims.booking_digest,
      preflight_digest: claims.preflight_digest,
      cell: {
        host: claims.cell.split("__")[0],
        client: claims.cell.split("__")[1],
      },
      attempted: orderedRows.map((row) => ({
        scenario: row.scenario,
        party_shape: row.party_shape,
      })),
      client: claims.client,
      started_utc: new Date(started).toISOString().replace(".000Z", "Z"),
      ended_utc: new Date(ended).toISOString().replace(".000Z", "Z"),
      operator_label: claims.operator_label,
    }, platform, fsModule);
    for (const row of orderedRows) {
      writeJson(outputPath, [
        "results",
        row.scenario,
        row.party_shape,
        "result.json",
      ], row.result, platform, fsModule, paths);
      writeJson(outputPath, [
        "artifacts",
        row.scenario,
        row.party_shape,
        "step-observations.json",
      ], {
        schema_id: "neq.n4.step-observations.v1",
        cell: claims.cell,
        scenario: row.scenario,
        party_shape: row.party_shape,
        observations: row.observations,
      }, platform, fsModule, paths);
      writeJson(outputPath, [
        "artifacts",
        row.scenario,
        row.party_shape,
        "agent-binding.json",
      ], bindingFor(authorization, claims, row.scenario), platform, fsModule, paths);
    }
    const sums = writeSums(outputPath, platform, fsModule, paths);
    if (platform === "win32") {
      await privateAcl.verifyDirectory(outputPath);
      await privateAcl.verifyTree(outputPath);
    }
    return Object.freeze({
      status: "READY_FOR_PRIMARY_REVIEW",
      bundle_path: outputPath,
      bundle_sha256: digest(sums),
      row_count: orderedRows.length,
    });
  } catch (error) {
    if (rootCreated && platform !== "win32") {
      try {
        fsModule.rmSync(outputPath, { recursive: true, force: true });
      } catch {
        // The sanitized failure below is the only public result.
      }
    }
    if (error?.code?.startsWith("agent_bundle_")) throw error;
    if (platform === "win32") {
      throw bundleError("windows_private_bundle_unavailable");
    }
    throw bundleError("agent_bundle_write_failed");
  }
}

export const NODE_BUNDLE_POLICY = Object.freeze({
  rootDirectoryMode: DIRECTORY_MODE,
  fileMode: FILE_MODE,
  layout: Object.freeze([
    "client.json",
    "results/<scenario>/<party_shape>/result.json",
    "artifacts/<scenario>/<party_shape>/step-observations.json",
    "artifacts/<scenario>/<party_shape>/agent-binding.json",
    "SHA256SUMS",
  ]),
});
