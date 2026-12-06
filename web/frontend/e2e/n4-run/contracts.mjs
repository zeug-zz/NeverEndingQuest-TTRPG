// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

const ERROR_CODES = Object.freeze([
  "adapter_contract_invalid",
  "evidence_file_exists",
  "evidence_non_ascii",
  "evidence_path_invalid",
  "evidence_root_invalid",
  "evidence_seal_failed",
  "evidence_write_failed",
  "evidence_secret_field",
  "preflight_schema_invalid",
  "provider_ledger_invalid",
  "python_unavailable",
  "result_schema_invalid",
  "run_schema_invalid",
  "scenario_registry_invalid",
  "teardown_schema_invalid",
  "duplicate_result_row",
  "unexpected_side_effect",
]);
const ERROR_CODE_SET = new Set(ERROR_CODES);

export class N4RunError extends Error {
  constructor(code) {
    if (!ERROR_CODE_SET.has(code)) {
      throw new TypeError("N4RunError requires a closed code.");
    }
    super(code);
    this.name = "N4RunError";
    this.code = code;
  }
}

function freezeContract(description, methods) {
  return Object.freeze({
    description,
    methods: Object.freeze([...methods]),
  });
}

/**
 * Injectable boundaries for future N4 scenario drivers.
 *
 * HostController method contracts:
 * - prepareIsolatedCopy({ runId, host, partyShape, fixtureId }) returns
 *   { fixtureId, seedSha256 }; it prepares only the gate-owned copy.
 * - start({ host, port, openBrowser }) returns { instanceId } for the owned
 *   server; openBrowser is always false in this gate.
 * - startSharing({ host }) returns a private handoff descriptor and never
 *   persists the invitation or credential in evidence.
 * - snapshot() returns canonical read-only state and receipts.
 * - submitHostAction({ action, requestKey }) submits one host-owned action.
 * - revokeSharing() returns whether gate-owned sharing was revoked.
 * - restartOwnedServer() returns the new owned server instance identity.
 * - stopOwned() returns stop and port-release observations for owned processes.
 *
 * TunnelController method contracts:
 * - start({ host, runId }) starts only the tunnel owned by this run and returns
 *   a public URL descriptor kept out of evidence.
 * - interruptOwnedCompanion({ maxSeconds }) interrupts only the positively
 *   identified companion and returns a bounded interruption observation.
 * - waitRecovered({ deadlineMonotonic }) returns the recovery observation.
 * - stopOwned() stops only this run's tunnel resources.
 * - provePublicUrlUnreachable({ hostname }) returns bounded proof metadata.
 *
 * PlayerClient method contracts:
 * - identity() returns OS/browser names and exact versions for the client lane.
 * - login({ credential, attemptKind }) returns status and a redacted outcome.
 * - snapshot() returns the client's read-only canonical projection.
 * - selectPc({ characterKey }) selects one party character.
 * - submit({ action, requestKey }) submits one player action and returns a
 *   receipt observation.
 * - reconnect() returns the authoritative reconnect observation.
 * - probeHostOnlySurface({ operation }) returns the access-control outcome.
 * - disconnect() disconnects this client without controlling the host.
 * - exportBundle({ rows }) returns only redacted, row-scoped evidence.
 *
 * ProviderLedger method contracts:
 * - reserve({ host, scenario, task, model, provider, maxCostCents }) reserves
 *   budget before dispatch and returns a Reservation.
 * - record(ProviderReceipt) records one completed attempt without secrets.
 * - totals() returns attempts, known cost, and unknown-cost count.
 *
 * ExternalClientHandoff method contract:
 * - requestLane({ host, client, scenario, partyShape }) requests one external
 *   operator lane; the returned descriptor must not contain credentials.
 *
 * EvidenceSink method contracts:
 * - writePreflight(PreflightReport) writes preflight/n4-preflight-report.json.
 * - writeResult(RowIdentity, ScenarioResult) writes one immutable collector row.
 * - writeProviderLedger(CollectorLedgerAttempt[]) writes provider/ledger.json.
 * - writeRun(runRecord) writes the exact collector run.json contract.
 * - writeTeardown(teardownRecord) writes the exact collector teardown contract.
 * - seal() writes and verifies top-level SHA256SUMS.
 *
 * Clock method contracts:
 * - nowUtc() returns an ISO UTC observation time.
 * - monotonic() returns nonnegative monotonic seconds.
 * - sleep(seconds) advances the supplied clock; test fakes never sleep in real
 *   time.
 */
