// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  lstatSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  createEvidenceSink,
  writeEvidenceRunPart,
} from "./evidence-sink.mjs";
import {
  N4RunError,
} from "./contracts.mjs";
import { createFakes } from "./fakes.mjs";
import {
  N3_LIVE_MANIFEST_ID,
  N3_LIVE_MANIFEST_SHA256,
  OD6_PREFLIGHT_MANIFEST_SHA256,
  verifyBookingRecord,
  verifyN3PassRecord,
} from "./prerequisites.mjs";
import { executeGate, main } from "../n4-gate.mjs";

const REPOSITORY_ROOT = resolve(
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
const PREREQUISITE_RECORDS_PATH = join(
  REPOSITORY_ROOT,
  "openspec",
  "changes",
  "v2-internet-gameplay-verification",
  "reports",
  "n4-prerequisite-records.md",
);
const SOURCE_SHA = "a".repeat(40);
const FIXTURE_SHA = "3".repeat(64);
const NOW_UTC = "2026-12-06T12:15:00Z";
const N4_HOST = "macos-arm64";
const N4_CLIENT = "windows-chrome";
const N4_CELL = `${N4_HOST}:${N4_CLIENT}`;
const TARGET_URL = "https://neq-n4.example.org/join";
const PYTHON_PATH = process.env.N4_GATE_TEST_PYTHON ??
  resolve(REPOSITORY_ROOT, ".venv/bin/python");
const SCRATCH_ROOTS = new Set();

test.after(() => {
  for (const path of SCRATCH_ROOTS) {
    rmSync(path, { recursive: true, force: true });
  }
});

function hash(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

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

function writeJson(path, value) {
  const bytes = Buffer.from(`${JSON.stringify(value, null, 2)}\n`, "ascii");
  writeFileSync(path, bytes);
  return bytes;
}

function frozenManifest() {
  const manifest = JSON.parse(readFileSync(DRAFT_PATH, "ascii"));
  manifest.description = "Synthetic provider-free PR-A1 run-gate fixture.";
  manifest.status = "frozen";
  manifest.model_provider_route = "approved-synthetic-provider-route";
  for (const cell of manifest.matrix.cells) cell.owner_approved = true;
  return manifest;
}

function sourceIdentity() {
  return {
    git_sha: SOURCE_SHA,
    git_worktree_state: "clean",
    git_worktree_clean: true,
  };
}

function preflightReport(runId, manifestDigest) {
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

function bookingRecord(manifestDigest, preflightReportSha256) {
  return {
    schema: "neq.n4.booking-record.v1",
    booking_id: "booking-pr-a1-run-test",
    authorizing_ruling: "neq-n4-plan-accepted-20261205",
    window_start_utc: "2026-12-06T12:00:00Z",
    window_end_utc: "2026-12-06T13:00:00Z",
    source_sha: SOURCE_SHA,
    manifest_sha256: manifestDigest,
    od6_preflight_report_sha256: preflightReportSha256,
    approved_cells: [N4_CELL],
    lock_token: "lock-token-pr-a1",
    lock_holder: "primary",
  };
}

function n3PassRecord() {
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

function makeFixture() {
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
  writeJson(bookingPath, bookingRecord(manifestDigest, reportSha256));
  writeJson(n3Path, n3PassRecord());
  const cell = manifest.matrix.cells.find(
    (entry) => entry.host === N4_HOST && entry.client === N4_CLIENT,
  );
  assert.ok(cell);
  assert.ok(cell.scenarios.includes("S1"));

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
      cell: N4_CELL,
      scenario: "S1",
      targetUrl: TARGET_URL,
      bookingRecord: bookingPath,
      n3PassRecord: n3Path,
    },
  };
}

function dependencies(adapterFactory, overrides = {}) {
  return {
    adapterFactory,
    readWorkspaceIdentity: () => sourceIdentity(),
    nowUtc: () => NOW_UTC,
    runNowUtc: () => NOW_UTC,
    ...overrides,
  };
}

function fakeFactory(options = {}) {
  const fakes = createFakes({
    scripts: options.scripts,
    failures: options.failures,
  });
  const { EvidenceSink: _ignored, ...adapters } = fakes.adapters;
  return {
    fakes,
    async adapterFactory() {
      return {
        adapters,
        fixture: {
          fixture_id: "n4-capture-arena-seed-v1",
          sha256: FIXTURE_SHA,
        },
        providerIdentity: {
          model: "synthetic-model",
          provider: "synthetic-provider",
        },
        sensitiveValues: [
          "fake-invalid-handle",
          "fake-player-handle-1",
        ],
      };
    },
  };
}

function readJson(path) {
  return JSON.parse(readFileSync(path, "ascii"));
}

function snapshotTree(root) {
  const visit = (path) => {
    let metadata;
    try {
      metadata = lstatSync(path);
    } catch (error) {
      if (error?.code === "ENOENT") return null;
      throw error;
    }
    if (metadata.isSymbolicLink()) return { symlink: true };
    if (metadata.isFile()) return { bytes: readFileSync(path).toString("hex") };
    if (!metadata.isDirectory()) return { other: true };
    return {
      entries: readdirSync(path).sort().map((name) => [
        name,
        visit(join(path, name)),
      ]),
    };
  };
  return visit(root);
}

function errorCode(code) {
  return (error) => {
    assert.ok(
      error instanceof N4RunError ||
        (error !== null && typeof error === "object" &&
          typeof error.reason === "string"),
    );
    assert.equal(error.code ?? error.reason, code);
    return true;
  };
}

function runArguments(options) {
  return [
    "--run",
    "--manifest",
    options.manifest,
    "--booking-digest",
    options.bookingDigest,
    "--preflight-digest",
    options.preflightDigest,
    "--evidence-dir",
    options.evidenceDir,
    "--cell",
    options.cell,
    "--scenario",
    options.scenario,
    "--target-url",
    options.targetUrl,
    "--booking-record",
    options.bookingRecord,
    "--n3-pass-record",
    options.n3PassRecord,
    "--run-id",
    options.runId,
    "--python",
    options.python,
  ];
}

async function captureMain(argv) {
  const lines = [];
  const originalLog = console.log;
  console.log = (...values) => lines.push(values.map(String).join(" "));
  try {
    const exitCode = await main(argv);
    return {
      exitCode,
      output: JSON.parse(lines.join("\n")),
    };
  } finally {
    console.log = originalLog;
  }
}

function writeBookingMutation(fixture, mutate) {
  const record = bookingRecord(fixture.manifestDigest, fixture.reportSha256);
  mutate(record);
  writeJson(fixture.bookingPath, record);
}

function writeN3Mutation(fixture, mutate) {
  const record = n3PassRecord();
  mutate(record);
  writeJson(fixture.n3Path, record);
}

function makeRunPart(fixture) {
  return {
    run_id: fixture.runId,
    source_sha: SOURCE_SHA,
    manifest_sha256: fixture.manifestDigest,
    booking_digest: fixture.manifestDigest,
    preflight_digest: fixture.manifestDigest,
    host: N4_HOST,
    cell: `${N4_HOST}__${N4_CLIENT}`,
    scenario: "S1",
    started_utc: "2026-12-06T12:15:00Z",
    ended_utc: "2026-12-06T12:15:00Z",
    tunnel_creations: 0,
    row_status: "BLOCKED",
  };
}

function acceptedPartTeardown() {
  return {
    owned_processes_stopped: true,
    port_8360_free: true,
    port_8370_free: true,
    public_url_unreachable: true,
    public_url_unreachable_proof_sha256: "6".repeat(64),
    port_8357_touched: false,
    gate_identity_revoked_or_deleted: true,
    redacted_evidence_retained: false,
  };
}

function prerequisiteRefusalCases() {
  const missingBooking = (fixture) =>
    ({ ...fixture.options, bookingRecord: join(fixture.scratch, "missing.json") });
  const missingN3 = (fixture) =>
    ({ ...fixture.options, n3PassRecord: join(fixture.scratch, "missing-n3.json") });
  const cases = [
    {
      name: "booking record missing",
      reason: "booking_record_invalid",
      prepare(fixture) {
        rmSync(fixture.bookingPath);
      },
      options: missingBooking,
    },
    {
      name: "booking malformed JSON",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeFileSync(fixture.bookingPath, "{\n");
      },
    },
    {
      name: "booking duplicate keys",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeFileSync(
          fixture.bookingPath,
          '{"schema":"neq.n4.booking-record.v1","schema":"duplicate"}\n',
        );
      },
    },
    {
      name: "booking oversized",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeFileSync(fixture.bookingPath, Buffer.alloc(65_537, 0x20));
      },
    },
    {
      name: "booking symlinked",
      reason: "booking_record_invalid",
      prepare(fixture) {
        const target = join(fixture.scratch, "booking-target.json");
        writeJson(target, bookingRecord(fixture.manifestDigest, fixture.reportSha256));
        rmSync(fixture.bookingPath);
        symlinkSync(target, fixture.bookingPath);
      },
    },
    {
      name: "booking expired",
      reason: "booking_expired",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.window_end_utc = "2026-12-06T12:14:59Z";
        });
      },
    },
    {
      name: "booking not yet started",
      reason: "booking_not_started",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.window_start_utc = "2026-12-06T12:15:01Z";
        });
      },
    },
    {
      name: "booking source SHA mismatch",
      reason: "booking_sha_mismatch",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.source_sha = "b".repeat(40);
        });
      },
    },
    {
      name: "booking manifest digest mismatch",
      reason: "booking_manifest_mismatch",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.manifest_sha256 = "b".repeat(64);
        });
      },
    },
    {
      name: "booking cell is not approved",
      reason: "booking_cell_not_approved",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.approved_cells = ["macos-arm64:windows-edge"];
        });
      },
    },
    {
      name: "booking lock token is a placeholder",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.lock_token = "EXAMPLE-ONLY";
        });
      },
    },
    {
      name: "booking lock holder is not primary",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.lock_holder = "overseer";
        });
      },
    },
    {
      name: "booking schema is wrong",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.schema = "neq.n4.booking-record.v0";
        });
      },
    },
    {
      name: "booking has an unknown key",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.extra = "not-allowed";
        });
      },
    },
    {
      name: "booking identifier is a placeholder",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.booking_id = "EXAMPLE";
        });
      },
    },
    {
      name: "booking timestamp is not a real UTC time",
      reason: "booking_record_invalid",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.window_start_utc = "2026-02-30T12:00:00Z";
        });
      },
    },
    {
      name: "N3 record missing",
      reason: "n3_pass_record_invalid",
      prepare(fixture) {
        rmSync(fixture.n3Path);
      },
      options: missingN3,
    },
    {
      name: "N3 malformed JSON",
      reason: "n3_pass_record_invalid",
      prepare(fixture) {
        writeFileSync(fixture.n3Path, "{\n");
      },
    },
    {
      name: "N3 duplicate keys",
      reason: "n3_pass_record_invalid",
      prepare(fixture) {
        writeFileSync(
          fixture.n3Path,
          '{"schema":"neq.n4.n3-pass-record.v1","schema":"duplicate"}\n',
        );
      },
    },
    {
      name: "N3 record contains only its macOS leg",
      reason: "n3_pass_single_leg",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          delete record.linux;
        });
      },
    },
    {
      name: "N3 record contains only its Linux leg",
      reason: "n3_pass_single_leg",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          delete record.macos;
        });
      },
    },
    ...["PENDING", "FAIL", "BLOCKED"].map((verdict) => ({
      name: `N3 overall verdict ${verdict}`,
      reason: "n3_pass_not_judged_pass",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.overall_verdict = verdict;
        });
      },
    })),
    {
      name: "N3 macOS passed rows are not 10",
      reason: "n3_pass_not_judged_pass",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.macos.rows_passed = 9;
        });
      },
    },
    {
      name: "N3 Linux required rows are not 10",
      reason: "n3_pass_not_judged_pass",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.linux.rows_required = 11;
        });
      },
    },
    {
      name: "N3 source SHA mismatch",
      reason: "n3_pass_sha_mismatch",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.source_sha = "b".repeat(40);
        });
      },
    },
    {
      name: "N3 live-manifest digest mismatch",
      reason: "n3_pass_digest_mismatch",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.live_manifest_sha256 = "f".repeat(64);
        });
      },
    },
    {
      name: "N3 OD-6 preflight-manifest digest mismatch",
      reason: "n3_pass_digest_mismatch",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.od6_preflight_manifest_sha256 = "f".repeat(64);
        });
      },
    },
    {
      name: "N3 macOS packaging 6.1 hash is missing",
      reason: "n3_pass_not_judged_pass",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          delete record.packaging_6_1.macos_install_evidence_sha256;
        });
      },
    },
    {
      name: "N3 Linux packaging 6.1 hash is missing",
      reason: "n3_pass_not_judged_pass",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          delete record.packaging_6_1.linux_install_evidence_sha256;
        });
      },
    },
    {
      name: "N3 placeholder judging record",
      reason: "n3_pass_record_invalid",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.judging_ruling = "EXAMPLE";
        });
      },
    },
    {
      name: "N3 record has an unknown key",
      reason: "n3_pass_record_invalid",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.extra = "not-allowed";
        });
      },
    },
    {
      name: "N3 platform identity is wrong",
      reason: "n3_pass_record_invalid",
      prepare(fixture) {
        writeN3Mutation(fixture, (record) => {
          record.macos.platform = "linux-arm64";
        });
      },
    },
    {
      name: "N4 preflight report is missing",
      reason: "preflight_report_missing",
      prepare(fixture) {
        rmSync(join(fixture.evidenceDir, "preflight"), {
          recursive: true,
          force: true,
        });
      },
    },
    {
      name: "N4 preflight report is malformed",
      reason: "preflight_report_invalid",
      prepare(fixture) {
        writeFileSync(
          join(fixture.evidenceDir, "preflight", "n4-preflight-report.json"),
          "{\n",
        );
      },
    },
    {
      name: "booking report hash differs from N4 preflight report bytes",
      reason: "preflight_report_mismatch",
      prepare(fixture) {
        writeBookingMutation(fixture, (record) => {
          record.od6_preflight_report_sha256 = "f".repeat(64);
        });
      },
    },
    {
      name: "booking digest CLI argument differs from manifest bytes",
      reason: "manifest_digest_mismatch",
      options(fixture) {
        return { ...fixture.options, bookingDigest: "f".repeat(64) };
      },
      throughMain: true,
    },
    {
      name: "preflight digest CLI argument differs from manifest bytes",
      reason: "manifest_digest_mismatch",
      options(fixture) {
        return { ...fixture.options, preflightDigest: "f".repeat(64) };
      },
    },
    {
      name: "current worktree is dirty",
      reason: "booking_sha_mismatch",
      dependencies() {
        return {
          readWorkspaceIdentity: () => ({
            ...sourceIdentity(),
            git_worktree_state: "dirty",
            git_worktree_clean: false,
          }),
        };
      },
    },
    {
      name: "current workspace SHA identity differs",
      reason: "booking_sha_mismatch",
      prepare(fixture) {
        const mismatchedIdentity = {
          ...sourceIdentity(),
          git_sha: "b".repeat(40),
        };
        fixture.mismatchedIdentity = mismatchedIdentity;
        const reportPath = join(
          fixture.evidenceDir,
          "preflight",
          "n4-preflight-report.json",
        );
        const report = {
          ...fixture.report,
          source_identity: mismatchedIdentity,
        };
        const bytes = writeJson(reportPath, report);
        writeBookingMutation(fixture, (record) => {
          record.od6_preflight_report_sha256 = hash(bytes);
        });
      },
      dependencies(fixture) {
        return {
          readWorkspaceIdentity: () => fixture.mismatchedIdentity,
        };
      },
    },
    {
      name: "preflight report run identity differs",
      reason: "preflight_report_invalid",
      prepare(fixture) {
        const reportPath = join(
          fixture.evidenceDir,
          "preflight",
          "n4-preflight-report.json",
        );
        const report = readJson(reportPath);
        report.run_id = "n4-20261206T121500Z-other-run";
        writeJson(reportPath, report);
      },
    },
    {
      name: "preflight report changes during validation",
      reason: "preflight_report_changed",
      dependencies(fixture) {
        let identityReads = 0;
        return {
          readWorkspaceIdentity: () => {
            identityReads += 1;
            if (identityReads === 2) {
              const reportPath = join(
                fixture.evidenceDir,
                "preflight",
                "n4-preflight-report.json",
              );
              writeFileSync(
                reportPath,
                `${JSON.stringify(fixture.report)}\n`,
                "ascii",
              );
            }
            return sourceIdentity();
          },
        };
      },
      restoreEvidence(fixture) {
        writeFileSync(
          join(
            fixture.evidenceDir,
            "preflight",
            "n4-preflight-report.json",
          ),
          fixture.preflightBytes,
        );
      },
    },
    {
      name: "sealed evidence root refuses resume",
      reason: "bundle_already_sealed",
      prepare(fixture) {
        writeFileSync(join(fixture.evidenceDir, "SHA256SUMS"), "sealed\n");
      },
    },
    {
      name: "duplicate matching run part refuses resume",
      reason: "duplicate_run_part",
      prepare(fixture) {
        const sink = createEvidenceSink({
          root: fixture.evidenceDir,
          pythonPath: PYTHON_PATH,
          mode: "resume",
          expected: {
            runId: fixture.runId,
            sourceSha: SOURCE_SHA,
            manifestDigest: fixture.manifestDigest,
            bookingDigest: fixture.manifestDigest,
            preflightDigest: fixture.manifestDigest,
          },
          preflightReportSha256: fixture.reportSha256,
        });
        writeEvidenceRunPart(
          sink,
          makeRunPart(fixture),
          acceptedPartTeardown(),
          [],
        );
      },
    },
  ];
  return cases;
}

