// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { execFile } from "node:child_process";
import {
  createHash,
  randomBytes,
  timingSafeEqual,
} from "node:crypto";
import {
  lstatSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  statSync,
} from "node:fs";
import { isIP } from "node:net";
import {
  dirname,
  isAbsolute,
  join,
  relative,
  resolve,
  sep,
} from "node:path";
import { fileURLToPath } from "node:url";
import { atomicJsonWrite } from "./evidence-writer.mjs";
import { redactEvidenceText } from "./redaction.mjs";
import { readWorkspaceIdentity } from "./workspace-identity.mjs";
import { N4RunError } from "./n4-run/contracts.mjs";
import { inspectResumeEvidenceRoot } from "./n4-run/evidence-sink.mjs";
import {
  readPrerequisiteRecord,
  verifyBookingRecord,
  verifyN3PassRecord,
} from "./n4-run/prerequisites.mjs";
import {
  executeRunGate,
  loadHostOnlyOperations,
} from "./n4-run/run-gate.mjs";
import { executeFinalize } from "./n4-run/finalize.mjs";

const REPOSITORY_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const EVIDENCE_ROOT = resolve(REPOSITORY_ROOT, "tmp/router-rollout/v2-network");
const DEFAULT_PYTHON = resolve(REPOSITORY_ROOT, ".venv/bin/python");
const VALIDATOR_TIMEOUT_MS = 10_000;
const VALIDATOR_MAX_BUFFER_BYTES = 16_384;
const MAX_OUTPUT_BYTES = 32_768;
const RUN_ID_PATTERN =
  /^n4-(20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3])[0-5]\d[0-5]\dZ)-([a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?)$/;
const DIGEST_PATTERN = /^[a-f0-9]{64}$/;
const SCENARIO_SET = new Set(["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"]);
const PYTHON_REASON_CODES = new Set([
  "manifest_malformed",
  "manifest_unbounded_cap",
  "manifest_cap_inconsistent",
  "manifest_matrix_incomplete",
  "manifest_matrix_duplicate",
  "manifest_scenario_unknown",
  "manifest_scenario_duplicate",
  "manifest_cell_scenarios_incomplete",
  "manifest_cell_unapproved",
  "manifest_route_undecided",
  "manifest_not_frozen",
  "manifest_digest_mismatch",
  "manifest_target_unsafe",
  "manifest_secret_field",
  "manifest_secret_value",
  "manifest_non_ascii",
  "manifest_port_unsafe",
  "manifest_browser_policy_missing",
  "manifest_seed_missing",
  "manifest_assertions_missing",
  "manifest_party_shape_incomplete",
  "manifest_timeout_invalid",
  "manifest_evidence_schema_invalid",
  "manifest_teardown_incomplete",
]);
const RUNNER_REASON_CODES = new Set([
  ...PYTHON_REASON_CODES,
  "usage_error",
  "run_id_invalid",
  "digest_invalid",
  "manifest_digest_mismatch",
  "manifest_validator_timeout",
  "manifest_validator_output_exceeded",
  "manifest_validator_failed",
  "python_unavailable",
  "evidence_dir_invalid",
  "evidence_dir_symlink",
  "evidence_dir_not_empty",
  "preflight_report_invalid",
  "evidence_write_failed",
  "target_not_public_https",
  "cell_invalid",
  "cell_not_in_manifest",
  "scenario_invalid",
  "scenario_not_in_cell",
  "booking_record_invalid",
  "booking_not_started",
  "booking_expired",
  "booking_sha_mismatch",
  "booking_manifest_mismatch",
  "booking_cell_not_approved",
  "preflight_report_missing",
  "preflight_report_invalid",
  "preflight_report_mismatch",
  "preflight_report_changed",
  "n3_pass_record_invalid",
  "n3_pass_single_leg",
  "n3_pass_sha_mismatch",
  "n3_pass_digest_mismatch",
  "n3_pass_not_judged_pass",
  "live_adapters_unavailable",
  "duplicate_result_row",
  "duplicate_run_part",
  "bundle_already_sealed",
  "finalize_already_written",
  "finalize_part_blocked",
  "finalize_parts_incomplete",
  "finalize_identity_drift",
  "finalize_duplicate_part",
  "finalize_provider_cap_exceeded",
  "finalize_tunnel_cap_exceeded",
  "collector_unavailable",
  "teardown_unproven",
  "scenario_assertion_failed",
  "evidence_root_invalid",
  "evidence_path_invalid",
  "result_schema_invalid",
  "run_schema_invalid",
  "teardown_schema_invalid",
  "provider_ledger_invalid",
  "adapter_contract_invalid",
  "adapter_failed",
  "host_only_inventory_missing",
  "scenario_registry_invalid",
  "evidence_file_exists",
  "evidence_non_ascii",
  "evidence_secret_field",
  "evidence_seal_failed",
  "external_lane_unavailable",
  "provider_budget_refused",
  "receipt_invalid",
  "recovery_unproven",
  "revoke_unproven",
  "unexpected_side_effect",
]);

export const VERDICT_SET = Object.freeze([
  "READY_FOR_PRIMARY_REVIEW",
  "FAIL",
  "BLOCKED",
]);

const HELP = `N4 external gameplay gate skeleton

Usage:
  npm --prefix web/frontend run test:n4-gate -- --help
  npm --prefix web/frontend run test:n4-gate -- --preflight \\
    --manifest <file> --booking-digest <hex> --preflight-digest <hex> \\
    --evidence-dir tmp/router-rollout/v2-network/<run-id> [--run-id <id>] \\
    [--python <path>]
  npm --prefix web/frontend run test:n4-gate -- --run \\
    --manifest <file> --booking-digest <hex> --preflight-digest <hex> \\
    --evidence-dir tmp/router-rollout/v2-network/<run-id> \\
    --cell <host>:<client> --scenario <S1..S8> --target-url <https-url> \\
    --booking-record <file> --n3-pass-record <file> \\
    [--run-id <id>] [--python <path>]
  npm --prefix web/frontend run test:n4-gate -- --finalize \\
    --manifest <file> --booking-digest <hex> --preflight-digest <hex> \\
    --evidence-dir tmp/router-rollout/v2-network/<run-id> \\
    --booking-record <file> --n3-pass-record <file> \\
    [--run-id <id>] [--python <path>]

Preflight is provider-free and records readiness only. Run mode records one
approved cell/scenario part under the shared evidence directory. Finalize
assembles and seals complete run parts, then returns the real collector's
READY_FOR_PRIMARY_REVIEW, FAIL, or BLOCKED verdict. Exit 0 is reserved for
READY_FOR_PRIMARY_REVIEW; exit 2 means FAIL, BLOCKED, or refusal. CLI usage
errors retain exit 64. Live adapters remain fail-closed.
`;

class GateError extends Error {
  constructor(reason, reasons = [reason]) {
    if (!RUNNER_REASON_CODES.has(reason)) {
      throw new TypeError("GateError requires a closed reason code.");
    }
    super(reason);
    this.reason = reason;
    this.reasons = [...new Set(reasons)];
    if (this.reasons.some((item) => !RUNNER_REASON_CODES.has(item))) {
      throw new TypeError("GateError reasons must be closed reason codes.");
    }
  }
}

function isWithinDirectory(parent, candidate) {
  const relativePath = relative(resolve(parent), resolve(candidate));
  return relativePath !== "" &&
    relativePath !== "." &&
    relativePath !== ".." &&
    !relativePath.startsWith(`..${sep}`) &&
    !isAbsolute(relativePath);
}

function lstatIfPresent(path) {
  try {
    return lstatSync(path);
  } catch (error) {
    if (error?.code === "ENOENT") return null;
    throw new GateError("evidence_dir_invalid");
  }
}

function assertNoSymlinkPath(candidate, repositoryRoot = REPOSITORY_ROOT) {
  const relativePath = relative(resolve(repositoryRoot), resolve(candidate));
  if (
    relativePath === "" ||
    relativePath === "." ||
    relativePath === ".." ||
    relativePath.startsWith(`..${sep}`) ||
    isAbsolute(relativePath)
  ) {
    throw new GateError("evidence_dir_invalid");
  }
  let current = resolve(repositoryRoot);
  for (const component of relativePath.split(sep)) {
    current = join(current, component);
    const state = lstatIfPresent(current);
    if (state === null) continue;
    if (state.isSymbolicLink()) throw new GateError("evidence_dir_symlink");
    if (!state.isDirectory()) throw new GateError("evidence_dir_invalid");
  }
}

export function parseArguments(argv) {
  if (argv.includes("--help") || argv.includes("-h")) {
    if (argv.length !== 1 || !["--help", "-h"].includes(argv[0])) {
      throw new GateError("usage_error");
    }
    return { help: true };
  }

  const values = new Map();
  let mode = null;
  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (token === "--preflight" || token === "--run" || token === "--finalize") {
      if (mode !== null) throw new GateError("usage_error");
      mode = token.slice(2);
      continue;
    }
    if (
      ![
        "--manifest",
        "--booking-digest",
        "--preflight-digest",
        "--evidence-dir",
        "--run-id",
        "--python",
        "--cell",
        "--scenario",
        "--target-url",
        "--booking-record",
        "--n3-pass-record",
      ].includes(token)
    ) {
      throw new GateError("usage_error");
    }
    if (values.has(token)) throw new GateError("usage_error");
    const value = argv[index + 1];
    if (typeof value !== "string" || value.length === 0 || value.startsWith("--")) {
      throw new GateError("usage_error");
    }
    values.set(token, value);
    index += 1;
  }

  if (mode === null) throw new GateError("usage_error");
  const required = [
    "--manifest",
    "--booking-digest",
    "--preflight-digest",
    "--evidence-dir",
  ];
  if (mode === "run") {
    required.push(
      "--cell",
      "--scenario",
      "--target-url",
      "--booking-record",
      "--n3-pass-record",
    );
  } else if (mode === "finalize") {
    required.push("--booking-record", "--n3-pass-record");
  }
  if (required.some((option) => !values.has(option))) {
    throw new GateError("usage_error");
  }
  if (mode !== "run" && [
    "--cell",
    "--scenario",
    "--target-url",
  ].some((option) => values.has(option))) {
    throw new GateError("usage_error");
  }
  if (mode === "preflight" && [
    "--booking-record",
    "--n3-pass-record",
  ].some((option) => values.has(option))) {
    throw new GateError("usage_error");
  }

  return {
    help: false,
    mode,
    manifest: values.get("--manifest"),
    bookingDigest: values.get("--booking-digest"),
    preflightDigest: values.get("--preflight-digest"),
    evidenceDir: values.get("--evidence-dir"),
    runId: values.get("--run-id") ?? null,
    python: values.get("--python") ?? null,
    cell: values.get("--cell") ?? null,
    scenario: values.get("--scenario") ?? null,
    targetUrl: values.get("--target-url") ?? null,
    bookingRecord: values.get("--booking-record") ?? null,
    n3PassRecord: values.get("--n3-pass-record") ?? null,
  };
}