export const ADAPTER_CONTRACTS = Object.freeze({
  HostController: freezeContract("Owned host lifecycle and canonical state.", [
    "prepareIsolatedCopy",
    "start",
    "startSharing",
    "snapshot",
    "submitHostAction",
    "revokeSharing",
    "restartOwnedServer",
    "stopOwned",
  ]),
  TunnelController: freezeContract("Owned tunnel lifecycle and recovery.", [
    "start",
    "interruptOwnedCompanion",
    "waitRecovered",
    "stopOwned",
    "provePublicUrlUnreachable",
  ]),
  PlayerClient: freezeContract("One external player's protocol observations.", [
    "identity",
    "login",
    "snapshot",
    "selectPc",
    "submit",
    "reconnect",
    "probeHostOnlySurface",
    "disconnect",
    "exportBundle",
  ]),
  ProviderLedger: freezeContract("Provider budget reservations and receipts.", [
    "reserve",
    "record",
    "totals",
  ]),
  ExternalClientHandoff: freezeContract("External operator lane handoff.", [
    "requestLane",
  ]),
  EvidenceSink: freezeContract("Immutable collector-layout evidence writes.", [
    "writePreflight",
    "writeResult",
    "writeProviderLedger",
    "writeRun",
    "writeTeardown",
    "seal",
  ]),
  Clock: freezeContract("Injected UTC and virtual monotonic time.", [
    "nowUtc",
    "monotonic",
    "sleep",
  ]),
});

/**
 * @typedef {object} CanonicalReceipt
 * @property {string} receipt_sha256
 * @property {number} event_cursor
 * @property {number} revision
 *
 * @typedef {object} CanonicalSnapshot
 * @property {string} party_sha256
 * @property {Record<string, string>} character_sha256s
 * @property {Record<string, string>} encounter_sha256s
 * @property {CanonicalReceipt[]} receipts
 * @property {{active_character_revision: number, party_revision: number, encounter_revision: number}} revisions
 * @property {string} instance_id
 *
 * @typedef {object} AssertionRow
 * @property {string} id
 * @property {string} expected
 * @property {string} observed
 * @property {"ok"|"failed"} verdict
 *
 * @typedef {object} ScenarioResult
 * @property {string} cell
 * @property {string} scenario
 * @property {"1pc"|"4pc"} party_shape
 * @property {{fixture_id: string, sha256: string}} seed_identity
 * @property {{os: string, os_version: string, browser: string, browser_version: string}} client
 * @property {Record<string, unknown>} external_network_proof
 * @property {AssertionRow[]} assertions
 *
 * @typedef {object} RowIdentity
 * @property {string} host
 * @property {string} client
 * @property {string} scenario
 * @property {"1pc"|"4pc"} partyShape
 *
 * @typedef {object} Reservation
 * @property {string} reservation_id
 * @property {string} host
 * @property {string} scenario
 * @property {string} task
 * @property {number} attempt
 * @property {string} model
 * @property {string} provider
 * @property {number} max_cost_cents
 *
 * @typedef {object} ProviderReceipt
 * @property {string} reservation_id
 * @property {string} host
 * @property {string} scenario
 * @property {string} task
 * @property {number} attempt
 * @property {string} model
 * @property {string} provider
 * @property {boolean} retry_or_fallback
 * @property {number|"unknown"} cost_cents
 *
 * @typedef {object} CollectorLedgerAttempt
 * @property {string} host
 * @property {string} scenario
 * @property {string} task
 * @property {number} attempt
 * @property {string} model
 * @property {string} provider
 * @property {boolean} retry_or_fallback
 * @property {number|"unknown"} cost_cents
 *
 * @typedef {object} LedgerTotals
 * @property {number} attempts
 * @property {number} cost_cents
 * @property {number} unknown_cost_count
 *
 * @typedef {object} InterruptionRecord
 * @property {number|null} start
 * @property {number|null} end
 * @property {number|null} seconds
 * @property {number} effective_cap_seconds
 * @property {string|null} pid_identity_hash
 * @property {Array<{observation: number, matching_candidates: number, result: string, identity_hash: string|null}>} target_checks
 * @property {boolean} signal_sent
 *
 * @typedef {object} PreflightReport
 * @property {string} run_id
 * @property {string} manifest_sha256
 * @property {string} booking_digest
 * @property {string} preflight_digest
 * @property {{git_sha: string, git_worktree_state: string, git_worktree_clean: boolean}} source_identity
 * @property {number} provider_attempts
 * @property {number} tunnel_creations
 * @property {number} network_contacts
 * @property {Array<{id: string, expected: string, observed: unknown, verdict: string}>} checks
 * @property {string} verdict
 *
 * @typedef {object} RunRecord
 * @property {string} run_id
 * @property {string} source_sha
 * @property {boolean} clean_tree
 * @property {string} manifest_sha256
 * @property {string} booking_digest
 * @property {string} preflight_digest
 * @property {string} started_utc
 * @property {string} ended_utc
 * @property {string[]} host_lanes
 * @property {Record<string, number>} tunnel_creations
 *
 * @typedef {object} TeardownRecord
 * @property {boolean} owned_processes_stopped
 * @property {boolean} port_8360_free
 * @property {boolean} port_8370_free
 * @property {boolean} public_url_unreachable
 * @property {string} public_url_unreachable_proof_sha256
 * @property {boolean} port_8357_touched
 * @property {boolean} gate_identity_revoked_or_deleted
 * @property {boolean} redacted_evidence_retained
 */

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function hasExactKeys(value, keys) {
  return isRecord(value) &&
    Object.keys(value).sort().join("\0") === [...keys].sort().join("\0");
}

