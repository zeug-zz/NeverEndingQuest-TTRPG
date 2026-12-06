// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";

const HOST_LANES = new Set(["linux-arm64", "macos-arm64"]);

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function positiveCounter(value) {
  return Number.isSafeInteger(value) && value > 0;
}

function cap(caps, group, level, field) {
  const value = caps?.[group]?.[level]?.[field];
  if (!positiveCounter(value)) {
    throw new N4RunError("provider_ledger_invalid");
  }
  return value;
}

function readCaps(caps) {
  if (!exactKeys(caps, ["provider_attempts", "provider_cost_usd_cents"]) ||
      !exactKeys(caps.provider_attempts, [
        "per_scenario_per_host_run",
        "per_host_run",
        "both_host_runs",
      ]) ||
      !exactKeys(caps.provider_cost_usd_cents, [
        "per_scenario_per_host_run",
        "per_host_run",
        "both_host_runs",
      ])) {
    throw new N4RunError("provider_ledger_invalid");
  }
  const result = {
    scenarioAttempts: cap(
      caps,
      "provider_attempts",
      "per_scenario_per_host_run",
      "attempts",
    ),
    hostAttempts: cap(caps, "provider_attempts", "per_host_run", "attempts"),
    bothAttempts: cap(caps, "provider_attempts", "both_host_runs", "attempts"),
    scenarioCost: cap(
      caps,
      "provider_cost_usd_cents",
      "per_scenario_per_host_run",
      "usd_cents",
    ),
    hostCost: cap(caps, "provider_cost_usd_cents", "per_host_run", "usd_cents"),
    bothCost: cap(
      caps,
      "provider_cost_usd_cents",
      "both_host_runs",
      "usd_cents",
    ),
  };
  if (result.scenarioAttempts > result.hostAttempts ||
      result.hostAttempts > result.bothAttempts ||
      result.scenarioCost > result.hostCost ||
      result.hostCost > result.bothCost) {
    throw new N4RunError("provider_ledger_invalid");
  }
  return Object.freeze(result);
}

function requestFields(request) {
  return exactKeys(request, ["host", "scenario", "task", "maxCostCents"]) &&
    typeof request.host === "string" &&
    HOST_LANES.has(request.host) &&
    typeof request.scenario === "string" &&
    /^S[1-8]$/.test(request.scenario) &&
    typeof request.task === "string" &&
    request.task.length > 0 &&
    request.task.length <= 256 &&
    /^[\x20-\x7e]+$/.test(request.task) &&
    Number.isSafeInteger(request.maxCostCents) &&
    request.maxCostCents > 0;
}

function reservationsFor(pending, predicate) {
  return [...pending.values()].filter(predicate);
}

function completedFor(scenarios, predicate) {
  return [...scenarios.entries()]
    .filter(([key]) => predicate(key))
    .reduce((sum, [, item]) => sum + item.attempts, 0);
}

function centsFor(scenarios, predicate) {
  return [...scenarios.entries()]
    .filter(([key]) => predicate(key))
    .reduce((sum, [, item]) => sum + item.costCents, 0);
}

/**
 * Create an in-memory, reservation-before-dispatch ledger for one host run.
 * Unknown/malformed costs are charged at the full reserved amount.
 *
 * @param {{caps: object}} options
 * @returns {object}
 */
