// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  createHash,
  randomBytes,
} from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  constants,
  closeSync,
  fstatSync,
  openSync,
  lstatSync,
  linkSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  rmSync,
  unlinkSync,
  writeFileSync,
} from "node:fs";
import {
  dirname,
  isAbsolute,
  join,
  relative,
  resolve,
  sep,
} from "node:path";
import { fileURLToPath } from "node:url";
import {
  isPreflightReport,
  isProviderLedger,
  isRowIdentity,
  isRunPartRecord,
  isRunRecord,
  isScenarioResult,
  isRunPartTeardownRecord,
  isTeardownRecord,
  N4RunError,
} from "./contracts.mjs";
import { parsePrerequisiteJson } from "./prerequisites.mjs";

const MAX_JSON_BYTES = 8 * 1024 * 1024;
const SINK_INTERNALS = new WeakMap();
const SECRET_KEY_PATTERN =
  /(?:^|_)(?:access_token|authorization|cookie|credential|invitation|password|raw_pid|refresh_token|request_id|secret|session_epoch(?!_changed)|session_id)(?:_|$)/i;
const REPOSITORY_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../..",
);

function isPlainRecord(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const prototype = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}

function assertEvidenceValue(value, sensitiveValues, seen = new Set()) {
  if (value === null || typeof value === "boolean") return;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new N4RunError("evidence_write_failed");
    return;
  }
  if (typeof value === "string") {
    if (!/^[\x20-\x7e]*$/.test(value)) {
      throw new N4RunError("evidence_non_ascii");
    }
    if (sensitiveValues.some((sensitive) => value.includes(sensitive))) {
      throw new N4RunError("evidence_secret_field");
    }
    return;
  }
  if (typeof value !== "object" || seen.has(value)) {
    throw new N4RunError("evidence_write_failed");
  }
  if (!Array.isArray(value) && !isPlainRecord(value)) {
    throw new N4RunError("evidence_write_failed");
  }
  seen.add(value);
  const keys = Reflect.ownKeys(value);
  if (keys.some((key) => typeof key !== "string")) {
    throw new N4RunError("evidence_write_failed");
  }
  for (const key of keys) {
    if (!/^[\x20-\x7e]+$/.test(key)) {
      throw new N4RunError("evidence_non_ascii");
    }
    if (SECRET_KEY_PATTERN.test(key)) {
      throw new N4RunError("evidence_secret_field");
    }
    const descriptor = Object.getOwnPropertyDescriptor(value, key);
    if (!descriptor || !Object.hasOwn(descriptor, "value")) {
      throw new N4RunError("evidence_write_failed");
    }
    assertEvidenceValue(descriptor.value, sensitiveValues, seen);
  }
  seen.delete(value);
}

function serializeJson(value, sensitiveValues) {
  assertEvidenceValue(value, sensitiveValues);
  let text;
  try {
    text = `${JSON.stringify(value, null, 2)}\n`;
  } catch {
    throw new N4RunError("evidence_write_failed");
  }
  if (!/^[\x00-\x7e]*$/.test(text)) {
    throw new N4RunError("evidence_non_ascii");
  }
  const bytes = Buffer.from(text, "ascii");
  if (bytes.byteLength > MAX_JSON_BYTES) {
    throw new N4RunError("evidence_write_failed");
  }
  return bytes;
}

function assertSafeDirectory(path) {
  let metadata;
  try {
    metadata = lstatSync(path);
  } catch {
    throw new N4RunError("evidence_root_invalid");
  }
  if (!metadata.isDirectory() || metadata.isSymbolicLink()) {
    throw new N4RunError("evidence_root_invalid");
  }
}

function listDirectory(path) {
  try {
    return readdirSync(path).sort();
  } catch {
    throw new N4RunError("evidence_root_invalid");
  }
}

