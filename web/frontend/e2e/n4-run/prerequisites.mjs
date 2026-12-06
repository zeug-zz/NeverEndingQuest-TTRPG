// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  closeSync,
  constants,
  fstatSync,
  lstatSync,
  openSync,
  readFileSync,
} from "node:fs";
import {
  dirname,
  isAbsolute,
  relative,
  resolve,
  sep,
} from "node:path";
import { fileURLToPath } from "node:url";
import { N4RunError } from "./contracts.mjs";

const REPOSITORY_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../..",
);
const MAX_RECORD_BYTES = 64 * 1024;
const SHA40 = /^[a-f0-9]{40}$/;
const SHA256 = /^[a-f0-9]{64}$/;
const UTC_SECONDS = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const BOOKING_FIELDS = Object.freeze([
  "schema",
  "booking_id",
  "authorizing_ruling",
  "window_start_utc",
  "window_end_utc",
  "source_sha",
  "manifest_sha256",
  "od6_preflight_report_sha256",
  "approved_cells",
  "lock_token",
  "lock_holder",
]);
const N3_FIELDS = Object.freeze([
  "schema",
  "authored_by",
  "source_sha",
  "judged_at_utc",
  "judging_ruling",
  "live_manifest_id",
  "live_manifest_sha256",
  "od6_preflight_manifest_sha256",
  "macos",
  "linux",
  "packaging_6_1",
  "overall_verdict",
]);
const MACOS_FIELDS = Object.freeze([
  "run_id",
  "verdict_record_sha256",
  "platform",
  "rows_passed",
  "rows_required",
]);
const LINUX_FIELDS = Object.freeze([
  "run_id",
  "evidence_tar_sha256",
  "install_attestation_sha256",
  "platform",
  "rows_passed",
  "rows_required",
]);
const PACKAGING_FIELDS = Object.freeze([
  "macos_install_evidence_sha256",
  "linux_install_evidence_sha256",
]);

export const N3_LIVE_MANIFEST_ID = "n3-live-lifecycle-v6";
export const N3_LIVE_MANIFEST_SHA256 =
  "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9";
export const OD6_PREFLIGHT_MANIFEST_SHA256 =
  "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648";

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function hasExactKeys(value, fields) {
  if (!isRecord(value)) return false;
  const keys = Reflect.ownKeys(value);
  return keys.length === fields.length &&
    keys.every((key) => typeof key === "string") &&
    keys.sort().join("\0") === [...fields].sort().join("\0");
}

function parseJsonWithoutDuplicateKeys(text) {
  let index = 0;
  let depth = 0;

  const skipWhitespace = () => {
    while (index < text.length && /[\x20\x09\x0a\x0d]/.test(text[index])) {
      index += 1;
    }
  };

  const parseString = () => {
    const start = index;
    if (text[index] !== '"') throw new Error("invalid_json");
    index += 1;
    while (index < text.length) {
      const code = text.charCodeAt(index);
      if (code === 0x22) {
        index += 1;
        return JSON.parse(text.slice(start, index));
      }
      if (code < 0x20) throw new Error("invalid_json");
      if (code === 0x5c) {
        index += 1;
        if (index >= text.length) throw new Error("invalid_json");
        if (text[index] === "u") {
          if (!/^[a-fA-F0-9]{4}$/.test(text.slice(index + 1, index + 5))) {
            throw new Error("invalid_json");
          }
          index += 5;
        } else {
          if (!/["\\/bfnrt]/.test(text[index])) throw new Error("invalid_json");
          index += 1;
        }
      } else {
        index += 1;
      }
    }
    throw new Error("invalid_json");
  };

  const parseValue = () => {
    skipWhitespace();
    depth += 1;
    if (depth > 64) throw new Error("invalid_json");
    const token = text[index];
    if (token === "{") {
      index += 1;
      skipWhitespace();
      const names = new Set();
      if (text[index] === "}") {
        index += 1;
        depth -= 1;
        return;
      }
      while (index < text.length) {
        skipWhitespace();
        const name = parseString();
        if (names.has(name)) throw new Error("duplicate_key");
        names.add(name);
        skipWhitespace();
        if (text[index] !== ":") throw new Error("invalid_json");
        index += 1;
        parseValue();
        skipWhitespace();
        if (text[index] === "}") {
          index += 1;
          depth -= 1;
          return;
        }
        if (text[index] !== ",") throw new Error("invalid_json");
        index += 1;
      }
      throw new Error("invalid_json");
    }
    if (token === "[") {
      index += 1;
      skipWhitespace();
      if (text[index] === "]") {
        index += 1;
        depth -= 1;
        return;
      }
      while (index < text.length) {
        parseValue();
        skipWhitespace();
        if (text[index] === "]") {
          index += 1;
          depth -= 1;
          return;
        }
        if (text[index] !== ",") throw new Error("invalid_json");
        index += 1;
      }
      throw new Error("invalid_json");
    }
    if (token === '"') {
      parseString();
      depth -= 1;
      return;
    }
    const start = index;
    while (index < text.length && !/[\x20\x09\x0a\x0d,\]}]/.test(text[index])) {
      index += 1;
    }
    if (start === index) throw new Error("invalid_json");
    JSON.parse(text.slice(start, index));
    depth -= 1;
  };

  parseValue();
  skipWhitespace();
  if (index !== text.length) throw new Error("invalid_json");
  return JSON.parse(text);
}