export function validateRunId(value) {
  if (typeof value !== "string") return false;
  const match = RUN_ID_PATTERN.exec(value);
  if (match === null) return false;
  const timestamp = match[1];
  const year = Number(timestamp.slice(0, 4));
  const month = Number(timestamp.slice(4, 6));
  const day = Number(timestamp.slice(6, 8));
  const hour = Number(timestamp.slice(9, 11));
  const minute = Number(timestamp.slice(11, 13));
  const second = Number(timestamp.slice(13, 15));
  const parsed = new Date(Date.UTC(year, month - 1, day, hour, minute, second));
  const expected = `${timestamp.slice(0, 4)}-${timestamp.slice(4, 6)}-${timestamp.slice(6, 8)}T${timestamp.slice(9, 11)}:${timestamp.slice(11, 13)}:${timestamp.slice(13, 15)}.000Z`;
  return Number.isFinite(parsed.getTime()) && parsed.toISOString() === expected;
}

export function validateDigest(value) {
  return typeof value === "string" && DIGEST_PATTERN.test(value);
}

export function computeManifestDigest(rawBytes) {
  if (!(rawBytes instanceof Uint8Array)) {
    throw new TypeError("Manifest digest input must be raw bytes.");
  }
  return createHash("sha256").update(rawBytes).digest("hex");
}