function readExistingJson(path, reason) {
  let descriptor;
  try {
    const before = lstatSync(path);
    if (before.isSymbolicLink() || !before.isFile() ||
        before.size === 0 || before.size > MAX_JSON_BYTES) {
      throw new Error("unsafe_file");
    }
    descriptor = openSync(
      path,
      constants.O_RDONLY |
        constants.O_NONBLOCK |
        (constants.O_NOFOLLOW ?? 0),
    );
    const opened = fstatSync(descriptor);
    if (!opened.isFile() ||
        opened.size !== before.size ||
        opened.dev !== before.dev ||
        opened.ino !== before.ino) {
      throw new Error("changed_file");
    }
    const bytes = readFileSync(descriptor);
    const after = fstatSync(descriptor);
    const current = lstatSync(path);
    if (bytes.byteLength !== opened.size ||
        after.size !== opened.size ||
        after.dev !== opened.dev ||
        after.ino !== opened.ino ||
        current.dev !== opened.dev ||
        current.ino !== opened.ino ||
        current.isSymbolicLink() ||
        !current.isFile()) {
      throw new Error("changed_file");
    }
    return { bytes, value: parsePrerequisiteJson(bytes, reason, MAX_JSON_BYTES) };
  } catch (error) {
    if (error instanceof N4RunError) throw error;
    throw new N4RunError(reason);
  } finally {
    if (descriptor !== undefined) closeSync(descriptor);
  }
}

function requireDirectory(path) {
  try {
    const metadata = lstatSync(path);
    if (metadata.isSymbolicLink() || !metadata.isDirectory()) {
      throw new Error("unsafe_directory");
    }
  } catch {
    throw new N4RunError("evidence_root_invalid");
  }
}

function rowKey(identity) {
  return [
    identity.host,
    identity.client,
    identity.scenario,
    identity.partyShape,
  ].join("/");
}

function inspectExistingRows(root, rowIdentities, rows) {
  const cellsRoot = join(root, "cells");
  try {
    lstatSync(cellsRoot);
  } catch (error) {
    if (error?.code === "ENOENT") return;
    throw new N4RunError("evidence_root_invalid");
  }
  requireDirectory(cellsRoot);
  for (const cellId of listDirectory(cellsRoot)) {
    if (!/^[a-z0-9-]+__[a-z0-9-]+$/.test(cellId)) {
      throw new N4RunError("evidence_path_invalid");
    }
    const cellRoot = join(cellsRoot, cellId);
    requireDirectory(cellRoot);
    const [host, client, extra] = cellId.split("__");
    if (extra !== undefined) throw new N4RunError("evidence_path_invalid");
    for (const scenario of listDirectory(cellRoot)) {
      if (!/^S[1-8]$/.test(scenario)) {
        throw new N4RunError("evidence_path_invalid");
      }
      const scenarioRoot = join(cellRoot, scenario);
      requireDirectory(scenarioRoot);
      for (const partyShape of listDirectory(scenarioRoot)) {
        if (partyShape !== "1pc" && partyShape !== "4pc") {
          throw new N4RunError("evidence_path_invalid");
        }
        const rowRoot = join(scenarioRoot, partyShape);
        requireDirectory(rowRoot);
        if (listDirectory(rowRoot).join("\0") !== "result.json") {
          throw new N4RunError("evidence_root_invalid");
        }
        const { value } = readExistingJson(
          join(rowRoot, "result.json"),
          "result_schema_invalid",
        );
        const identity = { host, client, scenario, partyShape };
        if (!isRowIdentity(identity) ||
            !isScenarioResult(value) ||
            value.cell !== cellId ||
            value.scenario !== scenario ||
            value.party_shape !== partyShape) {
          throw new N4RunError("result_schema_invalid");
        }
        const key = rowKey(identity);
        if (rowIdentities.has(key)) {
          throw new N4RunError("duplicate_result_row");
        }
        rowIdentities.add(key);
        rows.push({ identity, value });
      }
    }
  }
}