export function parsePrerequisiteJson(
  rawBytes,
  reason,
  maxBytes = MAX_RECORD_BYTES,
) {
  if (!(rawBytes instanceof Uint8Array) ||
      rawBytes.byteLength === 0 ||
      rawBytes.byteLength > maxBytes ||
      [...rawBytes].some((byte) => byte > 0x7e)) {
    throw new N4RunError(reason);
  }
  try {
    return parseJsonWithoutDuplicateKeys(Buffer.from(rawBytes).toString("ascii"));
  } catch {
    throw new N4RunError(reason);
  }
}

function assertNoSymlinkComponents(path) {
  const absolute = resolve(path);
  const pathRoot = absolute.slice(0, absolute.indexOf(sep) + 1);
  let current = pathRoot;
  for (const component of absolute.slice(pathRoot.length).split(sep)) {
    if (component.length === 0) continue;
    current = resolve(current, component);
    let metadata;
    try {
      metadata = lstatSync(current);
    } catch (error) {
      if (error?.code === "ENOENT") break;
      throw error;
    }
    if (metadata.isSymbolicLink()) throw new Error("symlink_path");
  }
}

export function readPrerequisiteRecord(value, kind, repositoryRoot = REPOSITORY_ROOT) {
  const reason = kind === "booking"
    ? "booking_record_invalid"
    : "n3_pass_record_invalid";
  let descriptor;
  try {
    if (typeof value !== "string" || value.length === 0 ||
        value !== value.trim() || value.includes("\0") || value.includes("\\")) {
      throw new Error("invalid_path");
    }
    const candidate = resolve(isAbsolute(value) ? value : resolve(repositoryRoot, value));
    if (!isAbsolute(value)) {
      const relativePath = relative(resolve(repositoryRoot), candidate);
      if (relativePath === ".." || relativePath.startsWith(`..${sep}`) ||
          isAbsolute(relativePath)) {
        throw new Error("outside_repository");
      }
    }
    assertNoSymlinkComponents(candidate);
    const before = lstatSync(candidate);
    if (before.isSymbolicLink() || !before.isFile() ||
        before.size === 0 || before.size > MAX_RECORD_BYTES) {
      throw new Error("invalid_file");
    }
    descriptor = openSync(
      candidate,
      constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK,
    );
    const opened = fstatSync(descriptor);
    if (!opened.isFile() ||
        opened.size !== before.size ||
        opened.dev !== before.dev ||
        opened.ino !== before.ino ||
        opened.size > MAX_RECORD_BYTES) {
      throw new Error("changed_file");
    }
    const bytes = readFileSync(descriptor);
    const after = fstatSync(descriptor);
    const current = lstatSync(candidate);
    if (bytes.byteLength !== before.size ||
        after.size !== opened.size ||
        after.mtimeMs !== opened.mtimeMs ||
        after.ctimeMs !== opened.ctimeMs ||
        after.dev !== opened.dev ||
        after.ino !== opened.ino ||
        current.dev !== opened.dev ||
        current.ino !== opened.ino ||
        current.isSymbolicLink() ||
        !current.isFile()) {
      throw new Error("changed_file");
    }
    return {
      path: candidate,
      bytes,
      value: parsePrerequisiteJson(bytes, reason),
    };
  } catch {
    throw new N4RunError(reason);
  } finally {
    if (descriptor !== undefined) closeSync(descriptor);
  }
}

