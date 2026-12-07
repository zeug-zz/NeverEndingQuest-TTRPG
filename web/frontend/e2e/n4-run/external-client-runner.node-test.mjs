// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";
import { authorizeOperatorAgent } from "./agent/authorization.mjs";
import { runOperatorStepScript } from "./agent/step-runner.mjs";
import {
  makeSignedFixture,
  SCRIPT_END,
  SCRIPT_START,
  TARGET_URL,
} from "./agent/external-client-test-support.mjs";

const HASH = "a".repeat(64);
const REQUEST_ID = "request-s4-retry-01";
const ACTION = "Take cover at the stone pillar.";
const OPERATION_ID = "http:GET:/api/n4/host/snapshot";

function utcSecond(milliseconds) {
  return new Date(Math.floor(milliseconds / 1000) * 1000)
    .toISOString()
    .replace(".000Z", "Z");
}

function installClock(sys, nowUtc, { overshootMs = 0 } = {}) {
  let wallMilliseconds = Date.parse(nowUtc);
  let monotonicSeconds = 0;
  const sleeps = [];
  sys.clock.nowUtc = async () => utcSecond(wallMilliseconds);
  sys.clock.monotonic = async () => monotonicSeconds;
  sys.clock.sleep = async (seconds) => {
    assert.equal(typeof seconds, "number");
    assert.ok(Number.isFinite(seconds) && seconds > 0);
    sleeps.push(seconds);
    monotonicSeconds += seconds;
    wallMilliseconds += seconds * 1000 + overshootMs;
  };
  return {
    sleeps,
    nowUtc: () => utcSecond(wallMilliseconds),
    monotonic: () => monotonicSeconds,
  };
}

async function makeRunnerFixture({
  steps,
  nowUtc = SCRIPT_START,
  notBeforeUtc = SCRIPT_START,
  notAfterUtc = SCRIPT_END,
  operationIds = [],
  overshootMs = 0,
} = {}) {
  const fixture = await makeSignedFixture({
    nowUtc,
    scriptOverrides: {
      steps,
      not_before_utc: notBeforeUtc,
      not_after_utc: notAfterUtc,
    },
    scopeOverrides: { operation_ids: operationIds },
  });
  const clock = installClock(fixture.sys, nowUtc, { overshootMs });
  const authorization = await authorizeOperatorAgent({
    scriptBytes: fixture.scriptBytes,
    claimsBytes: fixture.claimsBytes,
    token: fixture.token,
    targetUrl: fixture.targetUrl,
    trustedPublicKeySha256: fixture.trustedPublicKeySha256,
    sys: fixture.sys,
  });
  return { ...fixture, authorization, clock };
}

function basicSteps(overrides = []) {
  return overrides;
}

function makeLane(identity) {
  return {
    async identity() {
      return identity;
    },
  };
}

function makeClient(overrides = {}) {
  const calls = [];
  const client = {
    async login(args) {
      calls.push(["login", args]);
      return { accepted: true, status: 200 };
    },
    async snapshot(args) {
      calls.push(["snapshot", args]);
      return {
        snapshot_sha256: HASH,
        event_cursor: 3,
        revision: 4,
        processing_state: "idle",
        roster_count: 1,
      };
    },
    async selectPc(args) {
      calls.push(["selectPc", args]);
      return {
        active_character_hash: HASH,
        revision: 5,
      };
    },
    async submit(args) {
      calls.push(["submit", args]);
      return {
        request_id: args.request_id,
        status: "accepted",
        accepted: true,
        mutation_count: 1,
      };
    },
    async observeCondition(args) {
      calls.push(["observeCondition", args]);
      return { observed: true, evidence_sha256: HASH };
    },
    async reconnect(args) {
      calls.push(["reconnect", args]);
      return {
        outcome: "connected",
        event_cursor: 3,
        snapshot_sha256: HASH,
      };
    },
    async staleSessionProbe(args) {
      calls.push(["staleSessionProbe", args]);
      return { outcome: "refused", status: 403 };
    },
    async staleAssetProbe(args) {
      calls.push(["staleAssetProbe", args]);
      return { outcome: "reload_required", status: 200 };
    },
    async probeHostSurface(args) {
      calls.push(["probeHostSurface", args]);
      return {
        outcome: "denied",
        status: 404,
        response_sha256: HASH,
      };
    },
    async scanCanary(args) {
      calls.push(["scanCanary", args]);
      return { sha256: HASH, count: 2, canary_found: false };
    },
    async disconnect(args) {
      calls.push(["disconnect", args]);
      return { disconnected: true };
    },
    async hostControl() {
      calls.push(["hostControl"]);
    },
    ...overrides,
  };
  return { client, calls };
}

