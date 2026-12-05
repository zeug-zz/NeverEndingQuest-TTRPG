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
  "n4_run_not_implemented",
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
    [--run-id <id>] [--python <path>]

Preflight is provider-free and records readiness only. Run mode is blocked until
the approved external-client scenario drivers are implemented. No browser,
network, tunnel, provider, or gameplay action is started by this skeleton.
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
    if (token === "--preflight" || token === "--run") {
      if (mode !== null) throw new GateError("usage_error");
      mode = token === "--preflight" ? "preflight" : "run";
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
  if (mode === "run") required.push("--cell", "--scenario", "--target-url");
  if (required.some((option) => !values.has(option))) {
    throw new GateError("usage_error");
  }
  if (mode === "preflight" && [
    "--cell",
    "--scenario",
    "--target-url",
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

function checkExistingPreflightReport(evidenceDir, identity) {
  const preflightDir = join(evidenceDir, "preflight");
  assertNoSymlinkPath(preflightDir);
  const preflightState = lstatIfPresent(preflightDir);
  if (preflightState === null || !preflightState.isDirectory()) {
    throw new GateError("preflight_report_invalid");
  }
  const entries = readdirSync(preflightDir);
  if (entries.length !== 1 || entries[0] !== "n4-preflight-report.json") {
    throw new GateError("preflight_report_invalid");
  }
  const reportPath = join(preflightDir, "n4-preflight-report.json");
  const reportState = lstatIfPresent(reportPath);
  if (reportState === null || reportState.isSymbolicLink() || !reportState.isFile()) {
    throw new GateError("preflight_report_invalid");
  }
  try {
    const report = JSON.parse(readFileSync(reportPath, "utf8"));
    if (
      report.verdict !== "READY_FOR_PRIMARY_REVIEW" ||
      report.run_id !== identity.runId ||
      report.manifest_sha256 !== identity.manifestDigest ||
      report.booking_digest !== identity.bookingDigest ||
      report.preflight_digest !== identity.preflightDigest ||
      report.provider_attempts !== 0 ||
      report.tunnel_creations !== 0 ||
      report.network_contacts !== 0
    ) {
      throw new Error("preflight report identity mismatch");
    }
  } catch {
    throw new GateError("preflight_report_invalid");
  }
}

function validateEvidenceDirectory(evidenceDir, mode, identity) {
  const state = lstatIfPresent(evidenceDir);
  if (state === null) return;
  if (state.isSymbolicLink() || !state.isDirectory()) {
    throw new GateError("evidence_dir_invalid");
  }
  const entries = readdirSync(evidenceDir);
  if (entries.length === 0) return;
  if (mode === "preflight") throw new GateError("evidence_dir_not_empty");
  if (entries.length !== 1 || entries[0] !== "preflight") {
    throw new GateError("evidence_dir_not_empty");
  }
  checkExistingPreflightReport(evidenceDir, identity);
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

async function executeGate(parsedOptions) {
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
  validateEvidenceDirectory(evidenceDir, parsedOptions.mode, identity);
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

  if (parsedOptions.mode === "run") {
    validateCellScenario(postValidationBytes, parsedOptions.cell, parsedOptions.scenario);
    return {
      exitCode: 2,
      output: {
        verdict: "BLOCKED",
        reason: "n4_run_not_implemented",
      },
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
