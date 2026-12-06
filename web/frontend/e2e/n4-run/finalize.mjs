// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { N4RunError } from "./contracts.mjs";
import {
  assertEvidencePreflightUnchanged,
  createEvidenceSink,
  inspectResumeEvidenceRoot,
} from "./evidence-sink.mjs";
import { assertScenarioCoverage } from "./scenario-registry.mjs";
import { verifyBookingRecord, verifyN3PassRecord } from "./prerequisites.mjs";
import {
  assertProviderLedgerWithinCaps,
} from "./live/provider-ledger.mjs";

const REPOSITORY_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../..",
);
const DIGEST_PATTERN = /^[a-f0-9]{64}$/;
const SOURCE_SHA_PATTERN = /^[a-f0-9]{40}$/;
const COLLECTOR_VERDICTS = new Set([
  "READY_FOR_PRIMARY_REVIEW",
  "FAIL",
  "BLOCKED",
]);
const TEARDOWN_BOOLEAN_FIELDS = Object.freeze([
  "owned_processes_stopped",
  "port_8360_free",
  "port_8370_free",
  "public_url_unreachable",
  "gate_identity_revoked_or_deleted",
  "redacted_evidence_retained",
]);

function sha256(value) {
  return createHash("sha256").update(value).digest("hex");
}

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function throwFinalizeIdentityDrift() {
  throw new N4RunError("finalize_identity_drift");
}

function expectedIdentity({
  runId,
  manifestDigest,
  bookingDigest,
  preflightDigest,
  sourceIdentity,
}) {
  if (!DIGEST_PATTERN.test(manifestDigest) ||
      !DIGEST_PATTERN.test(bookingDigest) ||
      !DIGEST_PATTERN.test(preflightDigest) ||
      !isRecord(sourceIdentity) ||
      sourceIdentity.git_worktree_state !== "clean" ||
      sourceIdentity.git_worktree_clean !== true ||
      !SOURCE_SHA_PATTERN.test(sourceIdentity.git_sha)) {
    throw new N4RunError("finalize_identity_drift");
  }
  return {
    runId,
    sourceSha: sourceIdentity.git_sha,
    manifestDigest,
    bookingDigest,
    preflightDigest,
  };
}

function approvedCells(manifest, bookingRecord) {
  if (!Array.isArray(bookingRecord?.approved_cells) ||
      !Array.isArray(manifest?.matrix?.cells)) {
    throw new N4RunError("booking_record_invalid");
  }
  const cells = [];
  const manifestApproved = manifest.matrix.cells
    .filter((cell) => cell?.owner_approved === true)
    .map((cell) => `${cell.host}:${cell.client}`)
    .sort();
  if (manifestApproved.length !== bookingRecord.approved_cells.length ||
      manifestApproved.some((cell, index) =>
        cell !== [...bookingRecord.approved_cells].sort()[index]
      )) {
    throw new N4RunError("booking_cell_not_approved");
  }
  for (const cellIdentity of bookingRecord.approved_cells) {
    const [host, client, extra] = cellIdentity.split(":");
    if (extra !== undefined) throw new N4RunError("booking_record_invalid");
    const matches = manifest.matrix.cells.filter((candidate) =>
      candidate?.host === host && candidate?.client === client
    );
    if (matches.length !== 1 || matches[0].owner_approved !== true) {
      throw new N4RunError("booking_cell_not_approved");
    }
    const cell = matches[0];
    const coverage = assertScenarioCoverage(manifest, cell);
    if (coverage.length === 0) {
      throw new N4RunError("finalize_parts_incomplete");
    }
    cells.push({ cell, coverage });
  }
  return cells;
}

function rowKey(identity) {
  return [
    identity.host,
    identity.client,
    identity.scenario,
    identity.partyShape,
  ].join("/");
}

function inspectCompleteMatrix(layout, cells, bookingRecord) {
  const expectedParts = new Set();
  const expectedRows = new Set();
  for (const { cell, coverage } of cells) {
    const cellId = `${cell.host}__${cell.client}`;
    for (const entry of coverage) {
      expectedParts.add(`${cellId}__${entry.scenario}`);
      expectedRows.add(rowKey({
        host: cell.host,
        client: cell.client,
        scenario: entry.scenario,
        partyShape: entry.partyShape,
      }));
    }
  }
  const actualParts = new Set();
  for (const { part } of layout.parts) {
    const cellId = `${part.host}:${part.cell.split("__")[1]}`;
    if (!bookingRecord.approved_cells.includes(cellId)) {
      throwFinalizeIdentityDrift();
    }
    const identity = `${part.cell}__${part.scenario}`;
    if (actualParts.has(identity)) {
      throw new N4RunError("finalize_duplicate_part");
    }
    actualParts.add(identity);
    if (!expectedParts.has(identity)) throwFinalizeIdentityDrift();
    if (part.row_status === "BLOCKED") {
      throw new N4RunError("finalize_part_blocked");
    }
  }
  if (actualParts.size !== expectedParts.size ||
      [...expectedParts].some((identity) => !actualParts.has(identity))) {
    throw new N4RunError("finalize_parts_incomplete");
  }

  const actualRows = new Set();
  for (const { identity } of layout.rows) {
    const key = rowKey(identity);
    if (actualRows.has(key)) {
      throw new N4RunError("finalize_duplicate_part");
    }
    actualRows.add(key);
    if (!expectedRows.has(key)) throwFinalizeIdentityDrift();
  }
  if (actualRows.size !== expectedRows.size ||
      [...expectedRows].some((identity) => !actualRows.has(identity))) {
    throw new N4RunError("finalize_parts_incomplete");
  }
}

