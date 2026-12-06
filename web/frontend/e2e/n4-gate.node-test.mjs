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
  assertPublicHttpsTarget,
  buildPreflightReport,
  computeManifestDigest,
  mapValidatorReason,
  parseArguments,
  resolveEvidenceDir,
  validateDigest,
  validateRunId,
  VERDICT_SET,
} from "./n4-gate.mjs";

const REPOSITORY_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const TMP_ROOT = join(REPOSITORY_ROOT, "tmp");
const EVIDENCE_ROOT = join(TMP_ROOT, "router-rollout", "v2-network");
const SCRATCH_ROOT = join(TMP_ROOT, "n4-gate-node-test-");
const MODULE_PATH = fileURLToPath(new URL("./n4-gate.mjs", import.meta.url));
const RUNNER_PATH = fileURLToPath(new URL("./n4-gate.mjs", import.meta.url));
const DRAFT_PATH = join(
  REPOSITORY_ROOT,
  "openspec",
  "changes",
  "v2-internet-gameplay-verification",
  "reports",
  "n4-live-manifest.draft.json",
);
const N2_PATH = join(REPOSITORY_ROOT, "web", "frontend", "e2e", "n2-gate.mjs");
const N2_ORIGIN_MAIN_SHA256 =
  "8cc1eb01aef50406616f649df607725dcd259f4f5eb45e6873d5cc0b323c104b";
const PYTHON_PATH = resolve(
  process.env.N4_GATE_TEST_PYTHON ??
    join(REPOSITORY_ROOT, ".venv", "bin", "python"),
);
const PUBLIC_TARGET = "https://play.example.org/join";
let runSequence = 0;

function createScratch() {
  mkdirSync(TMP_ROOT, { recursive: true });
  return mkdtempSync(SCRATCH_ROOT);
}

function createEvidenceDirectory() {
  mkdirSync(EVIDENCE_ROOT, { recursive: true });
  return mkdtempSync(join(EVIDENCE_ROOT, "n4-gate-evidence-"));
}

function nextRunId() {
  runSequence += 1;
  return `n4-20261206T010203Z-test-${String(runSequence).padStart(3, "0")}`;
}

function loadDraft() {
  return JSON.parse(readFileSync(DRAFT_PATH, "utf8"));
}

function frozenFixture() {
  const fixture = loadDraft();
  fixture.description = "Frozen in-test manifest fixture.";
  fixture.status = "frozen";
  fixture.model_provider_route = "test-approved-provider-route";
  for (const cell of fixture.matrix.cells) cell.owner_approved = true;
  return fixture;
}

function writeManifest(directory, name, manifestOrBytes) {
  const path = join(directory, name);
  const bytes = Buffer.isBuffer(manifestOrBytes)
    ? manifestOrBytes
    : Buffer.from(`${JSON.stringify(manifestOrBytes, null, 2)}\n`, "ascii");
  writeFileSync(path, bytes, { flag: "wx" });
  return { path, bytes, digest: computeManifestDigest(bytes) };
}

function cliEnvironment() {
  return {
    PATH: process.env.PATH ?? "",
    HOME: process.env.HOME ?? "",
    TMPDIR: process.env.TMPDIR ?? "",
    N4_GATE_TEST_PYTHON: PYTHON_PATH,
  };
}

function runCli(argumentsList) {
  const result = spawnSync(process.execPath, [RUNNER_PATH, ...argumentsList], {
    cwd: REPOSITORY_ROOT,
    env: cliEnvironment(),
    encoding: "utf8",
    timeout: 30_000,
    maxBuffer: 32_768,
  });
  assert.equal(result.error, undefined, "N4 runner process must start and finish.");
  return result;
}

function basePreflightArguments({
  manifestPath,
  digest,
  evidenceDir,
  runId = nextRunId(),
}) {
  return [
    "--preflight",
    "--manifest",
    manifestPath,
    "--booking-digest",
    digest,
    "--preflight-digest",
    digest,
    "--evidence-dir",
    evidenceDir,
    "--run-id",
    runId,
    "--python",
    PYTHON_PATH,
  ];
}