function nonPlaceholderText(value, maxLength = 256) {
  if (typeof value !== "string" || value.length === 0 ||
      value.length > maxLength || !/^[\x20-\x7e]+$/.test(value)) {
    return false;
  }
  const normalized = value.toLowerCase();
  return !/^(?:example|placeholder|replace-me|todo|changeme|sample)(?:[-_].*)?$/.test(
    normalized,
  ) && !/^<[^>]+>$/.test(value);
}

export function parseUtcSeconds(value) {
  if (typeof value !== "string" || !UTC_SECONDS.test(value)) return null;
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed) ||
      new Date(parsed).toISOString().replace(".000Z", "Z") !== value) {
    return null;
  }
  return parsed;
}

function isCell(value) {
  return typeof value === "string" &&
    /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9]):[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])$/.test(
      value,
    );
}

function validateBookingShape(record) {
  if (!hasExactKeys(record, BOOKING_FIELDS) ||
      record.schema !== "neq.n4.booking-record.v1" ||
      !nonPlaceholderText(record.booking_id) ||
      !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(record.booking_id) ||
      !nonPlaceholderText(record.authorizing_ruling) ||
      !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$/.test(record.authorizing_ruling) ||
      parseUtcSeconds(record.window_start_utc) === null ||
      parseUtcSeconds(record.window_end_utc) === null ||
      parseUtcSeconds(record.window_start_utc) >= parseUtcSeconds(record.window_end_utc) ||
      !SHA40.test(record.source_sha) ||
      !SHA256.test(record.manifest_sha256) ||
      !SHA256.test(record.od6_preflight_report_sha256) ||
      !Array.isArray(record.approved_cells) ||
      record.approved_cells.length === 0 ||
      record.approved_cells.some((cell) => !isCell(cell)) ||
      new Set(record.approved_cells).size !== record.approved_cells.length ||
      !nonPlaceholderText(record.lock_token, 512) ||
      record.lock_token.length < 8 ||
      record.lock_holder !== "primary") {
    throw new N4RunError("booking_record_invalid");
  }
}

export function verifyBookingRecord({
  record,
  sourceIdentity,
  manifestDigest,
  cell,
  bookingDigest,
  preflightReportSha256,
  nowUtc,
}) {
  validateBookingShape(record);
  const now = parseUtcSeconds(nowUtc);
  if (now === null) throw new N4RunError("booking_record_invalid");
  const starts = parseUtcSeconds(record.window_start_utc);
  const ends = parseUtcSeconds(record.window_end_utc);
  if (now < starts) throw new N4RunError("booking_not_started");
  if (now > ends) throw new N4RunError("booking_expired");
  if (!isRecord(sourceIdentity) ||
      sourceIdentity.git_worktree_clean !== true ||
      sourceIdentity.git_worktree_state !== "clean" ||
      sourceIdentity.git_sha !== record.source_sha ||
      !SHA40.test(record.source_sha)) {
    throw new N4RunError("booking_sha_mismatch");
  }
  if (record.manifest_sha256 !== manifestDigest ||
      record.manifest_sha256 !== bookingDigest) {
    throw new N4RunError("booking_manifest_mismatch");
  }
  if (!isCell(cell) || !record.approved_cells.includes(cell)) {
    throw new N4RunError("booking_cell_not_approved");
  }
  if (typeof preflightReportSha256 !== "string" ||
      !SHA256.test(preflightReportSha256)) {
    throw new N4RunError("preflight_report_missing");
  }
  if (record.od6_preflight_report_sha256 !== preflightReportSha256) {
    throw new N4RunError("preflight_report_mismatch");
  }
  return record;
}

