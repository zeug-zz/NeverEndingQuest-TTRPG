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
  };
}

const DEFAULTS = Object.freeze({
  HostController: Object.freeze({
    prepareIsolatedCopy: () => ({
      fixtureId: "n4-fake-fixture",
      seedSha256: "3".repeat(64),
    }),
    start: () => ({ instanceId: "fake-instance-1" }),
    startSharing: () => ({ laneId: "fake-lane-1" }),
    snapshot: defaultSnapshot,
    submitHostAction: () => ({
      accepted: true,
      receiptSha256: "4".repeat(64),
    }),
    revokeSharing: () => ({ revoked: true }),
    restartOwnedServer: () => ({ instanceId: "fake-instance-2" }),
    stopOwned: () => ({ stopped: true, portsFree: true }),
  }), 
  TunnelController: Object.freeze({
    start: () => ({ started: true, hostname: "play.example.org" }),
    interruptOwnedCompanion: () => ({
      start: 0,
      end: 1,
      seconds: 1,
      effective_cap_seconds: 60,
      pid_identity_hash: "5".repeat(64),
      target_checks: [],
      signal_sent: true,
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
    login: () => ({ accepted: true, status: 200 }),
    snapshot: defaultSnapshot,
    selectPc: () => ({ selected: true, revision: 2 }),
    submit: () => ({
      accepted: true,
      receiptSha256: "7".repeat(64),
    }),
    reconnect: () => ({
      connected: true,
      eventCursor: 1,
      snapshot: defaultSnapshot(),
    }),
    probeHostOnlySurface: () => ({ denied: true, status: 403 }),
    disconnect: () => ({ disconnected: true }),
    exportBundle: () => ({ exported: true, rowCount: 0 }),
  }),
  ProviderLedger: Object.freeze({
    reserve: () => ({
      reservation_id: "fake-reservation-1",
      host: "macos-arm64",
      scenario: "S2",
      task: "gameplay",
      attempt: 1,
      model: "fake-model",
      provider: "fake-provider",
      max_cost_cents: 0,
    }),
    record: () => ({ recorded: true }),
    totals: () => ({ attempts: 0, cost_cents: 0, unknown_cost_count: 0 }),
  }),
  ExternalClientHandoff: Object.freeze({
    requestLane: () => ({ accepted: true, laneId: "fake-lane-1" }),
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

function scriptedOutcome(value, methodName, fallback) {
  if (value instanceof Error) throw value;
  if (isRecord(value) && typeof value.throwCode === "string") {
    throw new N4RunError(value.throwCode);
  }
  if (typeof value === "function") return value;
  if (value === undefined) return fallback();
  return clone(value);
}

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function createAdapter(name, calls, scripts, failures, strictUnscripted) {
  const methods = {};
  for (const methodName of Object.keys(DEFAULTS[name])) {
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
        DEFAULTS[name][methodName],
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
  for (const name of Object.keys(DEFAULTS)) {
    adapters[name] = createAdapter(
      name,
      calls,
      scripts,
      failures,
      strictUnscripted,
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