function inspectExistingRunParts(root, runPartIds, expected, parts, options = {}) {
  const partsRoot = join(root, "run-parts");
  try {
    lstatSync(partsRoot);
  } catch (error) {
    if (error?.code === "ENOENT") return;
    throw new N4RunError("evidence_root_invalid");
  }
  requireDirectory(partsRoot);
  for (const partId of listDirectory(partsRoot)) {
    const pathParts = partId.split("__");
    if (pathParts.length !== 3 ||
        !/^[a-z0-9-]+$/.test(pathParts[0]) ||
        !/^[a-z0-9-]+$/.test(pathParts[1]) ||
        !/^S[1-8]$/.test(pathParts[2])) {
      throw new N4RunError("evidence_path_invalid");
    }
    if (runPartIds.has(partId)) {
      throw new N4RunError(
        options.finalize ? "finalize_duplicate_part" : "duplicate_run_part",
      );
    }
    runPartIds.add(partId);
    const partRoot = join(partsRoot, partId);
    requireDirectory(partRoot);
    if (listDirectory(partRoot).join("\0") !== [
      "part.json",
      "provider-attempts.json",
      "teardown.json",
    ].join("\0")) {
      throw new N4RunError("evidence_root_invalid");
    }
    const part = readExistingJson(
      join(partRoot, "part.json"),
      "run_schema_invalid",
    ).value;
    const teardown = readExistingJson(
      join(partRoot, "teardown.json"),
      "teardown_schema_invalid",
    ).value;
    const attempts = readExistingJson(
      join(partRoot, "provider-attempts.json"),
      "provider_ledger_invalid",
    ).value;
    const [host, client, scenario] = pathParts;
    const identity = isRunPartRecord(part)
      ? `${part.cell}__${part.scenario}`
      : null;
    if (identity !== null && parts.some((entry) => entry.identity === identity)) {
      throw new N4RunError(
        options.finalize ? "finalize_duplicate_part" : "duplicate_run_part",
      );
    }
    if (!isRunPartRecord(part)) {
      throw new N4RunError("evidence_root_invalid");
    }
    if (part.run_id !== expected.runId ||
        part.source_sha !== expected.sourceSha ||
        part.manifest_sha256 !== expected.manifestDigest ||
        part.booking_digest !== expected.bookingDigest ||
        part.preflight_digest !== expected.preflightDigest ||
        part.host !== host ||
        part.cell !== `${host}__${client}` ||
        part.scenario !== scenario) {
      throw new N4RunError(
        options.finalize ? "finalize_identity_drift" : "evidence_root_invalid",
      );
    }
    if (!isRunPartTeardownRecord(teardown)) {
      throw new N4RunError("teardown_schema_invalid");
    }
    if (!isProviderLedger(attempts)) {
      throw new N4RunError("provider_ledger_invalid");
    }
    parts.push({
      identity,
      part,
      teardown,
      attempts: attempts.attempts,
    });
  }
}

/**
 * Validate the resumable evidence layout without creating or modifying files.
 *
 * @param {{root: string, expected: object, preflightReportSha256?: string}} options
 */
export function inspectResumeEvidenceRoot(options) {
  if (!isPlainRecord(options) ||
      typeof options.root !== "string" ||
      !isAbsolute(options.root) ||
      !isPlainRecord(options.expected)) {
    throw new N4RunError("evidence_root_invalid");
  }
  const root = resolve(options.root);
  assertSafeDirectory(root);
  const entries = listDirectory(root);
  if (entries.includes("SHA256SUMS")) {
    throw new N4RunError("bundle_already_sealed");
  }
  if (options.finalize === true &&
      entries.some((entry) =>
        ["run.json", "teardown.json", "provider"].includes(entry)
      )) {
    throw new N4RunError("finalize_already_written");
  }
  if (entries.some((entry) =>
    !["preflight", "cells", "run-parts"].includes(entry)
  )) {
    throw new N4RunError("evidence_root_invalid");
  }
  if (!entries.includes("preflight")) {
    throw new N4RunError("preflight_report_missing");
  }
  const preflightRoot = join(root, "preflight");
  requireDirectory(preflightRoot);
  if (listDirectory(preflightRoot).join("\0") !==
      "n4-preflight-report.json") {
    throw new N4RunError("preflight_report_invalid");
  }
  const preflightPath = join(preflightRoot, "n4-preflight-report.json");
  const preflight = readExistingJson(preflightPath, "preflight_report_invalid");
  const report = preflight.value;
  const expected = options.expected;
  if (!isPreflightReport(report) ||
      report.run_id !== expected.runId ||
      report.manifest_sha256 !== expected.manifestDigest ||
      report.booking_digest !== expected.bookingDigest ||
      report.preflight_digest !== expected.preflightDigest ||
      report.source_identity.git_sha !== expected.sourceSha ||
      report.source_identity.git_worktree_clean !== true ||
      report.source_identity.git_worktree_state !== "clean") {
    throw new N4RunError("preflight_report_invalid");
  }
  const preflightReportSha256 = createHash("sha256")
    .update(preflight.bytes)
    .digest("hex");
  if (options.preflightReportSha256 !== undefined &&
      options.preflightReportSha256 !== preflightReportSha256) {
    throw new N4RunError("preflight_report_changed");
  }
  const rowIdentities = new Set();
  const runPartIds = new Set();
  const rows = [];
  const parts = [];
  inspectExistingRows(root, rowIdentities, rows);
  inspectExistingRunParts(root, runPartIds, expected, parts, {
    finalize: options.finalize === true,
  });
  return Object.freeze({
    preflightPath,
    preflightReportSha256,
    rowIdentities,
    runPartIds,
    rows: Object.freeze(rows),
    parts: Object.freeze(parts),
  });
}

