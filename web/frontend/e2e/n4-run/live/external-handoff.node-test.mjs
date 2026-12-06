// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import { createFakePorts } from "./fake-ports.mjs";
import { createExternalClientHandoff } from "./external-handoff.mjs";

const TARGET = "https://neq-n4.example.org/join";

test("handoff returns a lane-bound player adapter without moving secrets into descriptors", async () => {
  const fake = createFakePorts();
  const handoff = createExternalClientHandoff({
    ports: fake.ports,
    targetUrl: TARGET,
  });
  const lane = await handoff.requestLane({
    host: "linux-arm64",
    client: "windows-chrome",
    scenario: "S1",
    partyShape: "1pc",
  });
  assert.equal(lane.url, TARGET);
  assert.equal(typeof lane.client.login, "function");
  assert.equal(Object.hasOwn(lane, "credential"), false);
  const request = fake.calls.find((call) =>
    call.port === "ExternalClientHandoffPort"
  );
  assert.equal(request.args[0].targetUrl, TARGET);
});

test("handoff rejects malformed/unapproved lane identity and non-public URL", async () => {
  const fake = createFakePorts();
  const handoff = createExternalClientHandoff({
    ports: fake.ports,
    targetUrl: TARGET,
  });
  for (const request of [
    {
      host: "unknown",
      client: "windows-chrome",
      scenario: "S1",
      partyShape: "1pc",
    },
    {
      host: "linux-arm64",
      client: "windows-chrome",
      scenario: "S9",
      partyShape: "1pc",
    },
    {
      host: "linux-arm64",
      client: "windows-chrome",
      scenario: "S1",
      partyShape: "2pc",
    },
  ]) {
    await assert.rejects(handoff.requestLane(request), {
      code: "external_lane_unavailable",
    });
  }
  assert.throws(
    () => createExternalClientHandoff({
      ports: fake.ports,
      targetUrl: "http://localhost:8370",
    }),
    { code: "external_lane_unavailable" },
  );
  assert.equal(fake.calls.length, 0);
});