test("run prerequisite refusal matrix has zero factory calls and byte-identical evidence", async (t) => {
  const cases = prerequisiteRefusalCases();
  assert.ok(cases.length >= 40, `expected at least 40 cases; got ${cases.length}`);
  for (const refusal of cases) {
    await t.test(refusal.name, async () => {
      const fixture = makeFixture();
      refusal.prepare?.(fixture);
      const options = refusal.options?.(fixture) ?? fixture.options;
      const before = snapshotTree(fixture.evidenceDir);
      let factoryCalls = 0;
      const factory = async () => {
        factoryCalls += 1;
        throw new Error("prerequisite refusal must precede adapter creation");
      };
      const dependencyOverrides = refusal.dependencies?.(fixture) ?? {};
      await assert.rejects(
        executeGate(
          options,
          dependencies(factory, dependencyOverrides),
        ),
        errorCode(refusal.reason),
        refusal.name,
      );
      assert.equal(factoryCalls, 0, "adapter factory must not be called");
      refusal.restoreEvidence?.(fixture);
      assert.deepEqual(
        snapshotTree(fixture.evidenceDir),
        before,
        "prerequisite/resume refusal must not modify evidence",
      );

      if (refusal.throughMain) {
        const cli = await captureMain(runArguments(options));
        assert.equal(cli.exitCode, 2);
        assert.equal(cli.output.verdict, "BLOCKED");
        assert.equal(cli.output.reason, refusal.reason);
        assert.deepEqual(
          snapshotTree(fixture.evidenceDir),
          before,
          "CLI main() refusal must not modify evidence",
        );
      }
    });
  }
});