function baseRunArguments({
  manifestPath,
  digest,
  evidenceDir,
  runId = nextRunId(),
  cell = "macos-arm64:windows-chrome",
  scenario = "S1",
  targetUrl = PUBLIC_TARGET,
}) {
  return [
    "--run",
    "--manifest",
    manifestPath,
    "--booking-digest",
    digest,
    "--preflight-digest",
    digest,
    "--evidence-dir",
    evidenceDir,
    "--cell",
    cell,
    "--scenario",
    scenario,
    "--target-url",
    targetUrl,
    "--booking-record",
    "tmp/n4-run-missing-booking.json",
    "--n3-pass-record",
    "tmp/n4-run-missing-n3-pass.json",
    "--run-id",
    runId,
    "--python",
    PYTHON_PATH,
  ];
}

function parseOutput(result) {
  return JSON.parse(result.stdout);
}

function snapshotPath(path) {
  let state;
  try {
    state = lstatSync(path);
  } catch (error) {
    if (error?.code === "ENOENT") return { exists: false };
    throw error;
  }
  if (state.isSymbolicLink()) return { exists: true, symlink: true };
  if (state.isFile()) {
    return {
      exists: true,
      type: "file",
      bytes: readFileSync(path).toString("hex"),
    };
  }
  if (state.isDirectory()) {
    return {
      exists: true,
      type: "directory",
      entries: readdirSync(path).sort().map((entry) => [
        entry,
        snapshotPath(join(path, entry)),
      ]),
    };
  }
  return { exists: true, type: "other" };
}

function assertRefusal(
  argumentsList,
  evidenceDir,
  expectedReason,
  expectedReasons = null,
  expectedExitCode = 2,
) {
  const before = snapshotPath(evidenceDir);
  const result = runCli(argumentsList);
  assert.equal(result.status, expectedExitCode, result.stdout || result.stderr);
  assert.doesNotMatch(result.stdout, /\bPASS\b/, "runner must never emit PASS");
  const output = parseOutput(result);
  assert.equal(output.verdict, "BLOCKED");
  assert.equal(output.reason, expectedReason);
  if (expectedReasons !== null) assert.deepEqual(output.reasons, expectedReasons);
  assert.deepEqual(snapshotPath(evidenceDir), before, "refusal must not write evidence");
  return output;
}

function cleanScratch(directory) {
  rmSync(directory, { recursive: true, force: true });
}

test("help prints usage and exits without evidence side effects", () => {
  const scratch = createScratch();
  try {
    const before = snapshotPath(scratch);
    const result = runCli(["--help"]);
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /N4 external gameplay gate skeleton/);
    assert.deepEqual(snapshotPath(scratch), before);
  } finally {
    cleanScratch(scratch);
  }
});

test("usage errors exit 64 and runner never reads the test-only Python environment", () => {
  const result = runCli([]);
  assert.equal(result.status, 64);
  assert.equal(parseOutput(result).reason, "usage_error");
  assert.doesNotMatch(readFileSync(MODULE_PATH, "utf8"), /N4_GATE_TEST_PYTHON/);
});

test("pure helpers enforce run identity, raw-byte hashes, and closed validator reasons", () => {
  assert.equal(validateRunId("n4-20261206T010203Z-test-001"), true);
  assert.equal(validateRunId("n4-20260230T010203Z-test-001"), false);
  assert.equal(validateRunId("N4-20261206T010203Z-test-001"), false);
  assert.equal(validateRunId("n4-20261206T010203Z-Test"), false);
  assert.equal(validateDigest("a".repeat(64)), true);
  assert.equal(validateDigest("A".repeat(64)), false);
  assert.equal(validateDigest("a".repeat(63)), false);

  const original = Buffer.from('{"status":"frozen"}\n', "ascii");
  const changed = Buffer.from(original);
  changed[changed.length - 1] = 0x20;
  assert.equal(
    computeManifestDigest(original),
    createHash("sha256").update(original).digest("hex"),
  );
  assert.notEqual(computeManifestDigest(original), computeManifestDigest(changed));

  assert.deepEqual(mapValidatorReason("freeze-ready\n", 0), {
    ready: true,
    reasons: [],
  });
  assert.deepEqual(
    mapValidatorReason(
      "manifest_not_frozen,manifest_cell_unapproved,manifest_route_undecided\n",
      2,
    ),
    {
      ready: false,
      reasons: [
        "manifest_not_frozen",
        "manifest_cell_unapproved",
        "manifest_route_undecided",
      ],
    },
  );
  assert.deepEqual(mapValidatorReason("unrecognized output", 2), {
    ready: false,
    reasons: ["manifest_validator_failed"],
  });
  assert.throws(() => parseArguments([]), /usage_error/);
});