export function assertPublicHttpsTarget(value) {
  try {
    if (
      typeof value !== "string" ||
      value.length === 0 ||
      value !== value.trim() ||
      /[\u0000-\u0020\u007f]/.test(value)
    ) {
      throw new Error("invalid URL text");
    }
    const parsed = new URL(value);
    if (
      parsed.protocol !== "https:" ||
      parsed.username !== "" ||
      parsed.password !== "" ||
      (parsed.port !== "" && parsed.port !== "443") ||
      (parsed.hash !== "" && parsed.hash.length > 1)
    ) {
      throw new Error("invalid public HTTPS authority");
    }

    const hostname = parsed.hostname.toLowerCase();
    if (
      hostname.length === 0 ||
      hostname.endsWith(".") ||
      hostname.includes("..")
    ) {
      throw new Error("invalid DNS hostname");
    }
    const addressText = hostname.startsWith("[") && hostname.endsWith("]")
      ? hostname.slice(1, -1)
      : hostname;
    if (isIP(addressText) !== 0) throw new Error("IP literals are refused");

    const labels = hostname.split(".");
    const forbiddenSuffixes = [
      "localhost",
      "local",
      "localdomain",
      "loopback",
      "internal",
      "home.arpa",
      "lan",
      "test",
      "example",
      "invalid",
      "onion",
    ];
    if (
      labels.length < 2 ||
      forbiddenSuffixes.some(
        (suffix) => hostname === suffix || hostname.endsWith(`.${suffix}`),
      ) ||
      labels.some(
        (label) => !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label),
      ) ||
      hostname.length > 253
    ) {
      throw new Error("hostname is not an allowed public DNS name");
    }
    return hostname;
  } catch {
    throw new GateError("target_not_public_https");
  }
}