test("documented fake booking and N3 examples are rejected by the verifier", () => {
  const document = readFileSync(PREREQUISITE_RECORDS_PATH, "ascii");
  const extractExample = (name) => {
    const marker = `<!-- n4-prerequisite-example:${name} -->`;
    const markerIndex = document.indexOf(marker);
    assert.notEqual(markerIndex, -1, `${name} example marker must exist`);
    const code = document.slice(markerIndex).match(/```json\n([\s\S]*?)\n```/);
    assert.ok(code, `${name} example JSON must exist`);
    return JSON.parse(code[1]);
  };
  const fixture = makeFixture();
  assert.throws(
    () => verifyBookingRecord({
      record: extractExample("booking"),
      sourceIdentity: sourceIdentity(),
      manifestDigest: fixture.manifestDigest,
      cell: N4_CELL,
      bookingDigest: fixture.manifestDigest,
      preflightReportSha256: fixture.reportSha256,
      nowUtc: NOW_UTC,
    }),
    errorCode("booking_record_invalid"),
  );
  assert.throws(
    () => verifyN3PassRecord({
      record: extractExample("n3-pass"),
      sourceSha: SOURCE_SHA,
    }),
    errorCode("n3_pass_record_invalid"),
  );
});

test("approved fake S1 run records one RECORDED part and duplicate resume is refused before the factory", async () => {
  const fixture = makeFixture();
  const factory = fakeFactory();
  const result = await executeGate(
    fixture.options,
    dependencies(factory.adapterFactory),
  );
  assert.equal(result.exitCode, 0);
  assert.equal(result.output.row_status, "RECORDED");
  assert.equal(result.output.rows_written, 1);
  assert.equal(result.output.part_written, true);

  const partId = `${N4_HOST}__${N4_CLIENT}__S1`;
  const partRoot = join(fixture.evidenceDir, "run-parts", partId);
  const part = readJson(join(partRoot, "part.json"));
  const teardown = readJson(join(partRoot, "teardown.json"));
  assert.equal(part.row_status, "RECORDED");
  assert.equal(part.cell, `${N4_HOST}__${N4_CLIENT}`);
  assert.equal(teardown.owned_processes_stopped, true);
  assert.equal(teardown.port_8360_free, true);
  assert.equal(teardown.port_8370_free, true);
  assert.equal(teardown.public_url_unreachable, true);
  assert.equal(teardown.gate_identity_revoked_or_deleted, true);
  assert.equal(teardown.redacted_evidence_retained, true);
  assert.deepEqual(
    readdirSync(fixture.evidenceDir).sort(),
    ["cells", "preflight", "run-parts"],
  );
  assert.equal(
    readFileSync(join(fixture.evidenceDir, "cells", `${N4_HOST}__${N4_CLIENT}`, "S1", "1pc", "result.json"), "ascii")
      .includes("fake-player-handle"),
    false,
  );

  const beforeDuplicate = snapshotTree(fixture.evidenceDir);
  let duplicateFactoryCalls = 0;
  await assert.rejects(
    executeGate(
      fixture.options,
      dependencies(async () => {
        duplicateFactoryCalls += 1;
        return factory.adapterFactory();
      }),
    ),
    errorCode("duplicate_result_row"),
  );
  assert.equal(duplicateFactoryCalls, 0);
  assert.deepEqual(snapshotTree(fixture.evidenceDir), beforeDuplicate);
});

