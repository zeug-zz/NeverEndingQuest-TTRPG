// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "./contracts.mjs";

function freezeDeep(value) {
  if (value === null || typeof value !== "object" || Object.isFrozen(value)) {
    return value;
  }
  for (const child of Object.values(value)) freezeDeep(child);
  return Object.freeze(value);
}

function clone(value) {
  return structuredClone(value);
}

function defaultSnapshot() {
  return {
    party_sha256: "1".repeat(64),
    character_sha256s: { "character-a": "2".repeat(64) },
    encounter_sha256s: {},
    receipts: [],
    revisions: {
      active_character_revision: 1,
      party_revision: 1,
      encounter_revision: 0,
    },
    instance_id: "fake-instance-1",
    session_epoch_hash: "8".repeat(64),
    active_character_hash: "9".repeat(64),
    processing_state: "idle",
    event_order_hash: "a".repeat(64),
    mutation_count: 0,
    roster_count: 1,
  };
}

const DEFAULT_PROVIDER_CAPS = Object.freeze({
  provider_attempts: Object.freeze({
    per_scenario_per_host_run: Object.freeze({ attempts: 4 }),
    per_host_run: Object.freeze({ attempts: 32 }),
    both_host_runs: Object.freeze({ attempts: 64 }),
  }),
  provider_cost_usd_cents: Object.freeze({
    per_scenario_per_host_run: Object.freeze({ usd_cents: 25 }),
    per_host_run: Object.freeze({ usd_cents: 200 }),
    both_host_runs: Object.freeze({ usd_cents: 400 }),
  }),
});

