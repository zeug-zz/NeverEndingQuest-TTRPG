// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import {
  LIVE_PORT_CONTRACTS,
  assertLivePorts,
} from "./ports.contract.mjs";
import { createFakePorts } from "./fake-ports.mjs";

test("port contract is exact and rejects widened or inherited authority", () => {
  const { ports } = createFakePorts();
  assert.equal(assertLivePorts(ports), ports);

  assert.throws(
    () => assertLivePorts({ ...ports, spawn: () => {} }),
    { code: "adapter_contract_invalid" },
  );
  assert.throws(
    () => assertLivePorts(Object.create(ports)),
    { code: "adapter_contract_invalid" },
  );

  const widenedHost = {
    ...ports.HostPort,
    execute: () => {},
  };
  assert.throws(
    () => assertLivePorts({ ...ports, HostPort: widenedHost }),
    { code: "adapter_contract_invalid" },
  );
  assert.deepEqual(
    Object.keys(ports).sort(),
    Object.keys(LIVE_PORT_CONTRACTS).sort(),
  );
});

test("fake ports start inert and record only explicitly invoked methods", async () => {
  const fake = createFakePorts();
  assert.deepEqual(fake.calls, []);

  const prepared = await fake.ports.HostPort.prepareIsolatedCopy({
    runId: "n4-20261207T120000Z-test",
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: "n4-capture-arena-seed-v1",
  });
  assert.equal(prepared.sandboxRoot, "tmp/combat_capture");
  assert.deepEqual(
    fake.calls.map(({ port, method }) => ({ port, method })),
    [{ port: "HostPort", method: "prepareIsolatedCopy" }],
  );
  assert.equal(fake.calls[0].args[0].port, undefined);
});

test("fake ports support deterministic method results and fail injection", async () => {
  const fake = createFakePorts({
    overrides: {
      TunnelPort: {
        start: () => ({ started: false }),
      },
    },
    failures: {
      HostPort: {
        kill: "stop_failed",
      },
    },
  });

  assert.deepEqual(await fake.ports.TunnelPort.start({ host: "linux-arm64" }), {
    started: false,
  });
  await assert.rejects(
    fake.ports.HostPort.kill({ pid: 83601 }),
    /stop_failed/,
  );
  assert.deepEqual(
    fake.calls.map(({ port, method }) => `${port}.${method}`),
    ["TunnelPort.start", "HostPort.kill"],
  );
});
