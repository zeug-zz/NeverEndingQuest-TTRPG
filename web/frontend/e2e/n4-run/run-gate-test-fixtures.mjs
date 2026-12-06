// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash } from "node:crypto";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createEvidenceSink } from "./evidence-sink.mjs";
import {
  N3_LIVE_MANIFEST_ID,
  N3_LIVE_MANIFEST_SHA256,
  OD6_PREFLIGHT_MANIFEST_SHA256,
} from "./prerequisites.mjs";

export const REPOSITORY_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../../",
);
const TEMP_ROOT = join(REPOSITORY_ROOT, "tmp");
const EVIDENCE_PARENT = join(
  TEMP_ROOT,
  "router-rollout",
  "v2-network",
);
const DRAFT_PATH = join(
  REPOSITORY_ROOT,
  "openspec",
  "changes",
  "v2-internet-gameplay-verification",
  "reports",
  "n4-live-manifest.draft.json",
);
export const PREREQUISITE_RECORDS_PATH = join(
  REPOSITORY_ROOT,
  "openspec",
  "changes",
  "v2-internet-gameplay-verification",
  "reports",
  "n4-prerequisite-records.md",
);
export const SOURCE_SHA = "a".repeat(40);
export const FIXTURE_SHA = "3".repeat(64);
export const NOW_UTC = "2026-12-06T12:15:00Z";
export const N4_HOST = "macos-arm64";
export const N4_CLIENT = "windows-chrome";
export const N4_CELL = `${N4_HOST}:${N4_CLIENT}`;
export const BOOKING_ID = "booking-pr-a1-run-test";
export const TARGET_URL = "https://neq-n4.example.org/join";
export const PYTHON_PATH = process.env.N4_GATE_TEST_PYTHON ??
  resolve(REPOSITORY_ROOT, ".venv/bin/python");

const SCRATCH_ROOTS = new Set();

function createScratch() {
  mkdirSync(TEMP_ROOT, { recursive: true });
  const path = mkdtempSync(join(TEMP_ROOT, "n4-run-gate-test-"));
  SCRATCH_ROOTS.add(path);
  return path;
}

function createEvidenceRoot() {
  mkdirSync(EVIDENCE_PARENT, { recursive: true });
  const path = mkdtempSync(join(EVIDENCE_PARENT, "n4-run-part-test-"));
  SCRATCH_ROOTS.add(path);
  return path;
}

export function cleanupRunGateFixtures() {
  for (const path of SCRATCH_ROOTS) {
    rmSync(path, { recursive: true, force: true });
  }
  SCRATCH_ROOTS.clear();
}