test("an observed S1 assertion failure produces FAIL and still records teardown", async () => {
  const fixture = makeFixture();
  const factory = fakeFactory({
    scripts: {
      PlayerClient: {
        login: [
          { accepted: false, status: 403 },
          { accepted: true, status: 200 },
        ],
      },
    },
  });
  const result = await executeGate(
    fixture.options,
    dependencies(factory.adapterFactory),
  );
  assert.equal(result.exitCode, 2);
  assert.equal(result.output.row_status, "FAIL");
  assert.equal(result.output.reason, "scenario_assertion_failed");
  const row = readJson(join(
    fixture.evidenceDir,
    "cells",
    `${N4_HOST}__${N4_CLIENT}`,
    "S1",
    "1pc",
    "result.json",
  ));
  assert.ok(row.assertions.some((assertion) => assertion.verdict === "fail"));
  const partRoot = join(
    fixture.evidenceDir,
    "run-parts",
    `${N4_HOST}__${N4_CLIENT}__S1`,
  );
  assert.equal(readJson(join(partRoot, "part.json")).row_status, "FAIL");
  assert.equal(
    readJson(join(partRoot, "teardown.json")).owned_processes_stopped,
    true,
  );
});

test("teardown failures remain BLOCKED with unproven fields false and are retried", async () => {
  const fixture = makeFixture();
  const factory = fakeFactory({
    failures: {
      HostController: {
        stopOwned: "adapter_failed",
      },
    },
  });
  const result = await executeGate(
    fixture.options,
    dependencies(factory.adapterFactory),
  );
  assert.equal(result.exitCode, 2);
  assert.equal(result.output.row_status, "BLOCKED");
  assert.equal(result.output.reason, "adapter_failed");
  assert.equal(
    factory.fakes.calls.filter((call) =>
      call.adapter === "HostController" && call.method === "stopOwned"
    ).length,
    2,
  );
  const partRoot = join(
    fixture.evidenceDir,
    "run-parts",
    `${N4_HOST}__${N4_CLIENT}__S1`,
  );
  const teardown = readJson(join(partRoot, "teardown.json"));
  assert.equal(teardown.owned_processes_stopped, false);
  assert.equal(teardown.port_8360_free, false);
  assert.equal(teardown.port_8370_free, false);
  assert.equal(teardown.public_url_unreachable, true);
});