export function resolveEvidenceDir(value, repositoryRoot = REPOSITORY_ROOT) {
  if (
    typeof value !== "string" ||
    value.length === 0 ||
    value !== value.trim() ||
    value.includes("\\") ||
    value.split("/").includes("..")
  ) {
    throw new GateError("evidence_dir_invalid");
  }
  const root = resolve(repositoryRoot, "tmp/router-rollout/v2-network");
  const candidate = resolve(
    isAbsolute(value) ? value : resolve(repositoryRoot, value),
  );
  if (!isWithinDirectory(root, candidate)) {
    throw new GateError("evidence_dir_invalid");
  }
  assertNoSymlinkPath(candidate, repositoryRoot);
  return candidate;
}

export function buildPreflightReport({
  runId,
  manifestDigest,
  bookingDigest,
  preflightDigest,
  sourceIdentity,
}) {
  return {
    run_id: runId,
    manifest_sha256: manifestDigest,
    booking_digest: bookingDigest,
    preflight_digest: preflightDigest,
    source_identity: {
      git_sha: sourceIdentity.git_sha,
      git_worktree_state: sourceIdentity.git_worktree_state,
      git_worktree_clean: sourceIdentity.git_worktree_clean,
    },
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
        observed: {
          booking_matches: true,
          preflight_matches: true,
        },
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

export function mapValidatorReason(output, exitCode = 0) {
  const safeOutput = redactEvidenceText(
    typeof output === "string" ? output : String(output ?? ""),
    [],
    VALIDATOR_MAX_BUFFER_BYTES,
  ).trim();
  if (exitCode === 0 && safeOutput === "freeze-ready") {
    return { ready: true, reasons: [] };
  }
  const reasons = safeOutput.split(",");
  if (
    exitCode !== 0 &&
    reasons.length > 0 &&
    reasons.every((reason) => PYTHON_REASON_CODES.has(reason)) &&
    safeOutput === reasons.join(",")
  ) {
    return { ready: false, reasons: [...new Set(reasons)] };
  }
  return { ready: false, reasons: ["manifest_validator_failed"] };
}

function generatedRunId() {
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, "") + "Z";
  return `n4-${stamp}-${randomBytes(4).toString("hex")}`;
}

function absoluteManifestPath(value) {
  return resolve(isAbsolute(value) ? value : resolve(REPOSITORY_ROOT, value));
}

function selectPythonPath(value) {
  const candidate = resolve(
    isAbsolute(value ?? "") ? value : value === null
      ? DEFAULT_PYTHON
      : resolve(REPOSITORY_ROOT, value),
  );
  try {
    if (!statSync(candidate).isFile()) throw new Error("not a regular file");
  } catch {
    throw new GateError("python_unavailable");
  }
  return candidate;
}

function readManifest(path) {
  try {
    return readFileSync(path);
  } catch {
    throw new GateError("manifest_malformed");
  }
}

function assertDigestBindings(rawBytes, bookingDigest, preflightDigest) {
  const digest = computeManifestDigest(rawBytes);
  const actual = Buffer.from(digest, "hex");
  const bookingMatches = timingSafeEqual(actual, Buffer.from(bookingDigest, "hex"));
  const preflightMatches = timingSafeEqual(actual, Buffer.from(preflightDigest, "hex"));
  if (!bookingMatches || !preflightMatches) {
    throw new GateError("manifest_digest_mismatch");
  }
  return digest;
}

function validateEvidenceDirectory(
  evidenceDir,
  mode,
  identity,
  sourceIdentity = null,
) {
  const state = lstatIfPresent(evidenceDir);
  if (state === null) {
    if (mode === "run") throw new N4RunError("preflight_report_missing");
    return;
  }
  if (state.isSymbolicLink() || !state.isDirectory()) {
    throw new GateError("evidence_dir_invalid");
  }
  const entries = readdirSync(evidenceDir);
  if (entries.length === 0) return;
  if (mode === "preflight") throw new GateError("evidence_dir_not_empty");
  if (sourceIdentity === null) {
    throw new N4RunError("preflight_report_missing");
  }
  return inspectResumeEvidenceRoot({
    root: evidenceDir,
    expected: {
      runId: identity.runId,
      sourceSha: sourceIdentity.git_sha,
      manifestDigest: identity.manifestDigest,
      bookingDigest: identity.bookingDigest,
      preflightDigest: identity.preflightDigest,
    },
    finalize: mode === "finalize",
  });
}

async function runValidator(pythonPath, manifestPath) {
  const childEnvironment = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
    PYTHONNOUSERSITE: "1",
  };
  const result = await new Promise((resolveResult) => {
    execFile(
      pythonPath,
      [
        "-m",
        "scripts.n4_gate.manifest",
        "validate",
        manifestPath,
        "--freeze-ready",
      ],
      {
        cwd: REPOSITORY_ROOT,
        env: childEnvironment,
        encoding: "utf8",
        timeout: VALIDATOR_TIMEOUT_MS,
        maxBuffer: VALIDATOR_MAX_BUFFER_BYTES,
        killSignal: "SIGTERM",
        windowsHide: true,
        shell: false,
      },
      (error, stdout, stderr) => {
        resolveResult({
          error,
          stdout: String(stdout ?? ""),
          stderr: String(stderr ?? ""),
        });
      },
    );
  });
  if (result.error?.code === "ETIMEDOUT") {
    throw new GateError("manifest_validator_timeout");
  }
  if (result.error?.code === "ERR_CHILD_PROCESS_STDIO_MAXBUFFER") {
    throw new GateError("manifest_validator_output_exceeded");
  }
  const mapped = mapValidatorReason(
    result.stdout,
    result.error === null ? 0 : result.error.code,
  );
  if (!mapped.ready) {
    const reason = mapped.reasons[0] ?? "manifest_validator_failed";
    if (!RUNNER_REASON_CODES.has(reason)) {
      throw new GateError("manifest_validator_failed");
    }
    throw new GateError(reason, mapped.reasons);
  }
}