function ensureDirectory(root, components) {
  let current = root;
  for (const component of components) {
    current = join(current, component);
    try {
      assertSafeDirectory(current);
    } catch (error) {
      if (!(error instanceof N4RunError)) throw error;
      try {
        mkdirSync(current, { mode: 0o700 });
      } catch (mkdirError) {
        if (mkdirError?.code !== "EEXIST") {
          throw new N4RunError("evidence_write_failed");
        }
      }
      assertSafeDirectory(current);
    }
  }
  return current;
}

function writeImmutableFile(root, relativePath, bytes) {
  if (typeof relativePath !== "string" ||
      relativePath.length === 0 ||
      relativePath.includes("\\") ||
      relativePath.startsWith("/") ||
      relativePath.split("/").some((part) =>
        part === "" || part === "." || part === ".." ||
        !/^[\x20-\x7e]+$/.test(part)
      )) {
    throw new N4RunError("evidence_path_invalid");
  }
  const components = relativePath.split("/");
  const fileName = components.pop();
  const parent = ensureDirectory(root, components);
  const destination = join(parent, fileName);
  try {
    lstatSync(destination);
    throw new N4RunError("evidence_file_exists");
  } catch (error) {
    if (error instanceof N4RunError) throw error;
    if (error?.code !== "ENOENT") {
      throw new N4RunError("evidence_write_failed");
    }
  }

  const pending = join(
    parent,
    `.pending-${randomBytes(16).toString("hex")}`,
  );
  try {
    writeFileSync(pending, bytes, { flag: "wx", mode: 0o600 });
    linkSync(pending, destination);
    unlinkSync(pending);
  } catch (error) {
    try {
      unlinkSync(pending);
    } catch {
      // A missing pending file is already cleaned up.
    }
    if (error?.code === "EEXIST") {
      throw new N4RunError("evidence_file_exists");
    }
    throw new N4RunError("evidence_write_failed");
  }
  return destination;
}

function listRegularFiles(root) {
  const files = [];
  const visit = (directory) => {
    let names;
    try {
      names = readdirSync(directory).sort();
    } catch {
      throw new N4RunError("evidence_seal_failed");
    }
    for (const name of names) {
      if (!/^[\x20-\x7e]+$/.test(name) || name.includes("/") ||
          name.includes("\\")) {
        throw new N4RunError("evidence_path_invalid");
      }
      const absolute = join(directory, name);
      let metadata;
      try {
        metadata = lstatSync(absolute);
      } catch {
        throw new N4RunError("evidence_seal_failed");
      }
      if (metadata.isSymbolicLink()) {
        throw new N4RunError("evidence_path_invalid");
      }
      if (metadata.isDirectory()) {
        visit(absolute);
      } else if (metadata.isFile()) {
        const rel = relative(root, absolute).split(sep).join("/");
        if (!/^[\x20-\x7e]+$/.test(rel)) {
          throw new N4RunError("evidence_non_ascii");
        }
        files.push({ absolute, relative: rel });
      } else {
        throw new N4RunError("evidence_path_invalid");
      }
    }
  };
  visit(root);
  return files.sort((left, right) =>
    left.relative < right.relative ? -1 : left.relative > right.relative ? 1 : 0
  );
}

function writeChecksums(root, pythonPath) {
  const files = listRegularFiles(root);
  if (files.some((file) => file.relative === "SHA256SUMS")) {
    throw new N4RunError("evidence_file_exists");
  }
  const environment = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
  };
  for (const key of ["HOME", "TMPDIR"]) {
    if (process.env[key] !== undefined) environment[key] = process.env[key];
  }
  let result;
  try {
    result = spawnSync(
      pythonPath,
      ["-m", "scripts.n4_gate.client_bundle", "seal", root],
      {
        cwd: REPOSITORY_ROOT,
        env: environment,
        encoding: "utf8",
        timeout: 30_000,
        maxBuffer: 32_768,
      },
    );
  } catch (error) {
    if (error?.code === "ENOENT") {
      throw new N4RunError("python_unavailable");
    }
    throw new N4RunError("evidence_seal_failed");
  }
  if (result.error?.code === "ENOENT") {
    throw new N4RunError("python_unavailable");
  }
  if (result.error || result.status !== 0 ||
      result.stdout.trim() !== "READY_FOR_PRIMARY_REVIEW") {
    throw new N4RunError("evidence_seal_failed");
  }

  const sumsPath = join(root, "SHA256SUMS");
  let metadata;
  let sums;
  try {
    metadata = lstatSync(sumsPath);
    if (!metadata.isFile() || metadata.isSymbolicLink()) {
      throw new N4RunError("evidence_seal_failed");
    }
    sums = readFileSync(sumsPath);
  } catch (error) {
    if (error instanceof N4RunError) throw error;
    throw new N4RunError("evidence_seal_failed");
  }
  if (sums.length === 0 || !/^[\x00-\x7e]+$/.test(sums.toString("ascii")) ||
      !sums.toString("ascii").endsWith("\n")) {
    throw new N4RunError("evidence_seal_failed");
  }
  return {
    fileCount: files.length,
  };
}