test("missing production adapters fail closed as live_adapters_unavailable without gameplay side effects", async () => {
  const fixture = makeFixture();
  const result = await executeGate(
    fixture.options,
    dependencies(undefined),
  );
  assert.equal(result.exitCode, 2);
  assert.equal(result.output.row_status, "BLOCKED");
  assert.equal(result.output.reason, "live_adapters_unavailable");
  assert.equal(result.output.rows_written, 0);
  assert.equal(result.output.part_written, true);
  const part = readJson(join(
    fixture.evidenceDir,
    "run-parts",
    `${N4_HOST}__${N4_CLIENT}__S1`,
    "part.json",
  ));
  assert.equal(part.row_status, "BLOCKED");
  assert.deepEqual(
    readJson(join(
      fixture.evidenceDir,
      "run-parts",
      `${N4_HOST}__${N4_CLIENT}__S1`,
      "provider-attempts.json",
    )),
    { attempts: [] },
  );
  assert.equal(
    snapshotTree(join(fixture.evidenceDir, "cells")),
    null,
    "no gameplay result row must be written",
  );
  assert.deepEqual(readdirSync(fixture.evidenceDir).sort(), [
    "preflight",
    "run-parts",
  ]);
});

function externalProof() {
  return {
    client_egress_sha256: "1".repeat(64),
    host_egress_sha256: "2".repeat(64),
    host_lan_cidrs: ["10.0.0.0/8"],
    client_routes_avoid_host_lan: true,
    route_evidence_sha256: "3".repeat(64),
    operator_attests_different_network: true,
    client_target_hostname: "neq-n4.example.org",
    request_scheme: "https",
    observed_at_utc: NOW_UTC,
    dns_a_records: ["1.1.1.1"],
    dns_aaaa_records: ["2606:4700:4700::1111"],
    tls_chain_valid: true,
    tls_hostname_match: true,
    tls_certificate_valid: true,
    certificate_fingerprint_sha256: "4".repeat(64),
    hosts_file_override_absent: true,
    os_proxy_override_absent: true,
    browser_proxy_override_absent: true,
    request_target_not_local_or_private: true,
    no_direct_route_to_host_lan: true,
    host_access_only_configured_ingress: true,
    host_access_record_sha256: "5".repeat(64),
    forwarded_client_ip_headers_trusted: false,
  };
}