function isText(value) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= 2048 &&
    /^[\x20-\x7e]+$/.test(value);
}

function isDigest(value) {
  return typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
}

function isCounter(value) {
  return Number.isSafeInteger(value) && value >= 0;
}

function isDigestMap(value) {
  return isRecord(value) &&
    Object.entries(value).every(([key, digest]) => isText(key) && isDigest(digest));
}

function isAssertionRow(value) {
  return hasExactKeys(value, ["id", "expected", "observed", "verdict"]) &&
    isText(value.id) &&
    isText(value.expected) &&
    isText(value.observed) &&
    (value.verdict === "ok" || value.verdict === "failed");
}

export function isCanonicalSnapshot(value) {
  return hasExactKeys(value, [
    "party_sha256",
    "character_sha256s",
    "encounter_sha256s",
    "receipts",
    "revisions",
    "instance_id",
  ]) &&
    isDigest(value.party_sha256) &&
    isDigestMap(value.character_sha256s) &&
    isDigestMap(value.encounter_sha256s) &&
    Array.isArray(value.receipts) &&
    value.receipts.every((receipt) =>
      hasExactKeys(receipt, ["receipt_sha256", "event_cursor", "revision"]) &&
      isDigest(receipt.receipt_sha256) &&
      isCounter(receipt.event_cursor) &&
      isCounter(receipt.revision)
    ) &&
    hasExactKeys(value.revisions, [
      "active_character_revision",
      "party_revision",
      "encounter_revision",
    ]) &&
    Object.values(value.revisions).every(isCounter) &&
    isText(value.instance_id);
}

export function isScenarioResult(value) {
  return isRecord(value) &&
    ["cell", "scenario", "party_shape", "seed_identity", "client",
      "external_network_proof", "assertions"].every((key) =>
      Object.hasOwn(value, key)
    ) &&
    isText(value.cell) &&
    /^S[1-8]$/.test(value.scenario) &&
    (value.party_shape === "1pc" || value.party_shape === "4pc") &&
    isRecord(value.seed_identity) &&
    isText(value.seed_identity.fixture_id) &&
    isDigest(value.seed_identity.sha256) &&
    isRecord(value.client) &&
    ["os", "os_version", "browser", "browser_version"].every((key) =>
      isText(value.client[key])
    ) &&
    isRecord(value.external_network_proof) &&
    Array.isArray(value.assertions) &&
    value.assertions.length > 0 &&
    value.assertions.every(isAssertionRow);
}

export function isRowIdentity(value) {
  return hasExactKeys(value, ["host", "client", "scenario", "partyShape"]) &&
    typeof value.host === "string" &&
    /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/.test(value.host) &&
    typeof value.client === "string" &&
    /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/.test(value.client) &&
    typeof value.scenario === "string" &&
    /^S[1-8]$/.test(value.scenario) &&
    (value.partyShape === "1pc" || value.partyShape === "4pc");
}

