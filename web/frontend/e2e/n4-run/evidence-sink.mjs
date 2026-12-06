// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  randomBytes,
} from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  lstatSync,
  linkSync,
  mkdirSync,
  readdirSync,
  readFileSync,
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
  isRunRecord,
  isScenarioResult,
  isTeardownRecord,
  N4RunError,
} from "./contracts.mjs";

const MAX_JSON_BYTES = 8 * 1024 * 1024;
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
 * The supplied root must already exist as an empty, non-symlink directory.
 * `pythonPath` is required: sealing delegates to the existing N4/N3 evidence
 * helper through `scripts.n4_gate.client_bundle seal`.
 * `sensitiveValues` can include the run's one-time credential and invitation;
 * they are checked in every serialized value but never retained by the sink.
 *
 * @param {{root: string, pythonPath: string, sensitiveValues?: string[]}} options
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
  let rootEntries;
  try {
    rootEntries = readdirSync(root);
  } catch {
    throw new N4RunError("evidence_root_invalid");
  }
  if (rootEntries.length !== 0) {
    throw new N4RunError("evidence_root_invalid");
  }

  const sensitiveValues = options.sensitiveValues ?? [];
  if (!Array.isArray(sensitiveValues) ||
      sensitiveValues.some((value) =>
        typeof value !== "string" || value.length === 0 ||
        !/^[\x20-\x7e]+$/.test(value)
      )) {
    throw new N4RunError("evidence_secret_field");
  }

  let sealed = false;
  const writtenRows = new Set();
  const assertWritable = () => {
    if (sealed) throw new N4RunError("evidence_seal_failed");
  };
  const writeJson = (relativePath, value, isValid, errorCode) => {
    assertWritable();
    if (!isValid(value)) throw new N4RunError(errorCode);
    const bytes = serializeJson(value, sensitiveValues);
    writeImmutableFile(root, relativePath, bytes);
    return Object.freeze({ written: true, path: relativePath });
  };

  return Object.freeze({
    writePreflight(report) {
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
      if (writtenRows.has(rowKey)) {
        throw new N4RunError("duplicate_result_row");
      }
      const written = writeJson(
        `cells/${identity.host}__${identity.client}/${identity.scenario}/${identity.partyShape}/result.json`,
        result,
        isScenarioResult,
        "result_schema_invalid",
      );
      writtenRows.add(rowKey);
      return written;
    },
    writeProviderLedger(attempts) {
      return writeJson(
        "provider/ledger.json",
        { attempts },
        isProviderLedger,
        "provider_ledger_invalid",
      );
    },
    writeRun(runRecord) {
      return writeJson("run.json", runRecord, isRunRecord, "run_schema_invalid");
    },
    writeTeardown(teardownRecord) {
      return writeJson(
        "teardown.json",
        teardownRecord,
        isTeardownRecord,
        "teardown_schema_invalid",
      );
    },
    seal() {
      assertWritable();
      sealed = true;
      const result = writeChecksums(root, pythonPath);
      return Object.freeze({ sealed: true, ...result });
    },
  });
}