test("public HTTPS helper accepts normalized public DNS and rejects unsafe authorities", () => {
  assert.equal(assertPublicHttpsTarget(PUBLIC_TARGET), "play.example.org");
  assert.equal(assertPublicHttpsTarget("https://b\u00fccher.example.org:443/path"), "xn--bcher-kva.example.org");

  const invalidTargets = [
    "https://localhost",
    "https://127.0.0.1",
    "https://127.1",
    "https://2130706433",
    "https://0177.0.0.1",
    "https://0x7f000001",
    "https://10.0.0.5",
    "https://[::1]",
    "https://0x7f.1",
    "https://192.168.1.1",
    "https://foo.local",
    "https://foo.localhost",
    "https://foo.internal",
    "https://foo.lan",
    "http://example.org",
    "https://user@example.org",
    "https://example.org:8357",
    "https://example.org:8443",
    "https://single",
    "https://example.org.",
    "https://example.org/#fragment",
  ];
  for (const target of invalidTargets) {
    assert.throws(
      () => assertPublicHttpsTarget(target),
      (error) => error.reason === "target_not_public_https",
      target,
    );
  }
});

test("report builder contains source identity, zero activity counters, and review-only verdict", () => {
  const report = buildPreflightReport({
    runId: "n4-20261206T010203Z-test-001",
    manifestDigest: "a".repeat(64),
    bookingDigest: "a".repeat(64),
    preflightDigest: "a".repeat(64),
    sourceIdentity: {
      git_sha: "b".repeat(40),
      git_worktree_state: "dirty",
      git_worktree_clean: false,
    },
  });
  assert.equal(report.source_identity.git_sha, "b".repeat(40));
  assert.equal(report.source_identity.git_worktree_clean, false);
  assert.equal(report.provider_attempts, 0);
  assert.equal(report.tunnel_creations, 0);
  assert.equal(report.network_contacts, 0);
  assert.equal(report.verdict, "READY_FOR_PRIMARY_REVIEW");
  assert.ok(report.checks.every((check) => check.verdict === "READY_FOR_PRIMARY_REVIEW"));
});

test("evidence resolver contains paths and rejects traversal and symlink components", () => {
  const scratch = createScratch();
  mkdirSync(EVIDENCE_ROOT, { recursive: true });
  const allowed = join(EVIDENCE_ROOT, "n4-resolver-test");
  const link = join(EVIDENCE_ROOT, "n4-resolver-link");
  try {
    assert.equal(resolveEvidenceDir(allowed), allowed);
    assert.throws(
      () => resolveEvidenceDir(join(scratch, "outside")),
      (error) => error.reason === "evidence_dir_invalid",
    );
    assert.throws(
      () => resolveEvidenceDir("tmp/router-rollout/v2-network/../outside"),
      (error) => error.reason === "evidence_dir_invalid",
    );

    symlinkSync(scratch, link, "dir");
    assert.throws(
      () => resolveEvidenceDir(link),
      (error) => error.reason === "evidence_dir_symlink",
    );
  } finally {
    rmSync(link, { force: true });
    cleanScratch(scratch);
  }
});