export function isReservation(value) {
  return hasExactKeys(value, [
    "reservation_id",
    "host",
    "scenario",
    "task",
    "attempt",
    "model",
    "provider",
    "max_cost_cents",
  ]) &&
    isText(value.reservation_id) &&
    isText(value.host) &&
    /^S[1-8]$/.test(value.scenario) &&
    isText(value.task) &&
    Number.isSafeInteger(value.attempt) &&
    value.attempt > 0 &&
    isText(value.model) &&
    isText(value.provider) &&
    isCounter(value.max_cost_cents);
}

export function isProviderReceipt(value) {
  return hasExactKeys(value, [
    "reservation_id",
    "host",
    "scenario",
    "task",
    "attempt",
    "model",
    "provider",
    "retry_or_fallback",
    "cost_cents",
  ]) &&
    isText(value.reservation_id) &&
    isText(value.host) &&
    /^S[1-8]$/.test(value.scenario) &&
    isText(value.task) &&
    Number.isSafeInteger(value.attempt) &&
    value.attempt > 0 &&
    isText(value.model) &&
    isText(value.provider) &&
    typeof value.retry_or_fallback === "boolean" &&
    (value.cost_cents === "unknown" || isCounter(value.cost_cents));
}

export function isLedgerTotals(value) {
  return hasExactKeys(value, ["attempts", "cost_cents", "unknown_cost_count"]) &&
    isCounter(value.attempts) &&
    isCounter(value.cost_cents) &&
    isCounter(value.unknown_cost_count);
}

const COLLECTOR_HOST_LANES = Object.freeze(["linux-arm64", "macos-arm64"]);
const RUN_ID_PATTERN =
  /^n4-20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3])[0-5]\d[0-5]\dZ-[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/;
const UTC_PATTERN =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;

function isUtc(value) {
  if (typeof value !== "string" || !UTC_PATTERN.test(value)) return false;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) &&
    new Date(timestamp).toISOString().replace(".000Z", "Z") === value;
}

function isCollectorLedgerAttempt(value) {
  return isRecord(value) &&
    isText(value.host) &&
    COLLECTOR_HOST_LANES.includes(value.host) &&
    typeof value.scenario === "string" &&
    /^S[1-8]$/.test(value.scenario) &&
    isText(value.task) &&
    Number.isSafeInteger(value.attempt) &&
    value.attempt > 0 &&
    isText(value.model) &&
    isText(value.provider) &&
    typeof value.retry_or_fallback === "boolean" &&
    (value.cost_cents === "unknown" || isCounter(value.cost_cents));
}

export function isProviderLedger(value) {
  return hasExactKeys(value, ["attempts"]) &&
    Array.isArray(value.attempts) &&
    value.attempts.every(isCollectorLedgerAttempt);
}

export function isPreflightReport(value) {
  const required = [
    "run_id",
    "manifest_sha256",
    "booking_digest",
    "preflight_digest",
    "source_identity",
    "provider_attempts",
    "tunnel_creations",
    "network_contacts",
    "checks",
    "verdict",
  ];
  if (!isRecord(value) || !required.every((key) => Object.hasOwn(value, key))) {
    return false;
  }
  const source = value.source_identity;
  const checks = value.checks;
  if (!isRecord(source) ||
      typeof source.git_sha !== "string" ||
      !/^[a-f0-9]{40}$/.test(source.git_sha) ||
      source.git_worktree_state !== "clean" ||
      source.git_worktree_clean !== true ||
      !isCounter(value.provider_attempts) ||
      value.provider_attempts !== 0 ||
      !isCounter(value.tunnel_creations) ||
      value.tunnel_creations !== 0 ||
      !isCounter(value.network_contacts) ||
      value.network_contacts !== 0 ||
      value.verdict !== "READY_FOR_PRIMARY_REVIEW" ||
      !Array.isArray(checks)) {
    return false;
  }
  const checkIds = new Set();
  for (const check of checks) {
    if (!isRecord(check) ||
        !isText(check.id) ||
        !Object.hasOwn(check, "expected") ||
        !Object.hasOwn(check, "observed") ||
        check.verdict !== "READY_FOR_PRIMARY_REVIEW" ||
        checkIds.has(check.id)) {
      return false;
    }
    checkIds.add(check.id);
  }
  return [
    "run-id-format",
    "manifest-digest-binding",
    "manifest-freeze-readiness",
    "evidence-directory",
  ].every((id) => checkIds.has(id)) &&
    typeof value.run_id === "string" &&
    RUN_ID_PATTERN.test(value.run_id) &&
    isDigest(value.manifest_sha256) &&
    isDigest(value.booking_digest) &&
    isDigest(value.preflight_digest);
}