function validateCellScenario(rawBytes, cellIdentity, scenario) {
  let manifest;
  try {
    manifest = JSON.parse(rawBytes.toString("ascii"));
  } catch {
    throw new GateError("manifest_malformed");
  }
  const [host, client] = cellIdentity.split(":");
  const cells = manifest?.matrix?.cells;
  if (!Array.isArray(cells)) throw new GateError("manifest_malformed");
  const cell = cells.find(
    (item) => item?.host === host && item?.client === client,
  );
  if (!cell) throw new GateError("cell_not_in_manifest");
  if (cell.owner_approved !== true) {
    throw new GateError("manifest_cell_unapproved");
  }
  if (!Array.isArray(cell.scenarios) || !cell.scenarios.includes(scenario)) {
    throw new GateError("scenario_not_in_cell");
  }
  return cell;
}

function writePreflightReport(evidenceDir, report) {
  const preflightDir = join(evidenceDir, "preflight");
  try {
    mkdirSync(preflightDir, { recursive: true });
    assertNoSymlinkPath(preflightDir);
    const reportPath = join(preflightDir, "n4-preflight-report.json");
    if (lstatIfPresent(reportPath) !== null) {
      throw new GateError("evidence_dir_not_empty");
    }
    const redacted = JSON.parse(
      redactEvidenceText(JSON.stringify(report), [], MAX_OUTPUT_BYTES),
    );
    atomicJsonWrite(reportPath, redacted);
    return reportPath;
  } catch (error) {
    if (error instanceof GateError) throw error;
    throw new GateError("evidence_write_failed");
  }
}