test("preflight rejects malformed run IDs and uppercase or short digests without writes", () => {
  const scratch = createScratch();
  const evidenceDir = createEvidenceDirectory();
  try {
    const manifest = writeManifest(scratch, "draft.json", loadDraft());
    const validArgs = basePreflightArguments({
      manifestPath: manifest.path,
      digest: manifest.digest,
      evidenceDir,
    });
    const runIdIndex = validArgs.indexOf("--run-id") + 1;
    validArgs[runIdIndex] = "n4-20260230T010203Z-test-001";
    assertRefusal(validArgs, evidenceDir, "run_id_invalid");

    const upperArgs = basePreflightArguments({
      manifestPath: manifest.path,
      digest: manifest.digest,
      evidenceDir,
    });
    upperArgs[upperArgs.indexOf("--booking-digest") + 1] = "A".repeat(64);
    assertRefusal(upperArgs, evidenceDir, "digest_invalid");

    const shortArgs = basePreflightArguments({
      manifestPath: manifest.path,
      digest: manifest.digest,
      evidenceDir,
    });
    shortArgs[shortArgs.indexOf("--preflight-digest") + 1] = manifest.digest.slice(1);
    assertRefusal(shortArgs, evidenceDir, "digest_invalid");
  } finally {
    cleanScratch(evidenceDir);
    cleanScratch(scratch);
  }
});

test("preflight requires both manifest proof digests before any writes", () => {
  const scratch = createScratch();
  const evidenceDir = createEvidenceDirectory();
  try {
    const manifest = writeManifest(scratch, "draft.json", loadDraft());
    for (const missingOption of ["--booking-digest", "--preflight-digest"]) {
      const args = basePreflightArguments({
        manifestPath: manifest.path,
        digest: manifest.digest,
        evidenceDir,
      });
      const optionIndex = args.indexOf(missingOption);
      args.splice(optionIndex, 2);
      assertRefusal(args, evidenceDir, "usage_error", null, 64);
    }
  } finally {
    cleanScratch(evidenceDir);
    cleanScratch(scratch);
  }
});

test("preflight rejects booking-only, preflight-only, dual, and one-byte digest mismatches", () => {
  const scratch = createScratch();
  const evidenceDir = createEvidenceDirectory();
  try {
    const manifest = writeManifest(scratch, "draft.json", loadDraft());
    const otherDigest = manifest.digest === "0".repeat(64)
      ? "1".repeat(64)
      : "0".repeat(64);
    const mismatches = [
      {
        booking: otherDigest,
        preflight: manifest.digest,
      },
      {
        booking: manifest.digest,
        preflight: otherDigest,
      },
      {
        booking: otherDigest,
        preflight: otherDigest,
      },
    ];
    for (const mismatch of mismatches) {
      const args = basePreflightArguments({
        manifestPath: manifest.path,
        digest: manifest.digest,
        evidenceDir,
      });
      args[args.indexOf("--booking-digest") + 1] = mismatch.booking;
      args[args.indexOf("--preflight-digest") + 1] = mismatch.preflight;
      assertRefusal(args, evidenceDir, "manifest_digest_mismatch");
    }

    const changed = Buffer.from(manifest.bytes);
    changed[changed.length - 1] = changed[changed.length - 1] === 0x20 ? 0x09 : 0x20;
    const changedManifest = writeManifest(scratch, "changed.json", changed);
    const changedArgs = basePreflightArguments({
      manifestPath: changedManifest.path,
      digest: manifest.digest,
      evidenceDir,
    });
    assertRefusal(changedArgs, evidenceDir, "manifest_digest_mismatch");
  } finally {
    cleanScratch(evidenceDir);
    cleanScratch(scratch);
  }
});

test("draft manifest is blocked with every authoritative Python freeze reason", () => {
  const scratch = createScratch();
  const evidenceDir = createEvidenceDirectory();
  try {
    const manifest = writeManifest(scratch, "draft.json", loadDraft());
    const reasons = [
      "manifest_not_frozen",
      "manifest_cell_unapproved",
      "manifest_route_undecided",
    ];
    assertRefusal(
      basePreflightArguments({
        manifestPath: manifest.path,
        digest: manifest.digest,
        evidenceDir,
      }),
      evidenceDir,
      reasons[0],
      reasons,
    );
  } finally {
    cleanScratch(evidenceDir);
    cleanScratch(scratch);
  }
});