function syntheticResult(manifest, cell, scenarioId, partyShape) {
  const [os, browser] = {
    "windows-chrome": ["windows", "chrome"],
    "windows-edge": ["windows", "edge"],
    "linux-chrome": ["linux", "chrome"],
    "linux-firefox": ["linux", "firefox"],
    "macos-safari": ["macos", "safari"],
    "macos-chrome": ["macos", "chrome"],
  }[cell.client];
  const scenario = manifest.scenarios.find((entry) => entry.id === scenarioId);
  const result = {
    cell: `${cell.host}__${cell.client}`,
    scenario: scenarioId,
    party_shape: partyShape,
    seed_identity: {
      fixture_id: manifest.seed_identity.fixture_id,
      sha256: FIXTURE_SHA,
    },
    client: {
      os,
      os_version: "synthetic-os",
      browser,
      browser_version: "1.0.0",
    },
    external_network_proof: externalProof(),
    assertions: scenario.assertion_ids.map((id) => ({
      id,
      expected: "observed",
      observed: "observed",
      verdict: "ok",
    })),
  };
  if (scenarioId === "S5") {
    result.failure_injection = {
      schema: "n4-failure-injection.v1",
      scenario_id: "S5",
      interruption: {
        start: 10,
        end: 11,
        seconds: 1,
        effective_cap_seconds: 60,
        pid_identity_hash: "8".repeat(64),
        target_checks: [],
        signal_sent: true,
      },
    };
  } else if (scenarioId === "S6") {
    result.failure_injection = {
      schema: "n4-failure-injection.v1",
      scenario_id: "S6",
      submission_attempt_count: 1,
      ack_lost_after_admission: true,
      committed_before_ack_loss: true,
      owned_restart_attempts: 1,
      instance_identity_changed: true,
      session_epoch_changed: true,
      stale_session_refused_or_reauth_required: true,
      stale_asset_refused_or_reload_required: true,
    };
  }
  return result;
}