function emitSafe(value) {
  const serialized = typeof value === "string" ? value : JSON.stringify(value);
  console.log(redactEvidenceText(serialized, [], MAX_OUTPUT_BYTES));
}

function currentUtcSeconds() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
}

function sourceIdentityIsClean(identity) {
  return identity !== null &&
    typeof identity === "object" &&
    identity.git_worktree_state === "clean" &&
    identity.git_worktree_clean === true &&
    typeof identity.git_sha === "string" &&
    /^[a-f0-9]{40}$/.test(identity.git_sha);
}

function sameRawRecord(left, right) {
  if (left.byteLength !== right.byteLength) return false;
  return createHash("sha256").update(left).digest("hex") ===
    createHash("sha256").update(right).digest("hex");
}

function readRunRecords(options) {
  return {
    booking: readPrerequisiteRecord(options.bookingRecord, "booking"),
    n3: readPrerequisiteRecord(options.n3PassRecord, "n3-pass"),
  };
}

function verifyRunRecords({
  records,
  sourceIdentity,
  manifestDigest,
  cell,
  bookingDigest,
  preflightReportSha256,
  nowUtc,
}) {
  verifyBookingRecord({
    record: records.booking.value,
    sourceIdentity,
    manifestDigest,
    cell,
    bookingDigest,
    preflightReportSha256,
    nowUtc,
  });
  verifyN3PassRecord({
    record: records.n3.value,
    sourceSha: sourceIdentity.git_sha,
  });
}

function verifyFinalizeRecords({
  records,
  sourceIdentity,
  manifestDigest,
  bookingDigest,
  preflightReportSha256,
}) {
  const booking = records.booking.value;
  verifyBookingRecord({
    record: booking,
    sourceIdentity,
    manifestDigest,
    cell: booking?.approved_cells?.[0],
    bookingDigest,
    preflightReportSha256,
    // Finalization judges already-recorded parts, not a new live booking.
    nowUtc: booking?.window_start_utc,
  });
  verifyN3PassRecord({
    record: records.n3.value,
    sourceSha: sourceIdentity.git_sha,
  });
}

