// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import { N4RunError } from "../contracts.mjs";
import { createProviderLedger } from "./provider-ledger.mjs";

const CAPS = Object.freeze({
  provider_attempts: Object.freeze({
    per_scenario_per_host_run: Object.freeze({ attempts: 2 }),
    per_host_run: Object.freeze({ attempts: 3 }),
    both_host_runs: Object.freeze({ attempts: 4 }),
  }),
  provider_cost_usd_cents: Object.freeze({
    per_scenario_per_host_run: Object.freeze({ usd_cents: 10 }),
    per_host_run: Object.freeze({ usd_cents: 20 }),
    both_host_runs: Object.freeze({ usd_cents: 30 }),
  }),
});

function reserve(ledger, changes = {}) {
  return ledger.reserve({
    host: "linux-arm64",
    scenario: "S2",
    task: "shared-play",
    maxCostCents: 5,
    ...changes,
  });
}

test("provider ledger reserves before dispatch and enforces attempt and cost caps", () => {
  const ledger = createProviderLedger({ caps: CAPS });
  const first = reserve(ledger);
  const second = reserve(ledger, { task: "combat" });
  assert.equal(first.granted, true);
  assert.equal(second.granted, true);
  assert.deepEqual(reserve(ledger, { task: "third" }), {
    granted: false,
    reason: "cap_attempts",
  });

  ledger.record(
    { reservationId: first.reservationId, maxCostCents: 5 },
    { cost_cents: 3 },
  );
  ledger.record(
    { reservationId: second.reservationId, maxCostCents: 5 },
    { cost_cents: 4 },
  );
  assert.deepEqual(ledger.totals(), {
    attempts: 2,
    cost_cents: 7,
    unknown_cost_count: 0,
  });

  const costLedger = createProviderLedger({ caps: CAPS });
  const costly = reserve(costLedger, { maxCostCents: 8 });
  costLedger.record(
    { reservationId: costly.reservationId, maxCostCents: 8 },
    { cost_cents: 8 },
  );
  assert.deepEqual(reserve(costLedger, { maxCostCents: 3 }), {
    granted: false,
    reason: "cap_cost",
  });
});

test("unknown cost is charged at the reservation maximum and recorded unknown", () => {
  const ledger = createProviderLedger({ caps: CAPS });
  const decision = reserve(ledger);
  const recorded = ledger.record(
    { reservationId: decision.reservationId, maxCostCents: 5 },
    { cost_cents: "unknown" },
  );
  assert.deepEqual(recorded, {
    recorded: true,
    chargedCostCents: 5,
    costUnknown: true,
    overReservation: false,
  });
  assert.deepEqual(ledger.totals(), {
    attempts: 1,
    cost_cents: 5,
    unknown_cost_count: 1,
  });
});

test("malformed caps, requests, and duplicate reservations fail closed", () => {
  assert.throws(
    () => createProviderLedger({ caps: { ...CAPS, extra: true } }),
    (error) => error instanceof N4RunError &&
      error.code === "provider_ledger_invalid",
  );
  const ledger = createProviderLedger({ caps: CAPS });
  assert.throws(
    () => reserve(ledger, { host: "localhost" }),
    (error) => error instanceof N4RunError &&
      error.code === "provider_ledger_invalid",
  );
  const decision = reserve(ledger);
  const reservation = {
    reservationId: decision.reservationId,
    maxCostCents: 5,
  };
  ledger.record(reservation, { cost_cents: 1 });
  assert.throws(
    () => ledger.record(reservation, { cost_cents: 1 }),
    (error) => error instanceof N4RunError &&
      error.code === "provider_ledger_invalid",
  );
});

test("actual over-reservation cost is recorded for the driver to classify as FAIL", () => {
  const ledger = createProviderLedger({ caps: CAPS });
  const decision = reserve(ledger);
  const recorded = ledger.record(
    { reservationId: decision.reservationId, maxCostCents: 5 },
    { cost_cents: 8 },
  );
  assert.equal(recorded.chargedCostCents, 8);
  assert.equal(recorded.overReservation, true);
  assert.equal(ledger.totals().cost_cents, 8);
});
