// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import { createFakePorts } from "./fake-ports.mjs";
import { createTunnelController } from "./tunnel-controller.mjs";

const TARGET = "https://neq-n4.example.org/join";
const RUN = "n4-20261207T120000Z-test";

test("tunnel controller pins the public target and fixed local ports", async () => {
  const fake = createFakePorts();
  const tunnel = createTunnelController({ ports: fake.ports, targetUrl: TARGET });
  assert.deepEqual(
    await tunnel.start({ host: "linux-arm64", runId: RUN }),
    { started: true, hostname: "neq-n4.example.org" },
  );
  const start = fake.calls.find((call) => call.method === "start");
  assert.equal(start.args[0].localPort, 8360);
  assert.equal(start.args[0].playerPort, 8370);
  assert.equal(start.args[0].targetHostname, "neq-n4.example.org");

  const observation = await tunnel.companionStatus();
  assert.equal(observation.matchingCandidates, 1);
  assert.deepEqual(
    await tunnel.interruptOwnedCompanion({
      maxSeconds: 60,
      expectedIdentityHash: observation.identityHash,
    }),
    { signalSent: true },
  );
  assert.deepEqual(
    await tunnel.waitRecovered({ deadlineMonotonic: 15 }),
    { recovered: true },
  );
  assert.deepEqual(await tunnel.stopOwned(), { stopped: true });
  assert.equal(
    (await tunnel.provePublicUrlUnreachable({
      hostname: "neq-n4.example.org",
    })).unreachable,
    true,
  );
});

test("tunnel refuses bad target, mismatched companion identity, and overlong interruption", async () => {
  const fake = createFakePorts();
  assert.throws(
    () => createTunnelController({
      ports: fake.ports,
      targetUrl: "https://127.0.0.1:8360",
    }),
    { code: "adapter_contract_invalid" },
  );
  const tunnel = createTunnelController({ ports: fake.ports, targetUrl: TARGET });
  await tunnel.start({ host: "linux-arm64", runId: RUN });
  const status = await tunnel.companionStatus();
  await assert.rejects(
    tunnel.interruptOwnedCompanion({
      maxSeconds: 61,
      expectedIdentityHash: status.identityHash,
    }),
    { code: "adapter_contract_invalid" },
  );
  await assert.rejects(
    tunnel.interruptOwnedCompanion({
      maxSeconds: 60,
      expectedIdentityHash: "f".repeat(64),
    }),
    { code: "adapter_contract_invalid" },
  );
  assert.equal(fake.calls.some((call) =>
    call.method === "interruptOwnedCompanion"
  ), false);
});