function syntheticRunRecord(part) {
  return {
    run_id: part.run_id,
    source_sha: part.source_sha,
    clean_tree: true,
    manifest_sha256: part.manifest_sha256,
    booking_digest: part.booking_digest,
    preflight_digest: part.preflight_digest,
    started_utc: part.started_utc,
    ended_utc: part.ended_utc,
    host_lanes: ["linux-arm64", "macos-arm64"],
    tunnel_creations: {
      "linux-arm64": 0,
      "macos-arm64": part.tunnel_creations,
    },
  };
}

test("one run part can be assembled into a complete synthetic matrix accepted by the real collector", async () => {
  const fixture = makeFixture();
  const factory = fakeFactory();
  const execution = await executeGate(
    fixture.options,
    dependencies(factory.adapterFactory),
  );
  assert.equal(execution.output.row_status, "RECORDED");

  const partRoot = join(
    fixture.evidenceDir,
    "run-parts",
    `${N4_HOST}__${N4_CLIENT}__S1`,
  );
  const part = readJson(join(partRoot, "part.json"));
  const teardown = readJson(join(partRoot, "teardown.json"));
  const providerAttempts = readJson(
    join(partRoot, "provider-attempts.json"),
  ).attempts;
  const actualRow = readJson(join(
    fixture.evidenceDir,
    "cells",
    `${N4_HOST}__${N4_CLIENT}`,
    "S1",
    "1pc",
    "result.json",
  ));
  assert.equal(part.row_status, "RECORDED");

  const bundleRoot = join(fixture.scratch, "collector-bundle");
  mkdirSync(bundleRoot);
  const sink = createEvidenceSink({
    root: bundleRoot,
    pythonPath: PYTHON_PATH,
  });
  sink.writePreflight(fixture.report);
  sink.writeRun(syntheticRunRecord(part));
  sink.writeProviderLedger(providerAttempts);
  let rowCount = 0;
  for (const cell of fixture.manifest.matrix.cells) {
    for (const scenarioId of cell.scenarios) {
      const scenario = fixture.manifest.scenarios.find(
        (entry) => entry.id === scenarioId,
      );
      for (const partyShape of scenario.party_shapes) {
        const isPartRow =
          cell.host === N4_HOST &&
          cell.client === N4_CLIENT &&
          scenarioId === "S1" &&
          partyShape === "1pc";
        sink.writeResult(
          {
            host: cell.host,
            client: cell.client,
            scenario: scenarioId,
            partyShape,
          },
          isPartRow
            ? actualRow
            : syntheticResult(
              fixture.manifest,
              cell,
              scenarioId,
              partyShape,
            ),
        );
        rowCount += 1;
      }
    }
  }
  assert.ok(rowCount > 0);
  sink.writeTeardown(teardown);
  sink.seal();

  const env = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
    PYTHONNOUSERSITE: "1",
  };
  for (const name of ["HOME", "TMPDIR"]) {
    if (process.env[name] !== undefined) env[name] = process.env[name];
  }
  const result = spawnSync(
    PYTHON_PATH,
    [
      "-m",
      "scripts.n4_gate.collector",
      "verify",
      bundleRoot,
      "--manifest",
      fixture.manifestPath,
      "--booking-digest",
      fixture.manifestDigest,
      "--preflight-digest",
      fixture.manifestDigest,
    ],
    {
      cwd: REPOSITORY_ROOT,
      env,
      encoding: "utf8",
      timeout: 30_000,
      maxBuffer: 65_536,
    },
  );
  assert.equal(result.error, undefined, result.error?.message ?? "");
  assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
  assert.match(result.stdout, /^READY_FOR_PRIMARY_REVIEW\n/);
});

test("booking and N3 validators enforce the exact source and frozen digests", () => {
  const fixture = makeFixture();
  const booking = bookingRecord(
    fixture.manifestDigest,
    fixture.reportSha256,
  );
  assert.throws(
    () => verifyBookingRecord({
      record: booking,
      sourceIdentity: { ...sourceIdentity(), git_sha: "b".repeat(40) },
      manifestDigest: fixture.manifestDigest,
      cell: N4_CELL,
      bookingDigest: fixture.manifestDigest,
      preflightReportSha256: fixture.reportSha256,
      nowUtc: NOW_UTC,
    }),
    errorCode("booking_sha_mismatch"),
  );
  const n3 = n3PassRecord();
  n3.od6_preflight_manifest_sha256 = "f".repeat(64);
  assert.throws(
    () => verifyN3PassRecord({ record: n3, sourceSha: SOURCE_SHA }),
    errorCode("n3_pass_digest_mismatch"),
  );
});