test("missing Python executable blocks before writing evidence", () => {
  const scratch = createScratch();
  const evidenceDir = createEvidenceDirectory();
  try {
    const manifest = writeManifest(scratch, "draft.json", loadDraft());
    const args = basePreflightArguments({
      manifestPath: manifest.path,
      digest: manifest.digest,
      evidenceDir,
    });
    args[args.indexOf("--python") + 1] = join(scratch, "missing-python");
    assertRefusal(args, evidenceDir, "python_unavailable");
  } finally {
    cleanScratch(evidenceDir);
    cleanScratch(scratch);
  }
});

test("preflight rejects outside, symlink-escaped, and non-empty evidence directories unchanged", () => {
  const scratch = createScratch();
  mkdirSync(EVIDENCE_ROOT, { recursive: true });
  const outside = join(scratch, "outside");
  const symlinkPath = join(EVIDENCE_ROOT, `n4-${nextRunId().slice(3)}-link`);
  const nonEmpty = createEvidenceDirectory();
  writeFileSync(join(nonEmpty, "marker.json"), '{"marker":1}\n', { flag: "wx" });
  try {
    const manifest = writeManifest(scratch, "draft.json", loadDraft());
    const outsideArgs = basePreflightArguments({
      manifestPath: manifest.path,
      digest: manifest.digest,
      evidenceDir: outside,
    });
    assertRefusal(outsideArgs, outside, "evidence_dir_invalid");

    symlinkSync(scratch, symlinkPath, "dir");
    const symlinkArgs = basePreflightArguments({
      manifestPath: manifest.path,
      digest: manifest.digest,
      evidenceDir: symlinkPath,
    });
    assertRefusal(symlinkArgs, symlinkPath, "evidence_dir_symlink");

    const nonEmptyArgs = basePreflightArguments({
      manifestPath: manifest.path,
      digest: manifest.digest,
      evidenceDir: nonEmpty,
    });
    assertRefusal(nonEmptyArgs, nonEmpty, "evidence_dir_not_empty");
  } finally {
    rmSync(symlinkPath, { force: true });
    cleanScratch(nonEmpty);
    cleanScratch(scratch);
  }
});

test("run rejects every prohibited URL form without creating evidence", () => {
  const scratch = createScratch();
  const fixture = writeManifest(scratch, "frozen.json", frozenFixture());
  const invalidTargets = [
    "https://localhost",
    "https://127.0.0.1",
    "https://127.1",
    "https://2130706433",
    "https://0177.0.0.1",
    "https://0x7f000001",
    "https://10.0.0.5",
    "https://[::1]",
    "https://0x7f.1",
    "https://192.168.1.1",
    "https://foo.local",
    "https://foo.localhost",
    "https://foo.internal",
    "https://foo.lan",
    "http://play.example.org",
    "https://user@play.example.org",
    "https://play.example.org:8357",
    "https://play.example.org:8443",
    "https://single",
    "https://play.example.org.",
    "https://play.example.org/#fragment",
  ];
  try {
    for (const targetUrl of invalidTargets) {
      const evidenceDir = createEvidenceDirectory();
      try {
        const args = baseRunArguments({
          manifestPath: fixture.path,
          digest: fixture.digest,
          evidenceDir,
          targetUrl,
        });
        assertRefusal(args, evidenceDir, "target_not_public_https");
      } finally {
        cleanScratch(evidenceDir);
      }
    }
  } finally {
    cleanScratch(scratch);
  }
});