function defaultDependencies(fixture, client) {
  return {
    authorization: fixture.authorization,
    client,
    lane: makeLane(fixture.claimsEnvelope.claims.client),
    credentials: {
      async get(reference) {
        return Object.freeze({
          kind: "credential-handle",
          handle: `credential-${reference}`,
        });
      },
    },
    canaries: {
      async get(reference) {
        assert.equal(reference, "canary-handle-01");
        return Object.freeze({
          kind: "canary-handle",
          handle: "opaque-canary-handle",
        });
      },
    },
    local: {
      async collect({ scenario_id, observations }) {
        return {
          scenario_id,
          rows_sha256: HASH,
          observation_count: Object.keys(observations).length,
        };
      },
    },
    sys: fixture.sys,
  };
}

test("the runner waits for not_before using the injected clock before step one", async () => {
  const fixture = await makeRunnerFixture({
    steps: basicSteps([{
      step_id: "first-login",
      type: "login",
      params: { credential_ref: "valid" },
    }]),
    nowUtc: "2030-04-05T09:29:45Z",
    notBeforeUtc: SCRIPT_START,
  });
  const { client, calls } = makeClient();
  const result = await runOperatorStepScript(
    defaultDependencies(fixture, client),
  );

  assert.equal(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.deepEqual(fixture.clock.sleeps, [15]);
  assert.equal(fixture.clock.nowUtc(), SCRIPT_START);
  assert.equal(calls[0][0], "login");
  assert.equal(calls[0][1].targetUrl, TARGET_URL);
  assert.equal(fixture.calls.replayLedgerWrites.length, 1);
});

test("independent same-cell agents align their first public action at shared not_before", async () => {
  const startAt = "2030-04-05T09:30:00Z";
  const startFrom = "2030-04-05T09:29:55Z";
  const first = await makeRunnerFixture({
    steps: [{
      step_id: "select-first-pc",
      type: "select_pc",
      params: { character_key: "opaque-character-01" },
    }],
    nowUtc: startFrom,
    notBeforeUtc: startAt,
  });
  const second = await makeRunnerFixture({
    steps: [{
      step_id: "submit-second-client",
      type: "submit",
      params: { action: ACTION, request_id: "race-client-02" },
    }],
    nowUtc: startFrom,
    notBeforeUtc: startAt,
  });
  const firstActionTimes = [];
  const secondActionTimes = [];
  const { client: firstClient } = makeClient({
    async selectPc(args) {
      firstActionTimes.push(first.clock.nowUtc());
      return {
        active_character_hash: HASH,
        revision: 1,
      };
    },
  });
  const { client: secondClient } = makeClient({
    async submit(args) {
      secondActionTimes.push(second.clock.nowUtc());
      return {
        request_id: args.request_id,
        status: "accepted",
        accepted: true,
        mutation_count: 1,
      };
    },
  });

  const results = await Promise.all([
    runOperatorStepScript(defaultDependencies(first, firstClient)),
    runOperatorStepScript(defaultDependencies(second, secondClient)),
  ]);

  assert.deepEqual(
    results.map((result) => result.status),
    ["READY_FOR_PRIMARY_REVIEW", "READY_FOR_PRIMARY_REVIEW"],
  );
  assert.deepEqual(firstActionTimes, [startAt]);
  assert.deepEqual(secondActionTimes, [startAt]);
  assert.deepEqual(first.clock.sleeps, [5]);
  assert.deepEqual(second.clock.sleeps, [5]);
});

test("the runner refuses a not_before more than 120 seconds ahead after token consumption", async () => {
  const fixture = await makeRunnerFixture({
    steps: basicSteps([{
      step_id: "first-login",
      type: "login",
      params: { credential_ref: "valid" },
    }]),
    nowUtc: SCRIPT_START,
    notBeforeUtc: "2030-04-05T09:32:01Z",
  });
  const { client, calls } = makeClient();
  const result = await runOperatorStepScript(
    defaultDependencies(fixture, client),
  );

  assert.equal(result.status, "BLOCKED");
  assert.equal(result.blocked_reason, "not_before_too_far");
  assert.equal(calls.length, 0);
  assert.equal(fixture.calls.replayLedgerWrites.length, 1);
  assert.deepEqual(fixture.clock.sleeps, []);
});

test("the runner refuses if the signed script expires while waiting", async () => {
  const fixture = await makeRunnerFixture({
    steps: basicSteps([{
      step_id: "first-login",
      type: "login",
      params: { credential_ref: "valid" },
    }]),
    nowUtc: "2030-04-05T09:59:58Z",
    notBeforeUtc: "2030-04-05T09:59:59Z",
    notAfterUtc: SCRIPT_END,
    overshootMs: 2000,
  });
  const { client, calls } = makeClient();
  const result = await runOperatorStepScript(
    defaultDependencies(fixture, client),
  );

  assert.equal(result.status, "BLOCKED");
  assert.equal(result.blocked_reason, "script_expired");
  assert.equal(calls.length, 0);
  assert.deepEqual(fixture.clock.sleeps, [1]);
});

test("the runner refuses an unassigned browser lane before public-client activity", async () => {
  const fixture = await makeRunnerFixture({
    steps: basicSteps([{
      step_id: "first-login",
      type: "login",
      params: { credential_ref: "valid" },
    }]),
  });
  const { client, calls } = makeClient();
  const result = await runOperatorStepScript({
    ...defaultDependencies(fixture, client),
    lane: makeLane({
      ...fixture.claimsEnvelope.claims.client,
      browser: "edge",
    }),
  });

  assert.equal(result.status, "BLOCKED");
  assert.equal(result.blocked_reason, "lane_mismatch");
  assert.equal(calls.length, 0);
});

test("the runner refuses caller-constructed authorization records before requests", async () => {
  const fixture = await makeRunnerFixture({
    steps: [{
      step_id: "first-login",
      type: "login",
      params: { credential_ref: "valid" },
    }],
  });
  const { client, calls } = makeClient();
  const result = await runOperatorStepScript({
    ...defaultDependencies(fixture, client),
    authorization: { ...fixture.authorization },
  });

  assert.equal(result.status, "BLOCKED");
  assert.equal(result.blocked_reason, "authorization_invalid");
  assert.equal(calls.length, 0);
});

test("the runner validates and executes every D19 step and await-condition shape", async () => {
  const steps = [
    { step_id: "login", type: "login", params: { credential_ref: "valid" } },
    { step_id: "snapshot", type: "snapshot", params: {} },
    {
      step_id: "snapshot-after",
      type: "snapshot",
      params: {
        after_event_cursor: { from_step: "snapshot", field: "event_cursor" },
      },
    },
    {
      step_id: "select",
      type: "select_pc",
      params: { character_key: "opaque-character-01" },
    },
    {
      step_id: "submit",
      type: "submit",
      params: { action: ACTION, request_id: "request-01" },
    },
    {
      step_id: "wait-ready",
      type: "await_condition",
      params: { condition: "public_ready", timeout_ms: 1000 },
    },
    {
      step_id: "wait-connected",
      type: "await_condition",
      params: { condition: "player_connected", timeout_ms: 1000 },
    },
    {
      step_id: "wait-cursor",
      type: "await_condition",
      params: {
        condition: "event_cursor_at_least",
        event_cursor: { from_step: "snapshot", field: "event_cursor" },
        timeout_ms: 1000,
      },
    },
    {
      step_id: "wait-processing",
      type: "await_condition",
      params: {
        condition: "processing_state",
        processing_state: { from_step: "snapshot", field: "processing_state" },
        timeout_ms: 1000,
      },
    },
    {
      step_id: "wait-receipt",
      type: "await_condition",
      params: {
        condition: "request_receipt",
        request_id: "request-01",
        timeout_ms: 1000,
      },
    },
    {
      step_id: "wait-access",
      type: "await_condition",
      params: { condition: "access_denied", timeout_ms: 1000 },
    },
    {
      step_id: "wait-changed",
      type: "await_condition",
      params: {
        condition: "snapshot_changed",
        prior_sha256: { from_step: "snapshot", field: "snapshot_sha256" },
        timeout_ms: 1000,
      },
    },
    {
      step_id: "wait-resynchronized",
      type: "await_condition",
      params: {
        condition: "snapshot_resynchronized",
        prior_snapshot_step_id: "snapshot",
        timeout_ms: 1000,
      },
    },
    {
      step_id: "reconnect",
      type: "reconnect",
      params: { max_attempts: 2, backoff_ms: 100 },
    },
    {
      step_id: "stale-session",
      type: "stale_session_probe",
      params: { prior_identity_ref: "captured-session" },
    },
    {
      step_id: "stale-assets",
      type: "stale_asset_probe",
      params: { prior_identity_ref: "captured-assets" },
    },
    {
      step_id: "host-probes",
      type: "host_surface_probe",
      params: { operation_ids: [OPERATION_ID] },
    },
    {
      step_id: "canary-scan",
      type: "canary_scan",
      params: {
        canary_handle_ref: "canary-handle-01",
        scope: "broadcast",
      },
    },
    {
      step_id: "collect",
      type: "collect",
      params: { scenario_id: "S1", assertion_ids: ["s1-login"] },
    },
    { step_id: "disconnect", type: "disconnect", params: {} },
  ];
  const fixture = await makeRunnerFixture({
    steps,
    operationIds: [OPERATION_ID],
  });
  const { client, calls } = makeClient();
  const result = await runOperatorStepScript(
    defaultDependencies(fixture, client),
  );

  assert.equal(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.equal(result.observations.length, steps.length);
  assert.deepEqual(
    [...new Set(result.observations.map((observation) => observation.type))],
    [
      "login",
      "snapshot",
      "select_pc",
      "submit",
      "await_condition",
      "reconnect",
      "stale_session_probe",
      "stale_asset_probe",
      "host_surface_probe",
      "canary_scan",
      "collect",
      "disconnect",
    ],
  );
  assert.equal(
    calls.filter(([method]) => method === "observeCondition").length,
    8,
  );
  assert.equal(
    calls.every(([, args]) => args === undefined || args.targetUrl === TARGET_URL),
    true,
  );
  assert.equal(calls.some(([method]) => method === "hostControl"), false);
  assert.equal(fixture.calls.networkRequests, 0);
  assert.equal(JSON.stringify(result).includes(ACTION), false);
  assert.equal(JSON.stringify(result).includes(fixture.token), false);
});

test("bounded await_condition timeout returns BLOCKED and does not run later steps", async () => {
  const fixture = await makeRunnerFixture({
    steps: [
      {
        step_id: "wait-for-receipt",
        type: "await_condition",
        params: {
          condition: "request_receipt",
          request_id: REQUEST_ID,
          timeout_ms: 500,
        },
      },
      { step_id: "disconnect", type: "disconnect", params: {} },
    ],
  });
  const { client, calls } = makeClient({
    async observeCondition(args) {
      calls.push(["observeCondition", args]);
      return { observed: false, evidence_sha256: HASH };
    },
  });
  const result = await runOperatorStepScript(
    defaultDependencies(fixture, client),
  );

  assert.equal(result.status, "BLOCKED");
  assert.equal(result.blocked_reason, "condition_timeout");
  assert.equal(result.blocked_at_step, "wait-for-receipt");
  assert.deepEqual(result.observations[0].result, {
    condition: "request_receipt",
    observed: false,
    elapsed_ms: 500,
    evidence_sha256: HASH,
  });
  assert.deepEqual(fixture.clock.sleeps, [0.25, 0.25]);
  assert.equal(calls.some(([method]) => method === "disconnect"), false);
});

test("back-to-back S4 submits issue before either request completes, with no delay or await-condition", async () => {
  const steps = [
    {
      step_id: "submit-first",
      type: "submit",
      params: { action: ACTION, request_id: REQUEST_ID },
    },
    {
      step_id: "submit-retry",
      type: "submit",
      params: { action: ACTION, request_id: REQUEST_ID },
    },
  ];
  const fixture = await makeRunnerFixture({ steps });
  let resolveFirst;
  const firstPromise = new Promise((resolve) => {
    resolveFirst = resolve;
  });
  const executionEvents = [];
  const originalNowUtc = fixture.sys.clock.nowUtc;
  fixture.sys.clock.nowUtc = async () => {
    executionEvents.push("clock");
    return originalNowUtc();
  };
  let firstCompleted = false;
  let secondStartedBeforeFirstCompleted = false;
  const { client, calls } = makeClient({
    submit(args) {
      calls.push(["submit", args]);
      const submitNumber = calls.filter(([method]) => method === "submit").length;
      executionEvents.push(`submit-${submitNumber}`);
      if (submitNumber === 1) {
        return firstPromise.then((output) => {
          firstCompleted = true;
          return output;
        });
      }
      secondStartedBeforeFirstCompleted = !firstCompleted;
      resolveFirst({
        request_id: args.request_id,
        status: "accepted",
        accepted: true,
        mutation_count: 1,
      });
      return Promise.resolve({
        request_id: args.request_id,
        status: "duplicate",
        accepted: true,
        mutation_count: 1,
      });
    },
  });

  const result = await runOperatorStepScript(
    defaultDependencies(fixture, client),
  );

  const submits = calls.filter(([method]) => method === "submit");
  assert.equal(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.equal(submits.length, 2);
  assert.equal(secondStartedBeforeFirstCompleted, true);
  assert.equal(submits[0][1].request_id, REQUEST_ID);
  assert.equal(submits[1][1].request_id, REQUEST_ID);
  assert.equal(submits[0][1].action, submits[1][1].action);
  const firstSubmitAt = executionEvents.indexOf("submit-1");
  const secondSubmitAt = executionEvents.indexOf("submit-2");
  assert.ok(firstSubmitAt >= 0 && secondSubmitAt > firstSubmitAt);
  assert.deepEqual(
    executionEvents.slice(firstSubmitAt + 1, secondSubmitAt),
    [],
  );
  assert.equal(
    calls.some(([method]) => method === "observeCondition"),
    false,
  );
  assert.deepEqual(fixture.clock.sleeps, []);
});

test("S5 reconnect retries only the public reconnect operation and never resubmits", async () => {
  const steps = [
    {
      step_id: "snapshot-before",
      type: "snapshot",
      params: {},
    },
    {
      step_id: "accepted-submit",
      type: "submit",
      params: { action: ACTION, request_id: "s5-request-01" },
    },
    {
      step_id: "wait-public",
      type: "await_condition",
      params: { condition: "public_ready", timeout_ms: 1000 },
    },
    {
      step_id: "reconnect",
      type: "reconnect",
      params: { max_attempts: 2, backoff_ms: 100 },
    },
    {
      step_id: "resynchronized",
      type: "await_condition",
      params: {
        condition: "snapshot_resynchronized",
        prior_snapshot_step_id: "snapshot-before",
        timeout_ms: 1000,
      },
    },
  ];
  const fixture = await makeRunnerFixture({ steps });
  let reconnects = 0;
  const { client, calls } = makeClient({
    async reconnect(args) {
      calls.push(["reconnect", args]);
      reconnects += 1;
      return {
        outcome: reconnects === 1 ? "unavailable" : "connected",
        event_cursor: reconnects + 1,
        snapshot_sha256: HASH,
      };
    },
  });
  const result = await runOperatorStepScript(
    defaultDependencies(fixture, client),
  );

  assert.equal(result.status, "READY_FOR_PRIMARY_REVIEW");
  assert.equal(calls.filter(([method]) => method === "submit").length, 1);
  assert.equal(calls.filter(([method]) => method === "reconnect").length, 2);
  assert.equal(calls.every(([, args]) =>
    args === undefined || args.targetUrl === TARGET_URL
  ), true);
  assert.deepEqual(fixture.clock.sleeps, [0.1]);
});
