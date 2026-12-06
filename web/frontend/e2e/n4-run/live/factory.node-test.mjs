// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { ADAPTER_CONTRACTS, assertAdapter } from "../contracts.mjs";
import { createFakePorts } from "./fake-ports.mjs";
import { createLiveAdapterBundle } from "./factory.mjs";

const BOOKING_ID = "booking-live-factory-test";
const MANIFEST = Object.freeze({
  model_provider_route: "approved-synthetic-route",
  seed_identity: Object.freeze({ fixture_id: "n4-capture-arena-seed-v1" }),
  caps: Object.freeze({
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
  }),
});
const INPUT = Object.freeze({
  bookingId: BOOKING_ID,
  manifest: MANIFEST,
  runId: "n4-20261207T120000Z-factory-test",
  manifestDigest: "a".repeat(64),
  bookingDigest: "b".repeat(64),
  preflightDigest: "c".repeat(64),
  targetUrl: "https://neq-n4.example.org/join",
  repositoryRoot: "/srv/n4-fake-root/project",
  cell: Object.freeze({
    host: "linux-arm64",
    client: "windows-chrome",
  }),
});

test("factory builds all N4 adapters over injected fake ports", async () => {
  const fake = createFakePorts();
  const bundle = await createLiveAdapterBundle(INPUT, {
    authorization: BOOKING_ID,
    ports: fake.ports,
  });
  const expectedNames = Object.keys(ADAPTER_CONTRACTS)
    .filter((name) => name !== "EvidenceSink")
    .sort();
  assert.deepEqual(Object.keys(bundle.adapters).sort(), expectedNames);
  for (const [name, adapter] of Object.entries(bundle.adapters)) {
    assert.equal(assertAdapter(name, adapter), adapter);
  }
  assert.deepEqual(bundle.fixture, {
    fixture_id: "n4-capture-arena-seed-v1",
    sha256: "1".repeat(64),
  });
  assert.deepEqual(bundle.providerIdentity, {
    model: "synthetic-model",
    provider: "synthetic-provider",
  });
  assert.deepEqual(
    fake.calls.map(({ port, method }) => `${port}.${method}`),
    ["HostPort.fixtureIdentity", "ProviderPort.identity"],
  );
  assert.equal((await bundle.adapters.Clock.monotonic()), 0);
});

test("factory checks exact authorization before loading or touching ports", async () => {
  let loaderCalls = 0;
  await assert.rejects(
    createLiveAdapterBundle(INPUT, {
      authorization: `${BOOKING_ID} `,
      loadRealPorts: async () => {
        loaderCalls += 1;
        return createFakePorts().ports;
      },
    }),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(loaderCalls, 0);
});

test("factory fails closed before loading production ports for unfrozen route or seed", async () => {
  const fake = createFakePorts();
  let loaderCalls = 0;
  await assert.rejects(
    createLiveAdapterBundle({
      ...INPUT,
      manifest: {
        ...MANIFEST,
        model_provider_route: null,
      },
    }, {
      authorization: BOOKING_ID,
      loadRealPorts: async () => {
        loaderCalls += 1;
        return fake.ports;
      },
    }),
    { code: "live_adapters_unavailable" },
  );
  assert.equal(loaderCalls, 0);
  assert.deepEqual(fake.calls, []);
});

test("factory rejects unsafe URL, cell, or sandbox before loading ports", async (t) => {
  for (const [name, mutate, expectedCode] of [
    [
      "localhost target",
      (input) => ({ ...input, targetUrl: "https://localhost/join" }),
      "live_adapters_unavailable",
    ],
    [
      "LAN target",
      (input) => ({ ...input, targetUrl: "https://192.168.1.5/join" }),
      "live_adapters_unavailable",
    ],
    ["unknown client", (input) => ({
      ...input,
      cell: { ...input.cell, client: "unknown-browser" },
    }), "live_adapters_unavailable"],
    [
      "unsafe root",
      (input) => ({ ...input, repositoryRoot: "/tmp/neq" }),
      "evidence_path_invalid",
    ],
  ]) {
    await t.test(name, async () => {
      let loaderCalls = 0;
      await assert.rejects(
        createLiveAdapterBundle(mutate(INPUT), {
          authorization: BOOKING_ID,
          loadRealPorts: async () => {
            loaderCalls += 1;
            return createFakePorts().ports;
          },
        }),
        { code: expectedCode },
      );
      assert.equal(loaderCalls, 0);
    });
  }
});

test("authorized production loader remains fail-closed and performs no I/O", async () => {
  await assert.rejects(
    createLiveAdapterBundle(INPUT, {
      authorization: BOOKING_ID,
    }),
    { code: "live_adapters_unavailable" },
  );
});

test("real ports remain lazy-only and the production stub has no I/O surface", () => {
  const factorySource = readFileSync(new URL("./factory.mjs", import.meta.url), "utf8");
  const realPortsSource = readFileSync(
    new URL("./real-ports.mjs", import.meta.url),
    "utf8",
  );
  const sysSource = readFileSync(
    new URL("./real-ports-sys.mjs", import.meta.url),
    "utf8",
  );
  assert.match(factorySource, /await import\("\.\/real-ports\.mjs"\)/);
  assert.doesNotMatch(
    factorySource,
    /^\s*import\s+[^;\n]*["']\.\/real-ports\.mjs["']/m,
  );
  assert.match(realPortsSource, /export async function createRealPorts/);
  assert.doesNotMatch(
    realPortsSource,
    /from ["']node:(?:child_process|fs|http|https|net|tls|dgram)["']/,
  );
  assert.doesNotMatch(realPortsSource, /(?<!sys\.)\bprocess\./);
  assert.match(realPortsSource, /assertRealPortsArmed/);
  assert.match(sysSource, /export function createNodeRealPortsSys/);
});