test("run refuses an unapproved cell and a scenario omitted from an approved cell", () => {
  const scratch = createScratch();
  const evidenceDir = createEvidenceDirectory();
  try {
    const unapproved = frozenFixture();
    unapproved.matrix.cells[0].owner_approved = false;
    const unapprovedFile = writeManifest(scratch, "unapproved.json", unapproved);
    assertRefusal(
      baseRunArguments({
        manifestPath: unapprovedFile.path,
        digest: unapprovedFile.digest,
        evidenceDir,
      }),
      evidenceDir,
      "manifest_cell_unapproved",
      ["manifest_cell_unapproved"],
    );

    const partial = frozenFixture();
    const selectedCell = partial.matrix.cells.find(
      (cell) => cell.host === "macos-arm64" && cell.client === "linux-chrome",
    );
    selectedCell.scenarios = selectedCell.scenarios.filter((scenario) => scenario !== "S5");
    const partialFile = writeManifest(scratch, "partial.json", partial);
    assertRefusal(
      baseRunArguments({
        manifestPath: partialFile.path,
        digest: partialFile.digest,
        evidenceDir,
        cell: "macos-arm64:linux-chrome",
        scenario: "S5",
      }),
      evidenceDir,
      "scenario_not_in_cell",
    );
  } finally {
    cleanScratch(evidenceDir);
    cleanScratch(scratch);
  }
});

test("frozen fixture preflight is provider-free and run refuses absent booking without evidence changes", () => {
  const scratch = createScratch();
  const evidenceDir = createEvidenceDirectory();
  try {
    const fixture = writeManifest(scratch, "frozen.json", frozenFixture());
    const runId = nextRunId();
    const preflight = runCli(basePreflightArguments({
      manifestPath: fixture.path,
      digest: fixture.digest,
      evidenceDir,
      runId,
    }));
    assert.equal(preflight.status, 0, preflight.stderr);
    assert.doesNotMatch(preflight.stdout, /\bPASS\b/, "runner must never emit PASS");
    const report = parseOutput(preflight);
    assert.equal(report.run_id, runId);
    assert.equal(report.manifest_sha256, fixture.digest);
    assert.equal(report.booking_digest, fixture.digest);
    assert.equal(report.preflight_digest, fixture.digest);
    assert.equal(typeof report.source_identity.git_sha, "string");
    assert.equal(typeof report.source_identity.git_worktree_clean, "boolean");
    assert.equal(report.provider_attempts, 0);
    assert.equal(report.tunnel_creations, 0);
    assert.equal(report.network_contacts, 0);
    assert.equal(report.verdict, "READY_FOR_PRIMARY_REVIEW");

    const reportPath = join(evidenceDir, "preflight", "n4-preflight-report.json");
    const beforeRun = snapshotPath(evidenceDir);
    const run = runCli(baseRunArguments({
      manifestPath: fixture.path,
      digest: fixture.digest,
      evidenceDir,
      runId,
    }));
    assert.equal(run.status, 2, run.stderr);
    assert.doesNotMatch(run.stdout, /\bPASS\b/, "runner must never emit PASS");
    const blocked = parseOutput(run);
    assert.equal(blocked.verdict, "BLOCKED");
    assert.ok([
      "booking_sha_mismatch",
      "booking_record_invalid",
    ].includes(blocked.reason));
    assert.equal(readFileSync(reportPath, "utf8").includes(blocked.reason), false);
    assert.deepEqual(snapshotPath(evidenceDir), beforeRun, "refused run must add no gameplay evidence");
  } finally {
    cleanScratch(evidenceDir);
    cleanScratch(scratch);
  }
});

test("runner verdict set is closed and never includes PASS", () => {
  const source = readFileSync(MODULE_PATH, "utf8");
  const verdictDeclaration = source.match(
    /export const VERDICT_SET = Object\.freeze\(\[([\s\S]*?)\]\);/,
  );
  assert.ok(verdictDeclaration, "runner must declare its emitted verdict set");
  const declaredVerdicts = [
    ...verdictDeclaration[1].matchAll(/"([A-Z_]+)"/g),
  ].map((match) => match[1]);
  assert.deepEqual(declaredVerdicts, ["READY_FOR_PRIMARY_REVIEW", "FAIL", "BLOCKED"]);
  assert.equal(declaredVerdicts.includes("PASS"), false);
  assert.deepEqual([...VERDICT_SET], declaredVerdicts);
});

test("N2 gate source retains the origin/main byte digest", () => {
  const digest = createHash("sha256").update(readFileSync(N2_PATH)).digest("hex");
  assert.equal(digest, N2_ORIGIN_MAIN_SHA256);
});