export function isRunRecord(value) {
  if (!isRecord(value) ||
      ![
        "run_id",
        "source_sha",
        "clean_tree",
        "manifest_sha256",
        "booking_digest",
        "preflight_digest",
        "started_utc",
        "ended_utc",
        "host_lanes",
        "tunnel_creations",
      ].every((key) => Object.hasOwn(value, key)) ||
      typeof value.run_id !== "string" ||
      !RUN_ID_PATTERN.test(value.run_id) ||
      typeof value.source_sha !== "string" ||
      !/^[a-f0-9]{40}$/.test(value.source_sha) ||
      value.clean_tree !== true ||
      !isDigest(value.manifest_sha256) ||
      !isDigest(value.booking_digest) ||
      !isDigest(value.preflight_digest) ||
      !isUtc(value.started_utc) ||
      !isUtc(value.ended_utc) ||
      Date.parse(value.ended_utc) < Date.parse(value.started_utc) ||
      !Array.isArray(value.host_lanes)) {
    return false;
  }
  const lanes = value.host_lanes;
  if (lanes.some((lane) => typeof lane !== "string") ||
      new Set(lanes).size !== lanes.length ||
      [...lanes].sort().join("\0") !== [...COLLECTOR_HOST_LANES].sort().join("\0") ||
      !isRecord(value.tunnel_creations) ||
      Object.keys(value.tunnel_creations).sort().join("\0") !==
        [...COLLECTOR_HOST_LANES].sort().join("\0")) {
    return false;
  }
  return Object.values(value.tunnel_creations).every(isCounter);
}

export function isTeardownRecord(value) {
  return isRecord(value) &&
    value.owned_processes_stopped === true &&
    value.port_8360_free === true &&
    value.port_8370_free === true &&
    value.public_url_unreachable === true &&
    isDigest(value.public_url_unreachable_proof_sha256) &&
    value.port_8357_touched === false &&
    value.gate_identity_revoked_or_deleted === true &&
    value.redacted_evidence_retained === true;
}

export function isInterruptionRecord(value) {
  if (!hasExactKeys(value, [
    "start",
    "end",
    "seconds",
    "effective_cap_seconds",
    "pid_identity_hash",
    "target_checks",
    "signal_sent",
  ])) return false;
  const finiteOrNull = (item) =>
    item === null || (typeof item === "number" && Number.isFinite(item));
  return finiteOrNull(value.start) &&
    finiteOrNull(value.end) &&
    finiteOrNull(value.seconds) &&
    isCounter(value.effective_cap_seconds) &&
    (value.pid_identity_hash === null || isDigest(value.pid_identity_hash)) &&
    Array.isArray(value.target_checks) &&
    value.target_checks.every((check) =>
      hasExactKeys(check, [
        "observation",
        "matching_candidates",
        "result",
        "identity_hash",
      ]) &&
      isCounter(check.observation) &&
      isCounter(check.matching_candidates) &&
      isText(check.result) &&
      (check.identity_hash === null || isDigest(check.identity_hash))
    ) &&
    typeof value.signal_sent === "boolean";
}

/**
 * Validate the exact method set before an adapter is injected into a driver.
 * Prototypes and extra own properties are rejected so inherited or accidental
 * methods cannot expand a side-effect boundary.
 *
 * @param {keyof typeof ADAPTER_CONTRACTS} name
 * @param {unknown} impl
 * @returns {object}
 */
export function assertAdapter(name, impl) {
  const contract = ADAPTER_CONTRACTS[name];
  if (!contract || !isRecord(impl) ||
      (Object.getPrototypeOf(impl) !== Object.prototype &&
        Object.getPrototypeOf(impl) !== null)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const ownKeys = Reflect.ownKeys(impl);
  if (ownKeys.some((key) => typeof key !== "string") ||
      ownKeys.length !== contract.methods.length ||
      ownKeys.some((key) => !contract.methods.includes(key)) ||
      contract.methods.some((method) => typeof impl[method] !== "function")) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return impl;
}
