// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { randomUUID } from "node:crypto";
import { isIP } from "node:net";
import {
  assertAdapter,
  isCanonicalSnapshot,
  isCredentialHandle,
  isExternalNetworkProof,
  isLedgerTotals,
  isLoginResult,
  isProviderCallReceipt,
  isReservationDecision,
  isScenarioResult,
  isSubmissionReceipt,
  N4RunError,
} from "../contracts.mjs";
import {
  assertScenarioCoverage,
  buildScenarioRegistry,
} from "../scenario-registry.mjs";

const RESULT_KEYS = Object.freeze([
  "cell",
  "scenario",
  "party_shape",
  "seed_identity",
  "client",
  "external_network_proof",
  "assertions",
]);
const FAILURE_INJECTION_RESULT_KEYS = Object.freeze([
  ...RESULT_KEYS,
  "failure_injection",
]);
const CLIENT_KEYS = Object.freeze([
  "os",
  "os_version",
  "browser",
  "browser_version",
]);
const ASSERTION_KEYS = Object.freeze(["id", "expected", "observed", "verdict"]);
const PROOF_KEYS = Object.freeze([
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
const RUN_ID_PATTERN =
  /^n4-20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3])[0-5]\d[0-5]\dZ-[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/;

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, expected) {
  if (!isRecord(value)) return false;
  const keys = Reflect.ownKeys(value);
  if (keys.some((key) => typeof key !== "string")) return false;
  return keys.length === expected.length &&
    keys.sort().join("\0") === [...expected].sort().join("\0") &&
    expected.every((key) => {
      const descriptor = Object.getOwnPropertyDescriptor(value, key);
      return descriptor !== undefined &&
        Object.hasOwn(descriptor, "value") &&
        descriptor.enumerable === true;
    });
}

function dataField(value, key) {
  if (!isRecord(value)) return { present: false, value: undefined };
  const descriptor = Object.getOwnPropertyDescriptor(value, key);
  if (!descriptor || !Object.hasOwn(descriptor, "value")) {
    return { present: false, value: undefined };
  }
  return { present: true, value: descriptor.value };
}

function printableText(value) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= 2048 &&
    /^[\x20-\x7e]+$/.test(value);
}

function asN4Error(error, fallback = "adapter_failed") {
  return error instanceof N4RunError ? error : new N4RunError(fallback);
}

function isPublicHttpsUrl(value) {
  if (!printableText(value)) return false;
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    return false;
  }
  if (parsed.protocol !== "https:" ||
      parsed.username.length > 0 ||
      parsed.password.length > 0) {
    return false;
  }
  const hostname = parsed.hostname.toLowerCase().replace(/\.$/, "");
  if (hostname.length === 0 ||
      hostname === "localhost" ||
      hostname.endsWith(".localhost") ||
      hostname.endsWith(".local") ||
      hostname.endsWith(".lan") ||
      hostname.endsWith(".internal") ||
      hostname.endsWith(".invalid") ||
      hostname.endsWith(".test")) {
    return false;
  }
  if (isIP(hostname) !== 0) return false;
  return hostname.includes(".") &&
    /^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$/.test(hostname) &&
    !hostname.includes("..");
}

function getScenarioId(context) {
  const scenario = context?.scenario;
  const id = typeof scenario === "string" ? scenario : scenario?.id;
  if (typeof id !== "string" || !/^S[1-8]$/.test(id)) {
    throw new N4RunError("scenario_registry_invalid");
  }
  return id;
}