function verifyPartsInWindow(parts, bookingRecord) {
  const windowStart = Date.parse(bookingRecord.window_start_utc);
  const windowEnd = Date.parse(bookingRecord.window_end_utc);
  for (const { part } of parts) {
    if (Date.parse(part.started_utc) < windowStart ||
        Date.parse(part.ended_utc) > windowEnd) {
      throw new N4RunError("finalize_identity_drift");
    }
  }
}

function teardownIsProven(teardown) {
  return TEARDOWN_BOOLEAN_FIELDS.every((field) => teardown[field] === true) &&
    teardown.port_8357_touched === false &&
    DIGEST_PATTERN.test(teardown.public_url_unreachable_proof_sha256);
}

function aggregateTeardown(parts) {
  const records = parts.map((entry) => entry.teardown);
  if (records.some((record) => !teardownIsProven(record))) {
    throw new N4RunError("teardown_unproven");
  }
  const proofDigests = records
    .map((record) => record.public_url_unreachable_proof_sha256)
    .sort();
  const result = { aggregate: true };
  for (const field of TEARDOWN_BOOLEAN_FIELDS) {
    result[field] = records.every((record) => record[field] === true);
  }
  result.public_url_unreachable_proof_sha256 = sha256(
    Buffer.from(`${proofDigests.join("\n")}\n`, "ascii"),
  );
  result.port_8357_touched = records.some((record) =>
    record.port_8357_touched === true
  );
  return result;
}

function aggregateRunRecord(parts, identity) {
  const hosts = [...new Set(parts.map(({ part }) => part.host))].sort();
  const tunnelCreations = Object.fromEntries(hosts.map((host) => [
    host,
    parts
      .filter(({ part }) => part.host === host)
      .reduce((sum, { part }) => sum + part.tunnel_creations, 0),
  ]));
  const starts = parts.map(({ part }) => Date.parse(part.started_utc));
  const ends = parts.map(({ part }) => Date.parse(part.ended_utc));
  const started = new Date(Math.min(...starts)).toISOString().replace(".000Z", "Z");
  const ended = new Date(Math.max(...ends)).toISOString().replace(".000Z", "Z");
  return {
    run_id: identity.runId,
    source_sha: identity.sourceSha,
    clean_tree: true,
    manifest_sha256: identity.manifestDigest,
    booking_digest: identity.bookingDigest,
    preflight_digest: identity.preflightDigest,
    started_utc: started,
    ended_utc: ended,
    host_lanes: hosts,
    tunnel_creations: tunnelCreations,
  };
}

function assertTunnelCaps(manifest, runRecord) {
  const caps = manifest?.caps;
  const perHost = caps?.tunnel_creations_per_host_run;
  const bothHosts = caps?.tunnel_creations_both_host_runs;
  const values = Object.values(runRecord.tunnel_creations);
  if (!Number.isSafeInteger(perHost) ||
      !Number.isSafeInteger(bothHosts) ||
      values.some((value) => value > perHost) ||
      values.reduce((sum, value) => sum + value, 0) > bothHosts) {
    throw new N4RunError("finalize_tunnel_cap_exceeded");
  }
}

function manifestFile({ manifest, manifestDigest, manifestPath }) {
  if (typeof manifestPath === "string" && manifestPath.length > 0) {
    const bytes = readFileSync(manifestPath);
    if (sha256(bytes) !== manifestDigest) {
      throw new N4RunError("manifest_digest_mismatch");
    }
    return { path: manifestPath, temporaryDirectory: null };
  }
  if (!isRecord(manifest)) throw new N4RunError("manifest_malformed");
  const bytes = Buffer.from(`${JSON.stringify(manifest, null, 2)}\n`, "ascii");
  if (sha256(bytes) !== manifestDigest) {
    throw new N4RunError("manifest_digest_mismatch");
  }
  const temporaryRoot = join(REPOSITORY_ROOT, "tmp");
  if (!existsSync(temporaryRoot)) {
    mkdirSync(temporaryRoot, { recursive: true, mode: 0o700 });
  }
  const temporaryDirectory = mkdtempSync(
    join(temporaryRoot, "n4-finalize-manifest-"),
    { mode: 0o700 },
  );
  const path = join(temporaryDirectory, "manifest.json");
  writeFileSync(path, bytes, { flag: "wx", mode: 0o600 });
  return { path, temporaryDirectory };
}

