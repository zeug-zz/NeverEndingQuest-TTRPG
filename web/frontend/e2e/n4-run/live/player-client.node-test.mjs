// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import { createFakePorts } from "./fake-ports.mjs";
import { createPlayerClient } from "./player-client.mjs";

const TARGET = "https://neq-n4.example.org/join";
const CREDENTIAL = Object.freeze({
  kind: "credential-handle",
  handle: "fake-player-1",
});

function clientSetup(overrides = {}) {
  const fake = createFakePorts(overrides);
  const client = createPlayerClient({
    ports: fake.ports,
    targetUrl: TARGET,
    host: "linux-arm64",
    client: "windows-chrome",
    laneId: "fake-lane-1",
  });
  return { fake, client };
}

test("player client forwards requests only to the bound public URL and lane", async () => {
  const { fake, client } = clientSetup();
  assert.deepEqual(await client.identity(), {
    os: "windows",
    os_version: "fake-os",
    browser: "chrome",
    browser_version: "1.0.0",
  });
  assert.deepEqual(await client.login(TARGET, CREDENTIAL), {
    accepted: true,
    status: 200,
  });
  const login = fake.calls.find((call) => call.method === "login");
  assert.equal(login.args[0].targetUrl, TARGET);
  assert.equal(login.args[0].laneId, "fake-lane-1");
  assert.deepEqual(login.args[0].credentialHandle, CREDENTIAL);
  assert.equal((await client.exportBundle({
    rows: [{ scenario: "S1", party_shape: "1pc" }],
  })).rowCount, 1);
  assert.deepEqual(await client.disconnect(), { disconnected: true });
});

test("player client rejects local, credentialed, wrong-origin, and malformed targets before I/O", async () => {
  const { fake, client } = clientSetup();
  for (const url of [
    "http://neq-n4.example.org/join",
    "https://127.0.0.1:8360/join",
    "https://localhost/join",
    "https://user:pass@neq-n4.example.org/join",
    "https://other.example.org/join",
  ]) {
    await assert.rejects(client.login(url, CREDENTIAL), {
      code: "external_lane_unavailable",
    });
  }
  assert.equal(fake.calls.some((call) => call.method === "login"), false);
});

test("player client strips untrusted port response fields and validates proof", async () => {
  const { fake, client } = clientSetup({
    overrides: {
      PlayerPort: {
        probeHostOnlySurface: () => ({
          denied: true,
          privateBody: "must-not-escape",
        }),
      },
    },
  });
  assert.equal(
    await client.probeHostOnlySurface({
      operation: { kind: "http", name: "/host-only" },
    }),
    "not-denied",
  );
  assert.equal(
    (await client.exportBundle({
      rows: [{ scenario: "S1", party_shape: "1pc" }],
    })).external_network_proof.forwarded_client_ip_headers_trusted,
    false,
  );
  assert.ok(fake.calls.length >= 2);
});