export function getScenarioContext(context, expectedScenario) {
  if (!isRecord(context) ||
      !isRecord(context.manifest) ||
      !isRecord(context.cell) ||
      typeof context.cell.host !== "string" ||
      typeof context.cell.client !== "string" ||
      getScenarioId(context) !== expectedScenario) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const registry = buildScenarioRegistry(context.manifest);
  const coverage = assertScenarioCoverage(context.manifest, context.cell)
    .filter((row) => row.scenario === expectedScenario);
  if (coverage.length === 0) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const scenario = context.manifest.scenarios.find(
    (entry) => entry.id === expectedScenario,
  );
  if (!scenario ||
      !Array.isArray(scenario.assertion_ids) ||
      scenario.assertion_ids.length === 0 ||
      scenario.assertion_ids.some((id) => typeof id !== "string") ||
      new Set(scenario.assertion_ids).size !== scenario.assertion_ids.length) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const partyShapes = coverage.map((row) => row.partyShape);
  if (context.partyShapes !== undefined &&
      (!Array.isArray(context.partyShapes) ||
       [...context.partyShapes].sort().join("\0") !==
         [...partyShapes].sort().join("\0"))) {
    throw new N4RunError("scenario_registry_invalid");
  }
  if (context.partyShape !== undefined &&
      (partyShapes.length !== 1 || context.partyShape !== partyShapes[0])) {
    throw new N4RunError("scenario_registry_invalid");
  }
  if (!isRecord(context.fixture) ||
      context.fixture.fixture_id !==
        context.manifest.seed_identity?.fixture_id ||
      !printableText(context.fixture.fixture_id) ||
      typeof context.fixture.sha256 !== "string" ||
      !/^[a-f0-9]{64}$/.test(context.fixture.sha256)) {
    throw new N4RunError("scenario_registry_invalid");
  }
  return Object.freeze({
    id: expectedScenario,
    scenario,
    partyShapes: Object.freeze(partyShapes),
    assertionIds: Object.freeze([...scenario.assertion_ids]),
    registry: registry[expectedScenario],
  });
}

export function partySize(partyShape) {
  const match = /^([1-9]\d*)pc$/.exec(partyShape);
  if (!match) throw new N4RunError("scenario_registry_invalid");
  const value = Number(match[1]);
  if (!Number.isSafeInteger(value)) {
    throw new N4RunError("scenario_registry_invalid");
  }
  return value;
}

export function runIdFor(context) {
  if (typeof context.runId !== "string" ||
      !RUN_ID_PATTERN.test(context.runId)) {
    throw new N4RunError("scenario_registry_invalid");
  }
  return context.runId;
}

export function assertHostAdapter(context) {
  return assertAdapter("HostController", context.adapters?.HostController);
}

export function assertLaneAdapter(context) {
  return assertAdapter(
    "ExternalClientHandoff",
    context.adapters?.ExternalClientHandoff,
  );
}

export function assertLedgerAdapter(context) {
  return assertAdapter("ProviderLedger", context.adapters?.ProviderLedger);
}

export function assertSinkAdapter(context) {
  return assertAdapter("EvidenceSink", context.adapters?.EvidenceSink);
}

export async function invokeAdapter(adapter, method, ...args) {
  try {
    return await adapter[method](...args);
  } catch (error) {
    throw asN4Error(error);
  }
}