function runCollector({ root, pythonPath, manifestPath, bookingDigest, preflightDigest }) {
  let result;
  try {
    result = spawnSync(
      pythonPath,
      [
        "-m",
        "scripts.n4_gate.collector",
        "verify",
        root,
        "--manifest",
        manifestPath,
        "--booking-digest",
        bookingDigest,
        "--preflight-digest",
        preflightDigest,
      ],
      {
        cwd: REPOSITORY_ROOT,
        env: {
          PATH: process.env.PATH ?? "",
          PYTHONPATH: REPOSITORY_ROOT,
          PYTHONDONTWRITEBYTECODE: "1",
          PYTHONNOUSERSITE: "1",
          ...(process.env.HOME === undefined ? {} : { HOME: process.env.HOME }),
          ...(process.env.TMPDIR === undefined ? {} : { TMPDIR: process.env.TMPDIR }),
        },
        encoding: "utf8",
        timeout: 30_000,
        maxBuffer: 65_536,
        shell: false,
        windowsHide: true,
      },
    );
  } catch {
    return { exitCode: 2, output: { verdict: "BLOCKED", reason: "collector_unavailable" } };
  }
  if (result.error || typeof result.stdout !== "string") {
    return { exitCode: 2, output: { verdict: "BLOCKED", reason: "collector_unavailable" } };
  }
  const lines = result.stdout.trim().split(/\r?\n/);
  const verdict = lines.shift();
  if (!COLLECTOR_VERDICTS.has(verdict)) {
    return { exitCode: 2, output: { verdict: "BLOCKED", reason: "collector_unavailable" } };
  }
  const reasons = lines.filter((reason) => /^[a-z0-9_]+$/.test(reason));
  return {
    exitCode: verdict === "READY_FOR_PRIMARY_REVIEW" ? 0 : 2,
    output: {
      verdict,
      ...(reasons.length > 0 ? { reasons } : {}),
    },
  };
}

export function assembleCollectorRecords({ sink, run, attempts, teardown }) {
  sink.writeRun(run);
  sink.writeProviderLedger(attempts);
  sink.writeTeardown(teardown);
  return sink.seal();
}

/**
 * Validate and assemble the immutable run parts, then return the real
 * collector's bounded verdict. The clock is accepted for deterministic callers;
 * booking validity is based on the recorded part times, not finalization time.
 */
export async function executeFinalize({
  root,
  pythonPath,
  manifest,
  manifestDigest,
  manifestPath,
  sourceIdentity,
  runId,
  bookingRecord,
  n3Record,
  preflightDigest,
  bookingDigest,
}) {
  const identity = expectedIdentity({
    runId,
    manifestDigest,
    bookingDigest,
    preflightDigest,
    sourceIdentity,
  });
  if (bookingRecord?.approved_cells?.length !== 0) {
    verifyBookingRecord({
      record: bookingRecord,
      sourceIdentity,
      manifestDigest,
      cell: bookingRecord?.approved_cells?.[0],
      bookingDigest,
      preflightReportSha256: bookingRecord?.od6_preflight_report_sha256,
      nowUtc: bookingRecord?.window_start_utc,
    });
  }
  verifyN3PassRecord({ record: n3Record, sourceSha: sourceIdentity.git_sha });

  const initial = inspectResumeEvidenceRoot({
    root,
    expected: identity,
    preflightReportSha256: bookingRecord?.od6_preflight_report_sha256,
    finalize: true,
  });
  const cells = approvedCells(manifest, bookingRecord);
  inspectCompleteMatrix(initial, cells, bookingRecord);
  verifyPartsInWindow(initial.parts, bookingRecord);
  const teardown = aggregateTeardown(initial.parts);
  const attempts = initial.parts.flatMap(({ attempts: partAttempts }) => partAttempts);
  assertProviderLedgerWithinCaps({
    caps: {
      provider_attempts: manifest?.caps?.provider_attempts,
      provider_cost_usd_cents: manifest?.caps?.provider_cost_usd_cents,
    },
    attempts,
  });
  const run = aggregateRunRecord(initial.parts, identity);
  assertTunnelCaps(manifest, run);

  const sink = createEvidenceSink({
    root,
    pythonPath,
    mode: "finalize",
    expected: identity,
    preflightReportSha256: initial.preflightReportSha256,
  });
  assertEvidencePreflightUnchanged(sink);
  const manifestFileResult = manifestFile({
    manifest,
    manifestDigest,
    manifestPath,
  });
  try {
    assembleCollectorRecords({ sink, run, attempts, teardown });
  } catch (error) {
    if (manifestFileResult.temporaryDirectory !== null) {
      rmSync(manifestFileResult.temporaryDirectory, {
        recursive: true,
        force: true,
      });
    }
    throw error;
  }
  const collector = runCollector({
    root,
    pythonPath,
    manifestPath: manifestFileResult.path,
    bookingDigest,
    preflightDigest,
  });
  if (manifestFileResult.temporaryDirectory !== null) {
    rmSync(manifestFileResult.temporaryDirectory, {
      recursive: true,
      force: true,
    });
  }
  return collector;
}