export function hash(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

export function writeJson(path, value) {
  const bytes = Buffer.from(`${JSON.stringify(value, null, 2)}\n`, "ascii");
  writeFileSync(path, bytes);
  return bytes;
}

function frozenManifest() {
  const manifest = JSON.parse(readFileSync(DRAFT_PATH, "ascii"));
  manifest.description = "Synthetic provider-free PR-A2 run-gate fixture.";
  manifest.status = "frozen";
  manifest.model_provider_route = "approved-synthetic-provider-route";
  for (const cell of manifest.matrix.cells) cell.owner_approved = true;
  return manifest;
}

export function sourceIdentity() {
  return {
    git_sha: SOURCE_SHA,
    git_worktree_state: "clean",
    git_worktree_clean: true,
  };
}

export function preflightReport(runId, manifestDigest) {
  return {
    run_id: runId,
    manifest_sha256: manifestDigest,
    booking_digest: manifestDigest,
    preflight_digest: manifestDigest,
    source_identity: sourceIdentity(),
    provider_attempts: 0,
    tunnel_creations: 0,
    network_contacts: 0,
    checks: [
      {
        id: "run-id-format",
        expected: "n4-<utc yyyymmddThhmmssZ>-<slug>",
        observed: runId,
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "manifest-digest-binding",
        expected: "raw-byte SHA-256 matches booking and preflight digests",
        observed: { booking_matches: true, preflight_matches: true },
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "manifest-freeze-readiness",
        expected: "freeze-ready",
        observed: "freeze-ready",
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "evidence-directory",
        expected: "contained and empty before report write",
        observed: "contained-and-empty",
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
    ],
    verdict: "READY_FOR_PRIMARY_REVIEW",
  };
}

export function bookingRecord(
  manifestDigest,
  preflightReportSha256,
  cell = N4_CELL,
) {
  return {
    schema: "neq.n4.booking-record.v1",
    booking_id: BOOKING_ID,
    authorizing_ruling: "neq-n4-plan-accepted-20261205",
    window_start_utc: "2026-12-06T12:00:00Z",
    window_end_utc: "2026-12-06T13:00:00Z",
    source_sha: SOURCE_SHA,
    manifest_sha256: manifestDigest,
    od6_preflight_report_sha256: preflightReportSha256,
    approved_cells: [cell],
    lock_token: "lock-token-pr-a1",
    lock_holder: "primary",
  };
}

export function n3PassRecord() {
  return {
    schema: "neq.n4.n3-pass-record.v1",
    authored_by: "primary",
    source_sha: SOURCE_SHA,
    judged_at_utc: "2026-12-06T12:10:00Z",
    judging_ruling: "neq-n3-pass-pr-a1-fixture",
    live_manifest_id: N3_LIVE_MANIFEST_ID,
    live_manifest_sha256: N3_LIVE_MANIFEST_SHA256,
    od6_preflight_manifest_sha256: OD6_PREFLIGHT_MANIFEST_SHA256,
    macos: {
      run_id: "n3-macos-pr-a1",
      verdict_record_sha256: "1".repeat(64),
      platform: "darwin-arm64",
      rows_passed: 10,
      rows_required: 10,
    },
    linux: {
      run_id: "n3-linux-pr-a1",
      evidence_tar_sha256: "2".repeat(64),
      install_attestation_sha256: "3".repeat(64),
      platform: "linux-arm64",
      rows_passed: 10,
      rows_required: 10,
    },
    packaging_6_1: {
      macos_install_evidence_sha256: "4".repeat(64),
      linux_install_evidence_sha256: "5".repeat(64),
    },
    overall_verdict: "PASS",
  };
}

export function makeFixture({ scenario = "S1", cellId = N4_CELL } = {}) {
  const scratch = createScratch();
  const evidenceDir = createEvidenceRoot();
  const manifest = frozenManifest();
  const manifestPath = join(scratch, "manifest.json");
  const manifestBytes = writeJson(manifestPath, manifest);
  const manifestDigest = hash(manifestBytes);
  const runId = "n4-20261206T121500Z-pr-a1-run";
  const report = preflightReport(runId, manifestDigest);
  const seedSink = createEvidenceSink({
    root: evidenceDir,
    pythonPath: PYTHON_PATH,
  });
  seedSink.writePreflight(report);
  const preflightBytes = readFileSync(
    join(evidenceDir, "preflight", "n4-preflight-report.json"),
  );
  const reportSha256 = hash(preflightBytes);

  const bookingPath = join(scratch, "booking.json");
  const n3Path = join(scratch, "n3-pass.json");
  writeJson(bookingPath, bookingRecord(manifestDigest, reportSha256, cellId));
  writeJson(n3Path, n3PassRecord());
  const [host, client] = cellId.split(":");
  const cell = manifest.matrix.cells.find(
    (entry) => entry.host === host && entry.client === client,
  );
  if (!cell || !cell.scenarios.includes(scenario)) {
    throw new Error("The requested test fixture cell/scenario is absent.");
  }

  return {
    scratch,
    evidenceDir,
    manifest,
    manifestPath,
    manifestDigest,
    report,
    preflightBytes,
    reportSha256,
    runId,
    bookingId: BOOKING_ID,
    bookingPath,
    n3Path,
    cell,
    options: {
      mode: "run",
      manifest: manifestPath,
      bookingDigest: manifestDigest,
      preflightDigest: manifestDigest,
      evidenceDir,
      runId,
      python: PYTHON_PATH,
      cell: cellId,
      scenario,
      targetUrl: TARGET_URL,
      bookingRecord: bookingPath,
      n3PassRecord: n3Path,
    },
  };
}