function validateLeg(record, fields, expectedPlatform, hashFields) {
  if (!hasExactKeys(record, fields) ||
      !nonPlaceholderText(record.run_id, 128) ||
      !/^n3-[a-z0-9][a-z0-9-]{0,62}$/.test(record.run_id) ||
      record.platform !== expectedPlatform ||
      !Number.isSafeInteger(record.rows_required) ||
      !Number.isSafeInteger(record.rows_passed)) {
    throw new N4RunError("n3_pass_record_invalid");
  }
  if (hashFields.some((field) => !SHA256.test(record[field]))) {
    throw new N4RunError("n3_pass_record_invalid");
  }
  if (record.rows_passed !== 10 || record.rows_required !== 10) {
    throw new N4RunError("n3_pass_not_judged_pass");
  }
}

function validateN3Shape(record) {
  if (!isRecord(record)) throw new N4RunError("n3_pass_record_invalid");
  const keys = Reflect.ownKeys(record);
  const missingLegs = ["macos", "linux"].filter((field) =>
    !Object.hasOwn(record, field)
  );
  if (missingLegs.length === 1 &&
      keys.every((key) =>
        typeof key === "string" &&
        N3_FIELDS.includes(key) &&
        key !== missingLegs[0]
      ) &&
      N3_FIELDS.filter((field) => field !== missingLegs[0])
        .every((field) => Object.hasOwn(record, field))) {
    throw new N4RunError("n3_pass_single_leg");
  }
  if (!hasExactKeys(record, N3_FIELDS) ||
      record.schema !== "neq.n4.n3-pass-record.v1" ||
      record.authored_by !== "primary" ||
      !SHA40.test(record.source_sha) ||
      parseUtcSeconds(record.judged_at_utc) === null ||
      !nonPlaceholderText(record.judging_ruling) ||
      !nonPlaceholderText(record.live_manifest_id, 80) ||
      !SHA256.test(record.live_manifest_sha256) ||
      !SHA256.test(record.od6_preflight_manifest_sha256) ||
      !isRecord(record.macos) ||
      !isRecord(record.linux) ||
      !isRecord(record.packaging_6_1)) {
    throw new N4RunError("n3_pass_record_invalid");
  }
}

export function verifyN3PassRecord({ record, sourceSha }) {
  validateN3Shape(record);
  if (record.source_sha !== sourceSha) {
    throw new N4RunError("n3_pass_sha_mismatch");
  }
  if (record.live_manifest_id !== N3_LIVE_MANIFEST_ID ||
      record.live_manifest_sha256 !== N3_LIVE_MANIFEST_SHA256 ||
      record.od6_preflight_manifest_sha256 !== OD6_PREFLIGHT_MANIFEST_SHA256) {
    throw new N4RunError("n3_pass_digest_mismatch");
  }
  validateLeg(
    record.macos,
    MACOS_FIELDS,
    "darwin-arm64",
    ["verdict_record_sha256"],
  );
  validateLeg(
    record.linux,
    LINUX_FIELDS,
    "linux-arm64",
    ["evidence_tar_sha256", "install_attestation_sha256"],
  );
  if (!hasExactKeys(record.packaging_6_1, PACKAGING_FIELDS) ||
      PACKAGING_FIELDS.some((field) =>
        !SHA256.test(record.packaging_6_1[field])
      )) {
    throw new N4RunError("n3_pass_not_judged_pass");
  }
  if (record.overall_verdict !== "PASS") {
    throw new N4RunError("n3_pass_not_judged_pass");
  }
  return record;
}

export function verifyRunPrerequisites({
  options,
  bookingRecord,
  n3Record,
  clock,
}) {
  const nowUtc = typeof clock === "string"
    ? clock
    : clock?.nowUtc?.();
  const sourceIdentity = options?.sourceIdentity;
  verifyBookingRecord({
    record: bookingRecord,
    sourceIdentity,
    manifestDigest: options?.manifestDigest,
    cell: options?.cell,
    bookingDigest: options?.bookingDigest,
    preflightReportSha256: options?.preflightReportSha256,
    nowUtc,
  });
  verifyN3PassRecord({
    record: n3Record,
    sourceSha: sourceIdentity?.git_sha,
  });
  return Object.freeze({ sourceSha: sourceIdentity.git_sha, nowUtc });
}

export const PREREQUISITE_RECORD_FIELDS = Object.freeze({
  booking: BOOKING_FIELDS,
  n3Pass: N3_FIELDS,
  macos: MACOS_FIELDS,
  linux: LINUX_FIELDS,
  packaging_6_1: PACKAGING_FIELDS,
});