function defaultExternalProof() {
  return {
    client_egress_sha256: "1".repeat(64),
    host_egress_sha256: "2".repeat(64),
    host_lan_cidrs: ["10.0.0.0/8"],
    client_routes_avoid_host_lan: true,
    route_evidence_sha256: "3".repeat(64),
    operator_attests_different_network: true,
    client_target_hostname: "neq-n4.example.org",
    request_scheme: "https",
    observed_at_utc: "2026-12-06T12:15:00Z",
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

const DEFAULTS = Object.freeze({
  HostController: Object.freeze({
    prepareIsolatedCopy: () => ({
      fixtureId: "n4-capture-arena-seed-v1",
      seedSha256: "3".repeat(64),
    }),
    start: () => ({ instanceId: "fake-instance-1" }),
    startSharing: () => ({ laneId: "fake-lane-1" }),
    issuePlayerAccess: (slot) => Object.freeze({
      kind: "credential-handle",
      handle: `fake-player-handle-${slot}`,
    }),
    issueInvalidAccess: () => Object.freeze({
      kind: "credential-handle",
      handle: "fake-invalid-handle",
    }),
    seedCanaries: ({ partyShape } = {}) => Object.freeze({
      kind: "canary-handle",
      handle: `fake-canary-handle-${partyShape}`,
    }),
    snapshot: defaultSnapshot,
    submitHostAction: () => ({
      accepted: true,
      applied: true,
      duplicate: false,
      busy: false,
      revision_after: 2,
      mutation_count_after: 1,
    }),
    revokeSharing: () => true,
    restartOwnedServer: () => ({ instanceId: "fake-instance-2" }),
    cutAckNextSubmission: () => ({ cut: true }),
    stopOwned: () => ({ stopped: true, portsFree: true }),
  }),
  TunnelController: Object.freeze({
    start: () => ({ started: true, hostname: "neq-n4.example.org" }),
    companionStatus: () => ({
      ready: true,
      matchingCandidates: 1,
      result: "target_verified",
      identityHash: "5".repeat(64),
    }),
    interruptOwnedCompanion: () => ({
      signalSent: true,
    }),
    waitRecovered: () => ({ recovered: true }),
    stopOwned: () => ({ stopped: true }),
    provePublicUrlUnreachable: () => ({
      unreachable: true,
      proofSha256: "6".repeat(64),
    }),
  }),
  PlayerClient: Object.freeze({
    identity: () => ({
      os: "windows",
      os_version: "fake-os",
      browser: "chrome",
      browser_version: "1.0.0",
    }),
    login: (_url, credential) => ({
      accepted: credential?.handle?.startsWith("fake-player-handle-") === true,
      status: credential?.handle?.startsWith("fake-player-handle-") === true
        ? 200
        : 401,
    }),
    snapshot: defaultSnapshot,
    selectPc: () => ({ selected: true, revision: 2 }),
    submit: ({ action } = {}) => ({
      accepted: true,
      applied: true,
      duplicate: false,
      busy: false,
      revision_after: 2,
      mutation_count_after: 1,
      ...(typeof action === "string" && action.startsWith("provider-")
        ? { cost_cents: 1 }
        : {}),
    }),
    reconnect: () => ({
      connected: true,
      eventCursor: 1,
      snapshot: defaultSnapshot(),
    }),
    attemptStaleSession: () => ({
      accepted: false,
      refused: true,
      reauth_required: false,
      forces_reload: false,
    }),
    attemptStaleAsset: () => ({
      accepted: false,
      refused: true,
      reauth_required: false,
      forces_reload: false,
    }),
    probeHostOnlySurface: () => "denied",
    scanSnapshotCanaries: () => false,
    collectBroadcasts: () => ({
      sha256: "6".repeat(64),
      count: 0,
      canary_found: false,
    }),
    probeUnsafeRendering: () => "rejected",
    disconnect: () => ({ disconnected: true }),
    exportBundle: () => ({
      exported: true,
      rowCount: 0,
      external_network_proof: defaultExternalProof(),
    }),
  }),
  ProviderLedger: Object.freeze({
    reserve: () => ({ granted: true, reservationId: "fake-reservation-1" }),
    record: () => ({ recorded: true }),
    totals: () => ({ attempts: 0, cost_cents: 0, unknown_cost_count: 0 }),
  }),
  ExternalClientHandoff: Object.freeze({
    requestLane: () => ({ client: null, url: "https://neq-n4.example.org" }),
  }),
  EvidenceSink: Object.freeze({
    writePreflight: () => ({ written: true }),
    writeResult: () => ({ written: true }),
    writeProviderLedger: () => ({ written: true }),
    writeRun: () => ({ written: true }),
    writeTeardown: () => ({ written: true }),
    seal: () => ({ sealed: true }),
  }),
});

function capValue(caps, group, level, name) {
  const value = caps?.[group]?.[level]?.[name];
  return Number.isSafeInteger(value) && value >= 0 ? value : null;
}

function createLedgerState(caps) {
  return {
    caps,
    attempts: 0,
    costCents: 0,
    unknownCostCount: 0,
    nextReservation: 0,
    pending: new Map(),
    scenarios: new Map(),
  };
}

function createLedgerDefaults(state) {
  const pendingFor = (predicate) =>
    [...state.pending.values()].filter(predicate);
  const bucket = (host, scenario) => {
    const key = `${host}\0${scenario}`;
    if (!state.scenarios.has(key)) {
      state.scenarios.set(key, { attempts: 0, costCents: 0 });
    }
    return state.scenarios.get(key);
  };
  const deny = (reason) => ({ granted: false, reason });

  return Object.freeze({
    reserve: ({ host, scenario, task, maxCostCents }) => {
      if (typeof host !== "string" || typeof scenario !== "string" ||
          typeof task !== "string" || !Number.isSafeInteger(maxCostCents) ||
          maxCostCents < 0) {
        throw new N4RunError("provider_ledger_invalid");
      }
      const scenarioAttempts = capValue(
        state.caps,
        "provider_attempts",
        "per_scenario_per_host_run",
        "attempts",
      );
      const hostAttempts = capValue(
        state.caps,
        "provider_attempts",
        "per_host_run",
        "attempts",
      );
      const bothAttempts = capValue(
        state.caps,
        "provider_attempts",
        "both_host_runs",
        "attempts",
      );
      const scenarioCost = capValue(
        state.caps,
        "provider_cost_usd_cents",
        "per_scenario_per_host_run",
        "usd_cents",
      );
      const hostCost = capValue(
        state.caps,
        "provider_cost_usd_cents",
        "per_host_run",
        "usd_cents",
      );
      const bothCost = capValue(
        state.caps,
        "provider_cost_usd_cents",
        "both_host_runs",
        "usd_cents",
      );
      const pending = pendingFor(() => true);
      const pendingAttempts = pending.length;
      const scenarioPending = pendingFor((item) =>
        item.host === host && item.scenario === scenario
      );
      const hostPending = pendingFor((item) => item.host === host);
      const currentScenario = bucket(host, scenario);
      if ((scenarioAttempts !== null &&
            currentScenario.attempts + scenarioPending.length >= scenarioAttempts) ||
          (hostAttempts !== null &&
            pendingFor((item) => item.host === host).length +
              [...state.scenarios.entries()]
                .filter(([key]) => key.startsWith(`${host}\0`))
                .reduce((sum, [, item]) => sum + item.attempts, 0) >= hostAttempts) ||
          (bothAttempts !== null && state.attempts + pendingAttempts >= bothAttempts)) {
        return deny("cap_attempts");
      }
      const scenarioReserved = scenarioPending.reduce(
        (sum, item) => sum + item.maxCostCents,
        0,
      );
      const hostReserved = hostPending.reduce(
        (sum, item) => sum + item.maxCostCents,
        0,
      );
      const allReserved = pending.reduce(
        (sum, item) => sum + item.maxCostCents,
        0,
      );
      const hostCharged = [...state.scenarios.entries()]
        .filter(([key]) => key.startsWith(`${host}\0`))
        .reduce((sum, [, item]) => sum + item.costCents, 0);
      if ((scenarioCost !== null &&
            currentScenario.costCents + scenarioReserved + maxCostCents >
              scenarioCost) ||
          (hostCost !== null && hostCharged + hostReserved + maxCostCents > hostCost) ||
          (bothCost !== null && state.costCents + allReserved + maxCostCents > bothCost)) {
        return deny("cap_cost");
      }
      state.nextReservation += 1;
      const reservationId = `fake-reservation-${state.nextReservation}`;
      state.pending.set(reservationId, {
        host,
        scenario,
        task,
        maxCostCents,
      });
      return { granted: true, reservationId };
    },
    record: (reservation, receipt) => {
      const id = reservation?.reservationId;
      const pendingReservation = state.pending.get(id);
      if (!pendingReservation ||
          reservation.maxCostCents !== pendingReservation.maxCostCents) {
        throw new N4RunError("provider_ledger_invalid");
      }
      const rawCost = receipt?.cost_cents;
      const validCost = rawCost === "unknown" ||
        (Number.isSafeInteger(rawCost) && rawCost >= 0);
      const unknown = !validCost || rawCost === "unknown";
      const charged = unknown
        ? pendingReservation.maxCostCents
        : rawCost;
      const currentScenario = bucket(
        pendingReservation.host,
        pendingReservation.scenario,
      );
      state.pending.delete(id);
      state.attempts += 1;
      state.costCents += charged;
      currentScenario.attempts += 1;
      currentScenario.costCents += charged;
      if (unknown) state.unknownCostCount += 1;
      return { recorded: true, chargedCostCents: charged };
    },
    totals: () => ({
      attempts: state.attempts,
      cost_cents: state.costCents,
      unknown_cost_count: state.unknownCostCount,
    }),
  });
}

function scriptedOutcome(value, methodName, fallback) {
  if (value instanceof Error) throw value;
  if (isRecord(value) && typeof value.throwCode === "string") {
    throw new N4RunError(value.throwCode);
  }
  if (typeof value === "function") return value;
  if (value === undefined) return fallback;
  return clone(value);
}

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function createAdapter(name, calls, scripts, failures, strictUnscripted, defaults = DEFAULTS[name]) {
  const methods = {};
  for (const methodName of Object.keys(defaults)) {
    const methodScripts = scripts?.[name] ?? {};
    const hasScript = Object.hasOwn(methodScripts, methodName);
    const scriptValue = methodScripts[methodName];
    const queue = Array.isArray(scriptValue) ? [...scriptValue] : null;
    let callIndex = 0;
    methods[methodName] = (...args) => {
      callIndex += 1;
      calls.push(freezeDeep({
        sequence: calls.length + 1,
        adapter: name,
        method: methodName,
        args: clone(args),
      }));
      const failureCode = failures?.[name]?.[methodName];
      if (failureCode !== undefined) throw new N4RunError(failureCode);
      const hasOutcome = queue === null
        ? hasScript && scriptValue !== undefined
        : queue.length > 0;
      const scripted = queue === null
        ? scriptValue
        : hasOutcome ? queue.shift() : undefined;
      if (strictUnscripted && !hasOutcome) {
        throw new N4RunError("unexpected_side_effect");
      }
      const value = scriptedOutcome(
        scripted,
        methodName,
        defaults[methodName],
      );
      if (typeof value === "function") return value(...args, callIndex);
      return value;
    };
  }
  return Object.freeze(methods);
}

/**
 * Create deterministic in-memory implementations of all injectable contracts.
 * The call log is append-only; callers receive a copy rather than the backing
 * array. scripts can provide return values/functions/queues by adapter/method,
 * and failures can map an adapter/method directly to a closed N4RunError code.
 * Set strictUnscripted to true to tripwire calls without an explicit outcome.
 *
 * @param {{scripts?: object, failures?: object, clock?: object, strictUnscripted?: boolean}} options
 */
export function createFakes(options = {}) {
  const calls = [];
  const scripts = options.scripts ?? {};
  const failures = options.failures ?? {};
  const strictUnscripted = options.strictUnscripted ?? false;
  if (typeof strictUnscripted !== "boolean") {
    throw new N4RunError("adapter_contract_invalid");
  }
  const adapters = {};
  const ledgerState = createLedgerState(
    options.providerCaps ?? DEFAULT_PROVIDER_CAPS,
  );
  for (const name of Object.keys(DEFAULTS)) {
    let defaults = DEFAULTS[name];
    if (name === "ProviderLedger") {
      defaults = createLedgerDefaults(ledgerState);
    } else if (name === "ExternalClientHandoff") {
      const baseClient = adapters.PlayerClient;
      defaults = Object.freeze({
        ...DEFAULTS[name],
        requestLane: () => ({
          client: Object.freeze(
            Object.fromEntries(
              Object.entries(baseClient).map(([method, operation]) => [
                method,
                (...args) => operation(...args),
              ]),
            ),
          ),
          url: "https://neq-n4.example.org",
        }),
      });
    }
    adapters[name] = createAdapter(
      name,
      calls,
      scripts,
      failures,
      strictUnscripted,
      defaults,
    );
  }

  let monotonicValue = options.clock?.monotonic ?? 0;
  let utcValue = options.clock?.utc ??
    "2026-12-06T00:00:00Z";
  const clockScripts = options.scripts?.Clock ?? {};
  const clockQueues = Object.fromEntries(
    ["nowUtc", "monotonic", "sleep"].map((method) => [
      method,
      Array.isArray(clockScripts[method]) ? [...clockScripts[method]] : null,
    ]),
  );
  const clockCall = (method, args, fallback) => {
    calls.push(freezeDeep({
      sequence: calls.length + 1,
      adapter: "Clock",
      method,
      args: clone(args),
    }));
    const failureCode = failures?.Clock?.[method];
    if (failureCode !== undefined) throw new N4RunError(failureCode);
    const queue = clockQueues[method];
    const hasScript = Object.hasOwn(clockScripts, method);
    const scriptValue = clockScripts[method];
    const hasOutcome = queue === null
      ? hasScript && scriptValue !== undefined
      : queue.length > 0;
    const scripted = queue === null
      ? scriptValue
      : hasOutcome ? queue.shift() : undefined;
    if (strictUnscripted && !hasOutcome) {
      throw new N4RunError("unexpected_side_effect");
    }
    const selected = scriptedOutcome(scripted, method, fallback);
    if (typeof selected === "function") return selected(...args);
    return selected;
  };
  adapters.Clock = Object.freeze({
    nowUtc() {
      return clockCall("nowUtc", [], () => utcValue);
    },
    monotonic() {
      return clockCall("monotonic", [], () => monotonicValue);
    },
    sleep(seconds) {
      return clockCall("sleep", [seconds], () => {
        if (typeof seconds !== "number" || !Number.isFinite(seconds) ||
            seconds < 0) {
          throw new N4RunError("adapter_contract_invalid");
        }
        monotonicValue += seconds;
        return undefined;
      });
    },
  });

  return Object.freeze({
    adapters: Object.freeze(adapters),
    get calls() {
      return calls.slice();
    },
    setUtc(value) {
      utcValue = value;
    },
  });
}

/**
 * Tripwires for forbidden integrations. Every available method fails closed;
 * they are intentionally separate from the fake adapter contracts.
 */
export function createTripwires() {
  const trip = () => {
    throw new N4RunError("unexpected_side_effect");
  };
  return Object.freeze({
    process: Object.freeze({ spawn: trip, signal: trip }),
    network: Object.freeze({ connect: trip, request: trip, resolve: trip }),
    provider: Object.freeze({ dispatch: trip }),
    browser: Object.freeze({ launch: trip, navigate: trip }),
    tunnel: Object.freeze({ create: trip, publish: trip }),
  });
}