export async function executeGate(parsedOptions, dependencies = {}) {
  const runId = parsedOptions.runId ?? generatedRunId();
  if (!validateRunId(runId)) throw new GateError("run_id_invalid");
  if (
    !validateDigest(parsedOptions.bookingDigest) ||
    !validateDigest(parsedOptions.preflightDigest)
  ) {
    throw new GateError("digest_invalid");
  }
  if (parsedOptions.mode === "run") {
    if (!/^[a-z0-9-]+:[a-z0-9-]+$/.test(parsedOptions.cell)) {
      throw new GateError("cell_invalid");
    }
    if (!SCENARIO_SET.has(parsedOptions.scenario)) {
      throw new GateError("scenario_invalid");
    }
    assertPublicHttpsTarget(parsedOptions.targetUrl);
  }

  const evidenceDir = resolveEvidenceDir(parsedOptions.evidenceDir);
  const manifestPath = absoluteManifestPath(parsedOptions.manifest);
  const pythonPath = selectPythonPath(parsedOptions.python);
  const rawManifest = readManifest(manifestPath);
  const manifestDigest = assertDigestBindings(
    rawManifest,
    parsedOptions.bookingDigest,
    parsedOptions.preflightDigest,
  );
  const identity = {
    runId,
    manifestDigest,
    bookingDigest: parsedOptions.bookingDigest,
    preflightDigest: parsedOptions.preflightDigest,
  };
  let sourceIdentity = null;
  let selectedCell = null;
  let firstLayout = null;
  let firstRecords = null;
  const initialNowUtc = parsedOptions.mode === "run"
    ? dependencies.nowUtc?.() ?? currentUtcSeconds()
    : null;
  const getWorkspaceIdentity =
    dependencies.readWorkspaceIdentity ?? readWorkspaceIdentity;
  if (parsedOptions.mode === "run" || parsedOptions.mode === "finalize") {
    if (parsedOptions.mode === "run") {
      selectedCell = validateCellScenario(
        rawManifest,
        parsedOptions.cell,
        parsedOptions.scenario,
      );
    }
    try {
      sourceIdentity = getWorkspaceIdentity(REPOSITORY_ROOT);
    } catch {
      throw new N4RunError("booking_sha_mismatch");
    }
    if (!sourceIdentityIsClean(sourceIdentity)) {
      throw new N4RunError("booking_sha_mismatch");
    }
    firstLayout = validateEvidenceDirectory(
      evidenceDir,
      "run",
      identity,
      sourceIdentity,
    );
    firstRecords = readRunRecords(parsedOptions);
    if (parsedOptions.mode === "run") {
      verifyRunRecords({
        records: firstRecords,
        sourceIdentity,
        manifestDigest,
        cell: parsedOptions.cell,
        bookingDigest: parsedOptions.bookingDigest,
        preflightReportSha256: firstLayout?.preflightReportSha256,
        nowUtc: initialNowUtc,
      });
    } else {
      verifyFinalizeRecords({
        records: firstRecords,
        sourceIdentity,
        manifestDigest,
        bookingDigest: parsedOptions.bookingDigest,
        preflightReportSha256: firstLayout?.preflightReportSha256,
      });
    }
  } else {
    validateEvidenceDirectory(evidenceDir, parsedOptions.mode, identity);
  }
  await runValidator(pythonPath, manifestPath);
  const postValidationBytes = readManifest(manifestPath);
  const postValidationDigest = assertDigestBindings(
    postValidationBytes,
    parsedOptions.bookingDigest,
    parsedOptions.preflightDigest,
  );
  if (!timingSafeEqual(
    Buffer.from(manifestDigest, "hex"),
    Buffer.from(postValidationDigest, "hex"),
  )) {
    throw new GateError("manifest_digest_mismatch");
  }

  if (parsedOptions.mode === "run" || parsedOptions.mode === "finalize") {
    let postValidationCell = null;
    if (parsedOptions.mode === "run") {
      postValidationCell = validateCellScenario(
        postValidationBytes,
        parsedOptions.cell,
        parsedOptions.scenario,
      );
      if (postValidationCell.host !== selectedCell.host ||
          postValidationCell.client !== selectedCell.client) {
        throw new GateError("manifest_digest_mismatch");
      }
    }
    let finalSourceIdentity;
    try {
      finalSourceIdentity = getWorkspaceIdentity(REPOSITORY_ROOT);
    } catch {
      throw new N4RunError("booking_sha_mismatch");
    }
    if (!sourceIdentityIsClean(finalSourceIdentity) ||
        finalSourceIdentity.git_sha !== sourceIdentity.git_sha) {
      throw new N4RunError("booking_sha_mismatch");
    }
    const finalNowUtc = parsedOptions.mode === "run"
      ? dependencies.nowUtc?.() ?? currentUtcSeconds()
      : null;
    const finalLayout = validateEvidenceDirectory(
      evidenceDir,
      "run",
      identity,
      finalSourceIdentity,
    );
    if (firstLayout?.preflightReportSha256 !==
        finalLayout?.preflightReportSha256) {
      throw new N4RunError("preflight_report_changed");
    }
    const finalRecords = readRunRecords(parsedOptions);
    if (!sameRawRecord(firstRecords.booking.bytes, finalRecords.booking.bytes) ||
        !sameRawRecord(firstRecords.n3.bytes, finalRecords.n3.bytes)) {
      throw new N4RunError("booking_record_invalid");
    }
    if (parsedOptions.mode === "run") {
      verifyRunRecords({
        records: finalRecords,
        sourceIdentity: finalSourceIdentity,
        manifestDigest,
        cell: parsedOptions.cell,
        bookingDigest: parsedOptions.bookingDigest,
        preflightReportSha256: finalLayout?.preflightReportSha256,
        nowUtc: finalNowUtc,
      });
    } else {
      verifyFinalizeRecords({
        records: finalRecords,
        sourceIdentity: finalSourceIdentity,
        manifestDigest,
        bookingDigest: parsedOptions.bookingDigest,
        preflightReportSha256: finalLayout?.preflightReportSha256,
      });
      return executeFinalize({
        root: evidenceDir,
        pythonPath,
        manifest: JSON.parse(postValidationBytes.toString("ascii")),
        manifestPath,
        manifestDigest,
        sourceIdentity: finalSourceIdentity,
        runId,
        bookingRecord: finalRecords.booking.value,
        n3Record: finalRecords.n3.value,
        preflightDigest: parsedOptions.preflightDigest,
        bookingDigest: parsedOptions.bookingDigest,
      });
    }
    const operations = parsedOptions.scenario === "S8"
      ? dependencies.hostOnlyOperations ??
        loadHostOnlyOperations(pythonPath, REPOSITORY_ROOT)
      : undefined;
    const result = await executeRunGate(
      {
        root: evidenceDir,
        pythonPath,
        runId,
        bookingId: finalRecords.booking.value.booking_id,
        sourceIdentity: finalSourceIdentity,
        manifest: JSON.parse(postValidationBytes.toString("ascii")),
        manifestDigest,
        bookingDigest: parsedOptions.bookingDigest,
        preflightDigest: parsedOptions.preflightDigest,
        preflightReportSha256: finalLayout.preflightReportSha256,
        cell: postValidationCell,
        scenario: parsedOptions.scenario,
        targetUrl: parsedOptions.targetUrl,
        repositoryRoot: REPOSITORY_ROOT,
        hostOnlyOperations: operations,
      },
      {
        adapterFactory: dependencies.adapterFactory,
        liveAdaptersAuthorization: dependencies.liveAdaptersAuthorization,
        nowUtc: dependencies.runNowUtc,
      },
    );
    return {
      exitCode: result.row_status === "RECORDED" ? 0 : 2,
      output: result,
    };
  }

  const report = buildPreflightReport({
    runId,
    manifestDigest,
    bookingDigest: parsedOptions.bookingDigest,
    preflightDigest: parsedOptions.preflightDigest,
    sourceIdentity: readWorkspaceIdentity(REPOSITORY_ROOT),
  });
  writePreflightReport(evidenceDir, report);
  return { exitCode: 0, output: report };
}

export async function main(argv = process.argv.slice(2)) {
  let parsedOptions;
  try {
    parsedOptions = parseArguments(argv);
    if (parsedOptions.help) {
      emitSafe(HELP);
      return 0;
    }
    const result = await executeGate(parsedOptions);
    emitSafe(result.output);
    return result.exitCode;
  } catch (error) {
    const reason = error instanceof GateError
      ? error.reason
      : error instanceof N4RunError
      ? error.code
      : "manifest_validator_failed";
    const exitCode = reason === "usage_error" ? 64 : 2;
    emitSafe({
      verdict: "BLOCKED",
      reason,
      ...(error instanceof GateError
        ? { reasons: error.reasons }
        : {}),
      ...(reason === "usage_error" ? { usage: HELP } : {}),
    });
    return exitCode;
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exitCode = await main();
}