/**
 * Create an immutable N4 collector-layout evidence sink.
 *
 * The default mode requires an empty, non-symlink root. Resume mode accepts
 * only the matching preflight report and validated collector rows/run parts.
 * Resume sinks cannot write finalize-level records or seal the shared bundle.
 *
 * @param {{
 *   root: string,
 *   pythonPath: string,
 *   mode?: "fresh"|"resume",
 *   expected?: object,
 *   preflightReportSha256?: string,
 *   sensitiveValues?: string[]
 * }} options
 */
export function createEvidenceSink(options) {
  if (!isPlainRecord(options) ||
      typeof options.root !== "string" ||
      !isAbsolute(options.root) ||
      options.root.split(/[\\/]/).includes("..")) {
    if (typeof options?.root === "string" &&
        options.root.split(/[\\/]/).includes("..")) {
      throw new N4RunError("evidence_path_invalid");
    }
    throw new N4RunError("evidence_root_invalid");
  }
  if (typeof options.pythonPath !== "string" ||
      !isAbsolute(options.pythonPath)) {
    throw new N4RunError("python_unavailable");
  }
  const pythonPath = options.pythonPath;
  const root = resolve(options.root);
  assertSafeDirectory(root);
  const mode = options.mode ?? "fresh";
  if (mode !== "fresh" && mode !== "resume" && mode !== "finalize") {
    throw new N4RunError("evidence_root_invalid");
  }
  const resumeState = mode === "resume" || mode === "finalize"
    ? inspectResumeEvidenceRoot({
      root,
      expected: options.expected,
      preflightReportSha256: options.preflightReportSha256,
      finalize: mode === "finalize",
    })
    : null;
  if (mode === "fresh" && listDirectory(root).length !== 0) {
    throw new N4RunError("evidence_root_invalid");
  }

  let sensitiveValues = options.sensitiveValues ?? [];
  if (!Array.isArray(sensitiveValues) ||
      sensitiveValues.some((value) =>
        typeof value !== "string" || value.length === 0 ||
        !/^[\x20-\x7e]+$/.test(value)
      )) {
    throw new N4RunError("evidence_secret_field");
  }

  let sealed = false;
  const writtenRows = new Set();
  const existingRows = resumeState?.rowIdentities ?? new Set();
  const existingRunParts = resumeState?.runPartIds ?? new Set();
  const assertWritable = () => {
    if (sealed) throw new N4RunError("evidence_seal_failed");
  };
  const assertFinalizeMode = () => {
    if (mode === "resume") throw new N4RunError("evidence_write_failed");
  };
  const assertPreflightUnchanged = () => {
    if ((mode !== "resume" && mode !== "finalize") ||
        resumeState === null) {
      throw new N4RunError("evidence_root_invalid");
    }
    const current = readExistingJson(
      resumeState.preflightPath,
      "preflight_report_changed",
    );
    const currentSha256 = createHash("sha256")
      .update(current.bytes)
      .digest("hex");
    if (currentSha256 !== resumeState.preflightReportSha256) {
      throw new N4RunError("preflight_report_changed");
    }
    return true;
  };
  const writeJson = (relativePath, value, isValid, errorCode) => {
    assertWritable();
    if (!isValid(value)) throw new N4RunError(errorCode);
    const bytes = serializeJson(value, sensitiveValues);
    writeImmutableFile(root, relativePath, bytes);
    return Object.freeze({ written: true, path: relativePath });
  };
  const writePartJson = (partId, fileName, value, isValid, errorCode) => {
    assertWritable();
    if (!isValid(value)) throw new N4RunError(errorCode);
    const bytes = serializeJson(value, sensitiveValues);
    writeImmutableFile(root, `run-parts/${partId}/${fileName}`, bytes);
    return Object.freeze({
      written: true,
      path: `run-parts/${partId}/${fileName}`,
    });
  };
  const writeRunPart = (partRecord, teardownRecord, attempts) => {
    assertWritable();
    if (!isRunPartRecord(partRecord) ||
        !isRunPartTeardownRecord(teardownRecord) ||
        !isProviderLedger({ attempts })) {
      throw new N4RunError("evidence_write_failed");
    }
    const partId = `${partRecord.cell}__${partRecord.scenario}`;
    if (existingRunParts.has(partId)) {
      throw new N4RunError("duplicate_run_part");
    }
    try {
      lstatSync(join(root, "run-parts", partId));
      throw new N4RunError("duplicate_run_part");
    } catch (error) {
      if (error instanceof N4RunError) throw error;
      if (error?.code !== "ENOENT") {
        throw new N4RunError("evidence_write_failed");
      }
    }
    const partRoot = ensureDirectory(root, ["run-parts", partId]);
    try {
      const result = [
        writePartJson(partId, "part.json", partRecord, isRunPartRecord, "run_schema_invalid"),
        writePartJson(partId, "teardown.json", teardownRecord, isRunPartTeardownRecord, "teardown_schema_invalid"),
        writePartJson(partId, "provider-attempts.json", { attempts }, isProviderLedger, "provider_ledger_invalid"),
      ];
      assertPreflightUnchanged();
      existingRunParts.add(partId);
      return Object.freeze({
        written: true,
        paths: Object.freeze(result.map(({ path }) => path)),
      });
    } catch (error) {
      rmSync(partRoot, { recursive: true, force: true });
      throw error;
    }
  };

  const sink = Object.freeze({
    writePreflight(report) {
      assertFinalizeMode();
      return writeJson(
        "preflight/n4-preflight-report.json",
        report,
        isPreflightReport,
        "preflight_schema_invalid",
      );
    },
    writeResult(identity, result) {
      assertWritable();
      if (!isRowIdentity(identity)) {
        throw new N4RunError("result_schema_invalid");
      }
      assertEvidenceValue({ identity, result }, sensitiveValues);
      if (!isScenarioResult(result) ||
          result.cell !== `${identity.host}__${identity.client}` ||
          result.scenario !== identity.scenario ||
          result.party_shape !== identity.partyShape) {
        throw new N4RunError("result_schema_invalid");
      }
      const rowKey = [
        identity.host,
        identity.client,
        identity.scenario,
        identity.partyShape,
      ].join("/");
      if (writtenRows.has(rowKey) || existingRows.has(rowKey)) {
        throw new N4RunError("duplicate_result_row");
      }
      const written = writeJson(
        `cells/${identity.host}__${identity.client}/${identity.scenario}/${identity.partyShape}/result.json`,
        result,
        isScenarioResult,
        "result_schema_invalid",
      );
      writtenRows.add(rowKey);
      existingRows.add(rowKey);
      return written;
    },
    writeProviderLedger(attempts) {
      assertFinalizeMode();
      return writeJson(
        "provider/ledger.json",
        { attempts },
        isProviderLedger,
        "provider_ledger_invalid",
      );
    },
    writeRun(runRecord) {
      assertFinalizeMode();
      return writeJson("run.json", runRecord, isRunRecord, "run_schema_invalid");
    },
    writeTeardown(teardownRecord) {
      assertFinalizeMode();
      return writeJson(
        "teardown.json",
        teardownRecord,
        isTeardownRecord,
        "teardown_schema_invalid",
      );
    },
    seal() {
      assertWritable();
      assertFinalizeMode();
      sealed = true;
      const result = writeChecksums(root, pythonPath);
      return Object.freeze({ sealed: true, ...result });
    },
  });
  SINK_INTERNALS.set(sink, { writeRunPart, assertPreflightUnchanged });
  return sink;
}

export function writeEvidenceRunPart(sink, partRecord, teardownRecord, attempts) {
  const internal = SINK_INTERNALS.get(sink);
  if (!internal) throw new N4RunError("evidence_write_failed");
  return internal.writeRunPart(partRecord, teardownRecord, attempts);
}

export function assertEvidencePreflightUnchanged(sink) {
  const internal = SINK_INTERNALS.get(sink);
  if (!internal) throw new N4RunError("evidence_root_invalid");
  return internal.assertPreflightUnchanged();
}