export async function takeHostSnapshot(host) {
  const snapshot = await invokeAdapter(host, "snapshot");
  if (!isCanonicalSnapshot(snapshot)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return snapshot;
}

export async function takeClientSnapshot(client) {
  const snapshot = await invokeAdapter(client, "snapshot");
  if (!isCanonicalSnapshot(snapshot)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return snapshot;
}

export async function requestLaneClient(context, scenario, partyShape, resources) {
  const lane = assertLaneAdapter(context);
  let descriptor;
  try {
    descriptor = await lane.requestLane({
      host: context.cell.host,
      client: context.cell.client,
      scenario,
      partyShape,
    });
  } catch {
    throw new N4RunError("external_lane_unavailable");
  }
  const clientDescriptor = isRecord(descriptor)
    ? Object.getOwnPropertyDescriptor(descriptor, "client")
    : null;
  let client;
  if (clientDescriptor && Object.hasOwn(clientDescriptor, "value")) {
    client = assertAdapter("PlayerClient", clientDescriptor.value);
    resources.clients.push(client);
  }
  const urlDescriptor = isRecord(descriptor)
    ? Object.getOwnPropertyDescriptor(descriptor, "url")
    : null;
  if (!exactKeys(descriptor, ["client", "url"]) ||
      !client ||
      !urlDescriptor ||
      !Object.hasOwn(urlDescriptor, "value") ||
      !isPublicHttpsUrl(urlDescriptor.value)) {
    throw new N4RunError("external_lane_unavailable");
  }
  return Object.freeze({ client, url: urlDescriptor.value });
}

export async function clientIdentity(client) {
  const identity = await invokeAdapter(client, "identity");
  if (!exactKeys(identity, CLIENT_KEYS) ||
      CLIENT_KEYS.some((key) => !printableText(identity[key]))) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return Object.freeze({
    os: identity.os,
    os_version: identity.os_version,
    browser: identity.browser,
    browser_version: identity.browser_version,
  });
}

export function assertCredentialHandle(handle) {
  if (!isCredentialHandle(handle)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return handle;
}

export function assertLoginResult(result) {
  if (!isLoginResult(result)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return result;
}

export function assertSubmissionReceipt(receipt) {
  if (!isSubmissionReceipt(receipt)) {
    throw new N4RunError("receipt_invalid");
  }
  return receipt;
}

export async function clientEvidence(client, scenario, partyShape) {
  const identity = await clientIdentity(client);
  const bundle = await invokeAdapter(client, "exportBundle", {
    rows: [{ scenario, party_shape: partyShape }],
  });
  const proofValue = bundle?.external_network_proof;
  if (!isRecord(bundle) || !isExternalNetworkProof(proofValue)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const externalNetworkProof = {};
  for (const key of PROOF_KEYS) externalNetworkProof[key] = proofValue[key];
  return Object.freeze({
    identity,
    externalNetworkProof: Object.freeze(externalNetworkProof),
  });
}

export function resultRow(
  context,
  scenario,
  partyShape,
  evidence,
  assertions,
  failureInjection,
) {
  const row = {
    cell: `${context.cell.host}__${context.cell.client}`,
    scenario,
    party_shape: partyShape,
    seed_identity: {
      fixture_id: context.fixture.fixture_id,
      sha256: context.fixture.sha256,
    },
    client: { ...evidence.identity },
    external_network_proof: { ...evidence.externalNetworkProof },
    assertions,
  };
  if (failureInjection !== undefined) {
    row.failure_injection = failureInjection;
  }
  return row;
}

export function makeAssertions(assertionIds, values) {
  if (!Array.isArray(assertionIds) ||
      new Set(assertionIds).size !== assertionIds.length ||
      assertionIds.some((id) =>
        typeof id !== "string" ||
        !isRecord(values) ||
        !Object.hasOwn(values, id)
      )) {
    throw new N4RunError("scenario_registry_invalid");
  }
  return assertionIds.map((id) => {
    const value = values[id];
    if (!isRecord(value) ||
        !printableText(value.expected) ||
        !printableText(value.observed)) {
      throw new N4RunError("scenario_registry_invalid");
    }
    return {
      id,
      expected: value.expected,
      observed: value.observed,
      verdict: value.observed === value.expected ? "ok" : "fail",
    };
  });
}

function equalRecord(left, right) {
  if (!isRecord(left) || !isRecord(right)) return false;
  const leftKeys = Object.keys(left).sort();
  const rightKeys = Object.keys(right).sort();
  return leftKeys.join("\0") === rightKeys.join("\0") &&
    leftKeys.every((key) => left[key] === right[key]);
}

export function receiptSequencesEqual(left, right) {
  if (!Array.isArray(left) ||
      !Array.isArray(right) ||
      left.length !== right.length) {
    return false;
  }
  return left.every((receipt, index) =>
    receipt.receipt_sha256 === right[index].receipt_sha256 &&
    receipt.event_cursor === right[index].event_cursor &&
    receipt.revision === right[index].revision &&
    (index === 0 || receipt.event_cursor > left[index - 1].event_cursor)
  );
}

export function canonicalSnapshotEqual(left, right) {
  return left.party_sha256 === right.party_sha256 &&
    equalRecord(left.character_sha256s, right.character_sha256s) &&
    equalRecord(left.encounter_sha256s, right.encounter_sha256s) &&
    receiptSequencesEqual(left.receipts, right.receipts) &&
    equalRecord(left.revisions, right.revisions) &&
    left.instance_id === right.instance_id &&
    left.session_epoch_hash === right.session_epoch_hash &&
    left.active_character_hash === right.active_character_hash &&
    left.processing_state === right.processing_state &&
    left.event_order_hash === right.event_order_hash &&
    left.mutation_count === right.mutation_count &&
    left.roster_count === right.roster_count;
}

export function gameplayStateUnchanged(before, after) {
  return before.party_sha256 === after.party_sha256 &&
    equalRecord(before.character_sha256s, after.character_sha256s) &&
    equalRecord(before.encounter_sha256s, after.encounter_sha256s) &&
    receiptSequencesEqual(before.receipts, after.receipts) &&
    equalRecord(before.revisions, after.revisions) &&
    before.instance_id === after.instance_id &&
    before.active_character_hash === after.active_character_hash &&
    before.processing_state === after.processing_state &&
    before.event_order_hash === after.event_order_hash &&
    before.mutation_count === after.mutation_count &&
    before.roster_count === after.roster_count;
}

export function activeCharacterEqual(host, client) {
  return host.active_character_hash === client.active_character_hash &&
    host.revisions.active_character_revision ===
      client.revisions.active_character_revision;
}

export function encounterStateEqual(host, client) {
  return equalRecord(host.encounter_sha256s, client.encounter_sha256s) &&
    host.revisions.encounter_revision === client.revisions.encounter_revision;
}

export function eventStateEqual(host, client) {
  return host.event_order_hash === client.event_order_hash &&
    receiptSequencesEqual(host.receipts, client.receipts);
}

export function resultSetFor(context, scenario, partyShapes, rows) {
  const info = getScenarioContext(context, scenario);
  const expectedShapes = info.partyShapes;
  if (!Array.isArray(partyShapes) ||
      !Array.isArray(rows) ||
      partyShapes.length !== expectedShapes.length ||
      [...partyShapes].sort().join("\0") !==
        [...expectedShapes].sort().join("\0") ||
      rows.length !== expectedShapes.length) {
    throw new N4RunError("result_schema_invalid");
  }
  for (let index = 0; index < rows.length; index += 1) {
    const row = rows[index];
    const rowKeys = row?.scenario === "S5" || row?.scenario === "S6"
      ? FAILURE_INJECTION_RESULT_KEYS
      : RESULT_KEYS;
    if (!exactKeys(row, rowKeys) ||
        !isScenarioResult(row) ||
        row.cell !== `${context.cell.host}__${context.cell.client}` ||
        row.scenario !== scenario ||
        row.party_shape !== expectedShapes[index] ||
        !exactKeys(row.seed_identity, ["fixture_id", "sha256"]) ||
        row.seed_identity.fixture_id !== context.fixture.fixture_id ||
        row.seed_identity.sha256 !== context.fixture.sha256 ||
        !exactKeys(row.client, CLIENT_KEYS) ||
        !Array.isArray(row.assertions) ||
        row.assertions.map((item) => item.id).join("\0") !==
          info.assertionIds.join("\0") ||
        row.assertions.some((item) => !exactKeys(item, ASSERTION_KEYS))) {
      throw new N4RunError("result_schema_invalid");
    }
  }
  return rows;
}

export async function cleanupClients(resources) {
  let cleanupFailed = false;
  const clients = [...new Set(resources.clients)].reverse();
  resources.clients.length = 0;
  for (const client of clients) {
    try {
      await invokeAdapter(client, "disconnect");
    } catch {
      cleanupFailed = true;
    }
  }
  return cleanupFailed;
}

export async function stopHostSession(resources) {
  if (!resources.hostOwned) return;
  resources.hostOwned = false;
  await invokeAdapter(resources.host, "stopOwned");
}

async function cleanup(resources) {
  let cleanupFailed = await cleanupClients(resources);
  if (resources.hostOwned) {
    if (typeof resources.beforeHostStop === "function") {
      try {
        await resources.beforeHostStop();
      } catch {
        cleanupFailed = true;
      }
    }
    try {
      await stopHostSession(resources);
    } catch {
      cleanupFailed = true;
    }
  }
  return cleanupFailed;
}

export async function runWithResources(context, work) {
  const resources = {
    host: context.adapters?.HostController,
    hostOwned: false,
    clients: [],
    beforeHostStop: context.beforeHostStop,
  };
  let value;
  let failure;
  try {
    value = await work(resources);
  } catch (error) {
    failure = asN4Error(error);
  }
  const cleanupFailed = await cleanup(resources);
  if (failure) throw failure;
  if (cleanupFailed) throw new N4RunError("adapter_failed");
  return value;
}

export async function beginHostSession(context, host, partyShape, resources) {
  resources.hostOwned = true;
  const prepared = await invokeAdapter(host, "prepareIsolatedCopy", {
    runId: runIdFor(context),
    host: context.cell.host,
    partyShape,
    fixtureId: context.fixture.fixture_id,
  });
  if (!exactKeys(prepared, ["fixtureId", "seedSha256"]) ||
      prepared.fixtureId !== context.fixture.fixture_id ||
      prepared.seedSha256 !== context.fixture.sha256) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const started = await invokeAdapter(host, "start", {
    host: context.cell.host,
    port: 8360,
    openBrowser: false,
  });
  if (!exactKeys(started, ["instanceId"]) ||
      !printableText(started.instanceId)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  await invokeAdapter(host, "startSharing", { host: context.cell.host });
}

export function reservationCaps(context) {
  const caps = context.manifest?.caps;
  const scenarioAttempts =
    caps?.provider_attempts?.per_scenario_per_host_run?.attempts;
  const hostAttempts = caps?.provider_attempts?.per_host_run?.attempts;
  const bothAttempts = caps?.provider_attempts?.both_host_runs?.attempts;
  const scenarioCost =
    caps?.provider_cost_usd_cents?.per_scenario_per_host_run?.usd_cents;
  const hostCost = caps?.provider_cost_usd_cents?.per_host_run?.usd_cents;
  const bothCost = caps?.provider_cost_usd_cents?.both_host_runs?.usd_cents;
  if (![scenarioAttempts, hostAttempts, bothAttempts, scenarioCost, hostCost,
    bothCost].every((value) => Number.isSafeInteger(value) && value > 0)) {
    throw new N4RunError("scenario_registry_invalid");
  }
  return Object.freeze({
    scenarioAttempts,
    hostAttempts,
    bothAttempts,
    scenarioCost,
    hostCost,
    bothCost,
  });
}

function safeCost(value) {
  return value === "unknown" ||
    (Number.isSafeInteger(value) && value >= 0);
}

function providerLedgerReceipt(receipt, costCents) {
  if (isRecord(receipt)) {
    const actionFields = [
      "accepted",
      "applied",
      "duplicate",
      "busy",
      "revision_after",
      "mutation_count_after",
    ];
    const values = actionFields.map((key) => [key, dataField(receipt, key)]);
    if (values.some(([, field]) => !field.present)) {
      return { cost_cents: costCents };
    }
    const actionReceipt = Object.fromEntries(
      values.map(([key, field]) => [key, field.value]),
    );
    if (isSubmissionReceipt(actionReceipt)) {
      return { ...actionReceipt, cost_cents: costCents };
    }
  }
  return { cost_cents: costCents };
}

async function recordProviderCost(ledger, reservation, receipt, costCents) {
  const recorded = await invokeAdapter(
    ledger,
    "record",
    reservation,
    providerLedgerReceipt(receipt, costCents),
  );
  if (!isRecord(recorded) || recorded.recorded !== true) {
    throw new N4RunError("provider_ledger_invalid");
  }
}

export async function reserveAndSubmit(
  context,
  scenario,
  client,
  task,
  action,
  budget,
  budgetState,
) {
  const ledger = assertLedgerAdapter(context);
  const totals = await invokeAdapter(ledger, "totals");
  if (!isLedgerTotals(totals)) {
    throw new N4RunError("provider_ledger_invalid");
  }
  if (budgetState.scenarioAttempts >= budget.scenarioAttempts ||
      totals.attempts >= budget.hostAttempts ||
      totals.attempts >= budget.bothAttempts) {
    throw new N4RunError("provider_budget_refused");
  }
  const scenarioRemaining = budget.scenarioCost - budgetState.scenarioCost;
  const hostRemaining = budget.hostCost - totals.cost_cents;
  const aggregateRemaining = budget.bothCost - totals.cost_cents;
  const scenarioSlots =
    budget.scenarioAttempts - budgetState.scenarioAttempts;
  const maxCostCents = Math.min(
    Math.ceil(scenarioRemaining / scenarioSlots),
    hostRemaining,
    aggregateRemaining,
  );
  if (!Number.isSafeInteger(maxCostCents) || maxCostCents <= 0) {
    throw new N4RunError("provider_budget_refused");
  }
  let decision;
  try {
    decision = await ledger.reserve({
      host: context.cell.host,
      scenario,
      task,
      maxCostCents,
    });
  } catch (error) {
    throw asN4Error(error, "provider_budget_refused");
  }
  if (!isReservationDecision(decision)) {
    throw new N4RunError("provider_ledger_invalid");
  }
  if (!decision.granted) {
    throw new N4RunError("provider_budget_refused");
  }
  const reservation = Object.freeze({
    reservationId: decision.reservationId,
    maxCostCents,
  });
  budgetState.scenarioAttempts += 1;

  let receipt;
  try {
    receipt = await client.submit({
      action,
      requestId: randomUUID(),
    });
  } catch (error) {
    await recordProviderCost(ledger, reservation, null, "unknown");
    budgetState.scenarioCost += maxCostCents;
    throw asN4Error(error);
  }

  const costField = dataField(receipt, "cost_cents");
  const hasCost = costField.present;
  const cost = hasCost ? costField.value : undefined;
  const validCost = safeCost(cost);
  const charged = validCost && cost !== "unknown"
    ? cost
    : maxCostCents;
  const validReceipt = isProviderCallReceipt(receipt);
  const ledgerCost = validCost ? cost : "unknown";
  await recordProviderCost(ledger, reservation, receipt, ledgerCost);
  budgetState.scenarioCost += charged;

  if (!validReceipt || !validCost || cost === "unknown") {
    throw new N4RunError("receipt_invalid");
  }
  if (charged > maxCostCents) {
    throw new N4RunError("provider_budget_refused");
  }
  return receipt;
}

export async function submitAction(client, action, requestId = randomUUID()) {
  let receipt;
  try {
    receipt = await client.submit({ action, requestId });
  } catch (error) {
    throw asN4Error(error);
  }
  return assertSubmissionReceipt(receipt);
}

export async function runAndWrite(context) {
  const scenario = getScenarioId(context);
  const { getScenarioDriver } = await import("./index.mjs");
  const rows = await getScenarioDriver(scenario).run(context);
  const validatedRows = resultSetFor(
    context,
    scenario,
    getScenarioContext(context, scenario).partyShapes,
    rows,
  );
  const sink = assertSinkAdapter(context);
  const identities = new Set();
  const pendingWrites = validatedRows.map((row) => {
    const identity = {
      host: context.cell.host,
      client: context.cell.client,
      scenario,
      partyShape: row.party_shape,
    };
    const key = `${identity.host}/${identity.client}/${scenario}/${identity.partyShape}`;
    if (identities.has(key)) {
      throw new N4RunError("duplicate_result_row");
    }
    identities.add(key);
    return { identity, row };
  });
  for (const entry of pendingWrites) {
    try {
      await sink.writeResult(entry.identity, entry.row);
    } catch (error) {
      throw asN4Error(error, "evidence_write_failed");
    }
  }
  return validatedRows;
}

export function closedRequestId() {
  return randomUUID();
}