export function createProviderLedger({ caps } = {}) {
  const limits = readCaps(caps);
  const pending = new Map();
  const scenarios = new Map();
  let attempts = 0;
  let costCents = 0;
  let unknownCostCount = 0;
  let nextId = 0;

  const bucketFor = (host, scenario) => {
    const key = `${host}\0${scenario}`;
    if (!scenarios.has(key)) {
      scenarios.set(key, { attempts: 0, costCents: 0 });
    }
    return scenarios.get(key);
  };
  const deny = (reason) => Object.freeze({ granted: false, reason });

  return Object.freeze({
    reserve(request) {
      if (!requestFields(request)) {
        throw new N4RunError("provider_ledger_invalid");
      }
      const { host, scenario, maxCostCents } = request;
      const scenarioKey = `${host}\0${scenario}`;
      const scenarioPending = reservationsFor(
        pending,
        (item) => item.host === host && item.scenario === scenario,
      );
      const hostPending = reservationsFor(
        pending,
        (item) => item.host === host,
      );
      const currentScenario = bucketFor(host, scenario);
      const hostAttemptCount = completedFor(
        scenarios,
        (key) => key.startsWith(`${host}\0`),
      );

      if (currentScenario.attempts + scenarioPending.length >=
            limits.scenarioAttempts ||
          hostAttemptCount + hostPending.length >= limits.hostAttempts ||
          attempts + pending.size >= limits.bothAttempts) {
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
      const allReserved = [...pending.values()].reduce(
        (sum, item) => sum + item.maxCostCents,
        0,
      );
      const hostCost = centsFor(
        scenarios,
        (key) => key.startsWith(`${host}\0`),
      );
      if (currentScenario.costCents + scenarioReserved + maxCostCents >
            limits.scenarioCost ||
          hostCost + hostReserved + maxCostCents > limits.hostCost ||
          costCents + allReserved + maxCostCents > limits.bothCost) {
        return deny("cap_cost");
      }

      nextId += 1;
      const reservationId = `n4-provider-reservation-${nextId}`;
      pending.set(reservationId, {
        host,
        scenario,
        task: request.task,
        maxCostCents,
      });
      return Object.freeze({ granted: true, reservationId });
    },

    record(reservation, receipt) {
      if (!exactKeys(reservation, ["reservationId", "maxCostCents"]) ||
          typeof reservation.reservationId !== "string" ||
          !Number.isSafeInteger(reservation.maxCostCents) ||
          reservation.maxCostCents <= 0) {
        throw new N4RunError("provider_ledger_invalid");
      }
      const pendingRecord = pending.get(reservation.reservationId);
      if (!pendingRecord ||
          pendingRecord.maxCostCents !== reservation.maxCostCents) {
        throw new N4RunError("provider_ledger_invalid");
      }

      const rawCost = isRecord(receipt) ? receipt.cost_cents : undefined;
      const validCost = rawCost === "unknown" ||
        (Number.isSafeInteger(rawCost) && rawCost >= 0);
      const unknown = !validCost || rawCost === "unknown";
      const charged = unknown ? pendingRecord.maxCostCents : rawCost;
      const bucket = bucketFor(pendingRecord.host, pendingRecord.scenario);
      pending.delete(reservation.reservationId);
      attempts += 1;
      costCents += charged;
      bucket.attempts += 1;
      bucket.costCents += charged;
      if (unknown) unknownCostCount += 1;
      return Object.freeze({
        recorded: true,
        chargedCostCents: charged,
        costUnknown: unknown,
        overReservation: charged > pendingRecord.maxCostCents,
      });
    },

    totals() {
      return Object.freeze({
        attempts,
        cost_cents: costCents,
        unknown_cost_count: unknownCostCount,
      });
    },
  });
}

export function assertProviderLedgerWithinCaps({ caps, attempts } = {}) {
  const limits = readCaps(caps);
  if (!Array.isArray(attempts)) {
    throw new N4RunError("provider_ledger_invalid");
  }

  const scenarios = new Map();
  const hosts = new Map();
  let totalAttempts = 0;
  let totalCost = 0;
  for (const attempt of attempts) {
    if (!isRecord(attempt) ||
        !HOST_LANES.has(attempt.host) ||
        !/^S[1-8]$/.test(attempt.scenario) ||
        typeof attempt.task !== "string" ||
        attempt.task.length === 0 ||
        !Number.isSafeInteger(attempt.attempt) ||
        attempt.attempt < 1 ||
        typeof attempt.model !== "string" ||
        typeof attempt.provider !== "string" ||
        typeof attempt.retry_or_fallback !== "boolean" ||
        (attempt.cost_cents !== "unknown" &&
          (!Number.isSafeInteger(attempt.cost_cents) ||
            attempt.cost_cents < 0))) {
      throw new N4RunError("provider_ledger_invalid");
    }
    const scenarioKey = `${attempt.host}\0${attempt.scenario}`;
    const scenario = scenarios.get(scenarioKey) ?? { attempts: 0, cost: 0 };
    scenario.attempts += 1;
    if (attempt.cost_cents !== "unknown") scenario.cost += attempt.cost_cents;
    scenarios.set(scenarioKey, scenario);
    const host = hosts.get(attempt.host) ?? { attempts: 0, cost: 0 };
    host.attempts += 1;
    if (attempt.cost_cents !== "unknown") host.cost += attempt.cost_cents;
    hosts.set(attempt.host, host);
    totalAttempts += 1;
    if (attempt.cost_cents !== "unknown") totalCost += attempt.cost_cents;
  }

  if ([...scenarios.values()].some((entry) =>
    entry.attempts > limits.scenarioAttempts ||
    entry.cost > limits.scenarioCost
  ) ||
      [...hosts.values()].some((entry) =>
        entry.attempts > limits.hostAttempts ||
        entry.cost > limits.hostCost
      ) ||
      totalAttempts > limits.bothAttempts ||
      totalCost > limits.bothCost) {
    throw new N4RunError("finalize_provider_cap_exceeded");
  }
  return true;
}
