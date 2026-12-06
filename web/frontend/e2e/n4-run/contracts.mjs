// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

const ERROR_CODES = Object.freeze([
  "access_denied",
  "adapter_failed",
  "adapter_contract_invalid",
  "evidence_file_exists",
  "evidence_non_ascii",
  "evidence_path_invalid",
  "evidence_root_invalid",
  "evidence_seal_failed",
  "evidence_write_failed",
  "evidence_secret_field",
  "external_lane_unavailable",
  "external_client_agent_unavailable",
  "real_port_method_unimplemented",
  "tunnel_target_mismatch",
  "host_only_inventory_missing",
  "booking_record_invalid",
  "booking_not_started",
  "booking_expired",
  "booking_sha_mismatch",
  "booking_manifest_mismatch",
  "booking_cell_not_approved",
  "manifest_malformed",
  "manifest_digest_mismatch",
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
  "preflight_schema_invalid",
  "provider_ledger_invalid",
  "provider_budget_refused",
  "python_unavailable",
  "receipt_invalid",
  "result_schema_invalid",
  "run_schema_invalid",
  "scenario_registry_invalid",
  "scenario_driver_missing",
  "teardown_schema_invalid",
  "duplicate_result_row",
  "unexpected_side_effect",
  "recovery_unproven",
  "revoke_unproven",
]);
const ERROR_CODE_SET = new Set(ERROR_CODES);
const RESULT_FIELDS = Object.freeze([
  "cell",
  "scenario",
  "party_shape",
  "seed_identity",
  "client",
  "external_network_proof",
  "assertions",
]);
const CLIENT_FIELDS = Object.freeze([
  "os",
  "os_version",
  "browser",
  "browser_version",
]);
const EXTERNAL_PROOF_FIELDS = Object.freeze([
  "client_egress_sha256",
  "host_egress_sha256",
  "host_lan_cidrs",
  "client_routes_avoid_host_lan",
  "route_evidence_sha256",
  "operator_attests_different_network",
  "client_target_hostname",
  "request_scheme",
  "observed_at_utc",
  "dns_a_records",
  "dns_aaaa_records",
  "tls_chain_valid",
  "tls_hostname_match",
  "tls_certificate_valid",
  "certificate_fingerprint_sha256",
  "hosts_file_override_absent",
  "os_proxy_override_absent",
  "browser_proxy_override_absent",
  "request_target_not_local_or_private",
  "no_direct_route_to_host_lan",
  "host_access_only_configured_ingress",
  "host_access_record_sha256",
  "forwarded_client_ip_headers_trusted",
]);
const ACTION_RECEIPT_FIELDS = Object.freeze([
  "accepted",
  "applied",
  "duplicate",
  "busy",
  "revision_after",
  "mutation_count_after",
]);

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
 * - issuePlayerAccess(slot) and issueInvalidAccess() return opaque credential
 *   handles; their secret values remain inside the adapter.
 * - seedCanaries({ partyShape }) seeds private markers and returns an opaque
 *   CanaryHandle; marker values never cross the adapter boundary.
 * - snapshot() returns canonical read-only state and receipts.
 * - submitHostAction({ action, requestId }) returns a SubmissionReceipt.
 * - revokeSharing() returns a boolean proving whether gate-owned sharing was
 *   revoked; clients may reject snapshot() with N4RunError("access_denied").
 * - restartOwnedServer() returns the new owned server instance identity.
 * - cutAckNextSubmission() arms one acknowledgement cut on the owned host.
 * - stopOwned() returns stop and port-release observations for owned processes.
 *
 * TunnelController method contracts:
 * - start({ host, runId }) starts only the tunnel owned by this run and returns
 *   a public URL descriptor kept out of evidence.
 * - companionStatus() returns bounded companion readiness and identity checks.
 * - interruptOwnedCompanion({ maxSeconds }) interrupts only the positively
 *   identified companion and returns a bounded interruption observation.
 * - waitRecovered({ deadlineMonotonic }) returns the recovery observation.
 * - stopOwned() stops only this run's tunnel resources.
 * - provePublicUrlUnreachable({ hostname }) returns bounded proof metadata.
 *
 * PlayerClient method contracts:
 * - identity() returns OS/browser names and exact versions for the client lane.
 * - login(url, credentialHandle) returns { accepted, status }.
 * - snapshot() returns the client's read-only canonical projection.
 * - selectPc({ characterKey }) selects one party character.
 * - submit({ action, requestId }) returns a SubmissionReceipt. A provider-call
 *   receipt additionally has cost_cents (integer or "unknown").
 * - reconnect() returns the authoritative reconnect observation.
 * - attemptStaleSession({ priorIdentity }) and attemptStaleAsset({ priorIdentity })
 *   return bounded stale-identity outcomes without exposing prior identities.
 * - probeHostOnlySurface({ operation }) returns the closed "denied" token on
 *   denial; all other outcomes are not-denied observations.
 * - scanSnapshotCanaries({ canaryHandle }) returns a boolean computed inside
 *   the adapter without returning snapshot payloads or marker values.
 * - collectBroadcasts({ canaryHandle }) returns only { sha256, count,
 *   canary_found }; raw broadcasts and marker values never leave the adapter.
 * - probeUnsafeRendering() returns the closed "rejected" or "rendered" token.
 * - disconnect() disconnects this client without controlling the host.
 * - exportBundle({ rows }) returns only redacted, row-scoped evidence,
 *   including external_network_proof.
 *
 * ProviderLedger method contracts:
 * - reserve({ host, scenario, task, maxCostCents }) returns a grant or a closed
 *   denial decision before dispatch.
 * - record(reservation, receipt) records one completed attempt without secrets;
 *   unknown/malformed cost is charged at reservation.maxCostCents.
 * - totals() returns attempts, known cost, and unknown-cost count.
 *
 * ExternalClientHandoff method contract:
 * - requestLane({ host, client, scenario, partyShape }) requests one external
 *   operator lane; returns { client, url } and never credentials.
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
    "issuePlayerAccess",
    "issueInvalidAccess",
    "seedCanaries",
    "snapshot",
    "submitHostAction",
    "revokeSharing",
    "restartOwnedServer",
    "cutAckNextSubmission",
    "stopOwned",
  ]),
  TunnelController: freezeContract("Owned tunnel lifecycle and recovery.", [
    "start",
    "companionStatus",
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
    "attemptStaleSession",
    "attemptStaleAsset",
    "probeHostOnlySurface",
    "scanSnapshotCanaries",
    "collectBroadcasts",
    "probeUnsafeRendering",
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
 * @property {string} session_epoch_hash
 * @property {string} active_character_hash
 * @property {"idle"|"processing"|"busy"} processing_state
 * @property {string} event_order_hash
 * @property {number} mutation_count
 * @property {number} roster_count
 *
 * @typedef {CanonicalSnapshot} ClientSnapshot
 *
 * @typedef {object} CredentialHandle
 * @property {"credential-handle"} kind
 * @property {string} handle
 *
 * @typedef {object} CanaryHandle
 * @property {"canary-handle"} kind
 * @property {string} handle
 *
 * @typedef {object} SubmissionReceipt
 * @property {boolean} accepted
 * @property {boolean} applied
 * @property {boolean} duplicate
 * @property {boolean} busy
 * @property {number} revision_after
 * @property {number} mutation_count_after
 *
 * @typedef {SubmissionReceipt & {cost_cents: number|"unknown"}} ProviderCallReceipt
 *
 * @typedef {object} AssertionRow
 * @property {string} id
 * @property {string} expected
 * @property {string} observed
 * @property {"ok"|"fail"} verdict
 *
 * @typedef {object} ScenarioResult
 * @property {string} cell
 * @property {string} scenario
 * @property {"1pc"|"4pc"} party_shape
 * @property {{fixture_id: string, sha256: string}} seed_identity
 * @property {{os: string, os_version: string, browser: string, browser_version: string}} client
 * @property {Record<string, unknown>} external_network_proof
 * @property {AssertionRow[]} assertions
 * @property {object=} failure_injection
 *
 * @typedef {object} RowIdentity
 * @property {string} host
 * @property {string} client
 * @property {string} scenario
 * @property {"1pc"|"4pc"} partyShape
 *
 * @typedef {object} ReservationDecision
 * @property {boolean} granted
 * @property {string=} reservationId
 * @property {"cap_attempts"|"cap_cost"=} reason
 *
 * @typedef {object} Reservation
 * @property {string} reservationId
 * @property {number} maxCostCents
 *
 * @typedef {ProviderCallReceipt} ProviderReceipt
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
  if (!isRecord(value)) return false;
  const ownKeys = Reflect.ownKeys(value);
  if (ownKeys.length !== keys.length ||
      ownKeys.some((key) => typeof key !== "string") ||
      ownKeys.sort().join("\0") !== [...keys].sort().join("\0")) {
    return false;
  }
  return keys.every((key) => {
    const descriptor = Object.getOwnPropertyDescriptor(value, key);
    return descriptor !== undefined &&
      Object.hasOwn(descriptor, "value") &&
      descriptor.enumerable === true;
  });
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

function isTextList(value, pattern = /^[\x20-\x7e]+$/) {
  return Array.isArray(value) &&
    value.every((item) =>
      typeof item === "string" &&
      item.length > 0 &&
      item.length <= 2048 &&
      pattern.test(item)
    );
}

function isDigestMap(value) {
  return isRecord(value) &&
    Object.entries(value).every(([key, digest]) => isText(key) && isDigest(digest));
}

function isRequestId(value) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= 128 &&
    /^[\x20-\x7e]+$/.test(value);
}

function isFailureInjectionSnapshot(value) {
  return hasExactKeys(value, [
    "healthy",
    "request_receipts",
    "pending_request_ids",
    "client_build_id",
    "asset_identity",
    "event_cursor",
  ]) &&
    typeof value.healthy === "boolean" &&
    Array.isArray(value.request_receipts) &&
    value.request_receipts.every((receipt) =>
      hasExactKeys(receipt, [
        "request_id",
        "request_count",
        "receipt_count",
        "applied_count",
        "mutation_count",
        "duplicate_count",
      ]) &&
      isRequestId(receipt.request_id) &&
      [
        receipt.request_count,
        receipt.receipt_count,
        receipt.applied_count,
        receipt.mutation_count,
        receipt.duplicate_count,
      ].every(isCounter)
    ) &&
    Array.isArray(value.pending_request_ids) &&
    value.pending_request_ids.every(isRequestId) &&
    isText(value.client_build_id) &&
    isText(value.asset_identity) &&
    isCounter(value.event_cursor);
}

function isAssertionRow(value) {
  return hasExactKeys(value, ["id", "expected", "observed", "verdict"]) &&
    isText(value.id) &&
    isText(value.expected) &&
    isText(value.observed) &&
    (value.verdict === "ok" || value.verdict === "fail");
}

export function isExternalNetworkProof(value) {
  return hasExactKeys(value, EXTERNAL_PROOF_FIELDS) &&
    isDigest(value.client_egress_sha256) &&
    isDigest(value.host_egress_sha256) &&
    isTextList(value.host_lan_cidrs, /^[0-9a-fA-F:.]+\/\d{1,3}$/) &&
    value.host_lan_cidrs.length > 0 &&
    value.client_routes_avoid_host_lan === true &&
    isDigest(value.route_evidence_sha256) &&
    value.operator_attests_different_network === true &&
    typeof value.client_target_hostname === "string" &&
    /^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$/.test(
      value.client_target_hostname,
    ) &&
    !value.client_target_hostname.includes("..") &&
    value.client_target_hostname !== "localhost" &&
    !value.client_target_hostname.endsWith(".localhost") &&
    !value.client_target_hostname.endsWith(".invalid") &&
    !value.client_target_hostname.endsWith(".local") &&
    value.request_scheme === "https" &&
    typeof value.observed_at_utc === "string" &&
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(
      value.observed_at_utc,
    ) &&
    isTextList(value.dns_a_records, /^[0-9.]+$/) &&
    value.dns_a_records.length > 0 &&
    isTextList(value.dns_aaaa_records, /^[0-9a-fA-F:]+$/) &&
    value.dns_aaaa_records.length > 0 &&
    value.tls_chain_valid === true &&
    value.tls_hostname_match === true &&
    value.tls_certificate_valid === true &&
    isDigest(value.certificate_fingerprint_sha256) &&
    value.hosts_file_override_absent === true &&
    value.os_proxy_override_absent === true &&
    value.browser_proxy_override_absent === true &&
    value.request_target_not_local_or_private === true &&
    value.no_direct_route_to_host_lan === true &&
    value.host_access_only_configured_ingress === true &&
    isDigest(value.host_access_record_sha256) &&
    value.forwarded_client_ip_headers_trusted === false;
}

export function isCanonicalSnapshot(value) {
  const snapshotFields = [
    "party_sha256",
    "character_sha256s",
    "encounter_sha256s",
    "receipts",
    "revisions",
    "instance_id",
    "session_epoch_hash",
    "active_character_hash",
    "processing_state",
    "event_order_hash",
    "mutation_count",
    "roster_count",
  ];
  if (!hasExactKeys(value, snapshotFields) &&
      !hasExactKeys(value, [...snapshotFields, "failure_injection"])) {
    return false;
  }
  return (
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
    value.receipts.every((receipt, index) =>
      index === 0 ||
      receipt.event_cursor > value.receipts[index - 1].event_cursor
    ) &&
    hasExactKeys(value.revisions, [
      "active_character_revision",
      "party_revision",
      "encounter_revision",
    ]) &&
    Object.values(value.revisions).every(isCounter) &&
    isText(value.instance_id) &&
    isDigest(value.session_epoch_hash) &&
    isDigest(value.active_character_hash) &&
    ["idle", "processing", "busy"].includes(value.processing_state) &&
    isDigest(value.event_order_hash) &&
    isCounter(value.mutation_count) &&
    Number.isSafeInteger(value.roster_count) &&
    value.roster_count > 0 &&
    (!Object.hasOwn(value, "failure_injection") ||
      isFailureInjectionSnapshot(value.failure_injection))
  );
}

export function isCredentialHandle(value) {
  return hasExactKeys(value, ["kind", "handle"]) &&
    Object.isFrozen(value) &&
    value.kind === "credential-handle" &&
    isText(value.handle);
}

export function isCanaryHandle(value) {
  return hasExactKeys(value, ["kind", "handle"]) &&
    Object.isFrozen(value) &&
    value.kind === "canary-handle" &&
    isText(value.handle);
}

export function isBroadcastSummary(value) {
  return hasExactKeys(value, ["sha256", "count", "canary_found"]) &&
    isDigest(value.sha256) &&
    isCounter(value.count) &&
    typeof value.canary_found === "boolean";
}

export function isLoginResult(value) {
  return hasExactKeys(value, ["accepted", "status"]) &&
    typeof value.accepted === "boolean" &&
    Number.isSafeInteger(value.status) &&
    value.status >= 100 &&
    value.status <= 599;
}

function isSubmissionReceiptBase(value) {
  return hasExactKeys(value, ACTION_RECEIPT_FIELDS) &&
    typeof value.accepted === "boolean" &&
    typeof value.applied === "boolean" &&
    typeof value.duplicate === "boolean" &&
    typeof value.busy === "boolean" &&
    isCounter(value.revision_after) &&
    isCounter(value.mutation_count_after);
}

export function isSubmissionReceipt(value) {
  return isSubmissionReceiptBase(value);
}

export function isProviderCallReceipt(value) {
  return isRecord(value) &&
    hasExactKeys(value, [...ACTION_RECEIPT_FIELDS, "cost_cents"]) &&
    ACTION_RECEIPT_FIELDS.every((key) => {
      const descriptor = Object.getOwnPropertyDescriptor(value, key);
      return descriptor && Object.hasOwn(descriptor, "value");
    }) &&
    isSubmissionReceiptBase(Object.fromEntries(
      ACTION_RECEIPT_FIELDS.map((key) => [key, value[key]]),
    )) &&
    (value.cost_cents === "unknown" || isCounter(value.cost_cents));
}

const RESERVATION_DENIAL_REASONS = Object.freeze([
  "cap_attempts",
  "cap_cost",
]);

export function isReservationDecision(value) {
  if (!isRecord(value) || typeof value.granted !== "boolean") return false;
  if (value.granted) {
    return hasExactKeys(value, ["granted", "reservationId"]) &&
      isText(value.reservationId);
  }
  return hasExactKeys(value, ["granted", "reason"]) &&
    RESERVATION_DENIAL_REASONS.includes(value.reason);
}

export function isScenarioResult(value) {
  const failureInjectionScenario =
    isRecord(value) && (value.scenario === "S5" || value.scenario === "S6");
  const expectedFields = failureInjectionScenario
    ? [...RESULT_FIELDS, "failure_injection"]
    : RESULT_FIELDS;
  return hasExactKeys(value, expectedFields) &&
    isText(value.cell) &&
    /^S[1-8]$/.test(value.scenario) &&
    (value.party_shape === "1pc" || value.party_shape === "4pc") &&
    hasExactKeys(value.seed_identity, ["fixture_id", "sha256"]) &&
    isText(value.seed_identity.fixture_id) &&
    isDigest(value.seed_identity.sha256) &&
    hasExactKeys(value.client, CLIENT_FIELDS) &&
    CLIENT_FIELDS.every((key) =>
      isText(value.client[key])
    ) &&
    isExternalNetworkProof(value.external_network_proof) &&
    Array.isArray(value.assertions) &&
    value.assertions.length > 0 &&
    value.assertions.every(isAssertionRow) &&
    new Set(value.assertions.map((row) => row.id)).size ===
      value.assertions.length &&
    (!failureInjectionScenario ||
      isFailureInjectionRecord(value.failure_injection, value.scenario));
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
  return isReservationDecision(value);
}

export function isProviderReceipt(value) {
  return isProviderCallReceipt(value);
}

export function isLedgerTotals(value) {
  return hasExactKeys(value, ["attempts", "cost_cents", "unknown_cost_count"]) &&
    isCounter(value.attempts) &&
    isCounter(value.cost_cents) &&
    isCounter(value.unknown_cost_count);
}

const COLLECTOR_HOST_LANES = Object.freeze(["linux-arm64", "macos-arm64"]);
const PROVIDER_ATTEMPT_FIELDS = Object.freeze([
  "host",
  "scenario",
  "task",
  "attempt",
  "model",
  "provider",
  "retry_or_fallback",
  "cost_cents",
]);
const TEARDOWN_FIELDS = Object.freeze([
  "owned_processes_stopped",
  "port_8360_free",
  "port_8370_free",
  "public_url_unreachable",
  "public_url_unreachable_proof_sha256",
  "port_8357_touched",
  "gate_identity_revoked_or_deleted",
  "redacted_evidence_retained",
]);
const RUN_PART_FIELDS = Object.freeze([
  "run_id",
  "source_sha",
  "manifest_sha256",
  "booking_digest",
  "preflight_digest",
  "host",
  "cell",
  "scenario",
  "started_utc",
  "ended_utc",
  "tunnel_creations",
  "row_status",
]);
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
    hasExactKeys(value, PROVIDER_ATTEMPT_FIELDS) &&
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

export function isRunPartRecord(value) {
  return hasExactKeys(value, RUN_PART_FIELDS) &&
    typeof value.run_id === "string" &&
    RUN_ID_PATTERN.test(value.run_id) &&
    typeof value.source_sha === "string" &&
    /^[a-f0-9]{40}$/.test(value.source_sha) &&
    isDigest(value.manifest_sha256) &&
    isDigest(value.booking_digest) &&
    isDigest(value.preflight_digest) &&
    COLLECTOR_HOST_LANES.includes(value.host) &&
    typeof value.cell === "string" &&
    /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?__[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/.test(
      value.cell,
    ) &&
    value.cell.startsWith(`${value.host}__`) &&
    /^S[1-8]$/.test(value.scenario) &&
    isUtc(value.started_utc) &&
    isUtc(value.ended_utc) &&
    Date.parse(value.ended_utc) >= Date.parse(value.started_utc) &&
    isCounter(value.tunnel_creations) &&
    ["RECORDED", "FAIL", "BLOCKED"].includes(value.row_status);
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

export function isRunPartTeardownRecord(value) {
  return hasExactKeys(value, TEARDOWN_FIELDS) &&
    [
      "owned_processes_stopped",
      "port_8360_free",
      "port_8370_free",
      "public_url_unreachable",
      "port_8357_touched",
      "gate_identity_revoked_or_deleted",
      "redacted_evidence_retained",
    ].every((field) => typeof value[field] === "boolean") &&
    (value.public_url_unreachable
      ? isDigest(value.public_url_unreachable_proof_sha256)
      : value.public_url_unreachable_proof_sha256 === null);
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

export function isFailureInjectionRecord(value, scenario) {
  if (scenario === "S5") {
    return hasExactKeys(value, ["schema", "scenario_id", "interruption"]) &&
      value.schema === "n4-failure-injection.v1" &&
      value.scenario_id === "S5" &&
      isInterruptionRecord(value.interruption);
  }
  if (scenario === "S6") {
    return hasExactKeys(value, [
      "schema",
      "scenario_id",
      "submission_attempt_count",
      "ack_lost_after_admission",
      "committed_before_ack_loss",
      "owned_restart_attempts",
      "instance_identity_changed",
      "session_epoch_changed",
      "stale_session_refused_or_reauth_required",
      "stale_asset_refused_or_reload_required",
    ]) &&
      value.schema === "n4-failure-injection.v1" &&
      value.scenario_id === "S6" &&
      isCounter(value.submission_attempt_count) &&
      isCounter(value.owned_restart_attempts) &&
      typeof value.ack_lost_after_admission === "boolean" &&
      typeof value.committed_before_ack_loss === "boolean" &&
      typeof value.instance_identity_changed === "boolean" &&
      typeof value.session_epoch_changed === "boolean" &&
      typeof value.stale_session_refused_or_reauth_required === "boolean" &&
      typeof value.stale_asset_refused_or_reload_required === "boolean";
  }
  return false;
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
