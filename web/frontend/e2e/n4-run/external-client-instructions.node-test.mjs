// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";
import { canonicalize } from "./agent/canonical-json.mjs";
import {
  generateOperatorInstructionSheet,
  verifyOperatorInstructionSheet,
} from "./agent/instructions.mjs";
import {
  parseOperatorAgentArgv,
  runOperatorAgentCli,
} from "./agent/agent-cli.mjs";
import {
  makeSignedFixture,
  SCRIPT_START,
} from "./agent/external-client-test-support.mjs";

const RETURN_CHANNEL = "approved evidence room 4";
const PLAYER_CREDENTIAL = "player-credential-sentinel-not-for-sheet";
const INVITATION_PATTERN = /https:\/\/invite\.invalid\/private-sentinel/;

function instructionInput(fixture) {
  return {
    scriptBytes: fixture.scriptBytes,
    claimsBytes: fixture.claimsBytes,
    targetUrl: fixture.targetUrl,
    trustedPublicKeySha256: fixture.trustedPublicKeySha256,
    nowUtc: fixture.nowUtc,
    privateReturnChannel: RETURN_CHANNEL,
  };
}

function makePromptIo(token, events) {
  class FakeInput extends EventEmitter {
    constructor() {
      super();
      this.isTTY = true;
      this.raw = false;
    }

    setRawMode(value) {
      this.raw = value;
      events.push(`raw-${value}`);
    }

    resume() {
      events.push("prompt-resume");
      queueMicrotask(() => this.emit("data", Buffer.from(`${token}\n`)));
    }

    pause() {
      events.push("prompt-pause");
    }
  }

  const input = new FakeInput();
  const output = {
    isTTY: true,
    writes: [],
    write(value) {
      this.writes.push(value);
      events.push("prompt-output");
      return true;
    },
  };
  return { input, output };
}

function makeCliBoundary(fixture, events) {
  const fakeTime = {
    monotonic: async () => 0,
    sleep: async () => {},
  };
  const runnerClient = {
    async login() {
      events.push("client-login");
      return { accepted: true, status: 200 };
    },
    async snapshot() {
      events.push("client-snapshot");
      return {
        snapshot_sha256: "1".repeat(64),
        event_cursor: 1,
        revision: 1,
        processing_state: "idle",
        roster_count: 1,
      };
    },
  };
  const runnerLocal = {
    async collect() {
      events.push("collect");
      return {
        scenario_id: "S1",
        rows_sha256: "2".repeat(64),
        observation_count: 2,
      };
    },
  };
  const bundleRows = [{
    scenario: "S1",
    party_shape: "1pc",
    result: {
      cell: fixture.script.cell,
      scenario: "S1",
      party_shape: "1pc",
      seed_identity: fixture.claimsEnvelope.claims.seed_identity,
      client: fixture.claimsEnvelope.claims.client,
      external_network_proof: {
        client_egress_sha256: "3".repeat(64),
        host_egress_sha256: "4".repeat(64),
      },
      assertions: [{
        id: "s1-login",
        expected: "login accepted",
        observed: "status 200",
        verdict: "ok",
      }],
    },
    artifacts: [],
  }];
  return {
    readFile: async (path) => {
      events.push(`read-${path}`);
      if (path === "script.json") return fixture.scriptBytes;
      if (path === "claims.json") return fixture.claimsBytes;
      throw new TypeError("unexpected_fake_path");
    },
    targetUrl: fixture.targetUrl,
    trustedPublicKeySha256: fixture.trustedPublicKeySha256,
    promptIo: makePromptIo(fixture.token, events),
    sys: fixture.sys,
    runner: {
      client: runnerClient,
      lane: {
        async identity() {
          events.push("lane-identity");
          return fixture.claimsEnvelope.claims.client;
        },
      },
      credentials: {
        async get(reference) {
          events.push(`credential-${reference}`);
          return Object.freeze({
            kind: "credential-handle",
            handle: `fake-${reference}-credential`,
          });
        },
      },
      canaries: {
        async get() {
          throw new TypeError("unexpected_canary_access");
        },
      },
      local: runnerLocal,
      clock: fakeTime,
      async readBundleRows({ authorization, runResult }) {
        events.push("bundle-rows");
        assert.equal(authorization.scriptSha256, fixture.script.script_sha256);
        assert.equal(runResult.status, "READY_FOR_PRIMARY_REVIEW");
        return bundleRows;
      },
    },
    async writeBundle(input) {
      events.push("bundle-write");
      assert.equal(input.outputDirectory, "bundle-output");
      assert.equal(input.segments.length, 1);
      assert.equal(input.segments[0].authorization.tokenConsumption.uses, 1);
      assert.deepEqual(input.segments[0].rows, bundleRows);
      assert.equal(JSON.stringify(input).includes(fixture.token), false);
      return {
        status: "READY_FOR_PRIMARY_REVIEW",
        bundle_sha256: "5".repeat(64),
        row_count: 1,
      };
    },
    sideEffects: {
      network: 0,
      listener: 0,
      browserLaunch: 0,
      provider: 0,
      tunnel: 0,
      hostControl: 0,
    },
  };
}

test("the booking sheet binds signatures, the exact target, proof, return, expiry, and stop rules without secrets", async () => {
  const fixture = await makeSignedFixture({ nowUtc: SCRIPT_START });
  const input = instructionInput(fixture);
  const sheet = generateOperatorInstructionSheet(input);

  assert.match(sheet, /Booking: booking-n4-20300405/);
  assert.match(sheet, /Cell: macos-arm64__windows-chrome/);
  assert.match(sheet, /Exact booked target hostname: quest-lane\.example\.net/);
  assert.match(sheet, new RegExp(fixture.script.script_sha256));
  assert.match(sheet, new RegExp(fixture.trustedPublicKeySha256));
  assert.match(sheet, /2030-04-05T10:00:00Z/);
  assert.match(sheet, /hidden no-echo prompt/);
  assert.match(sheet, /not a standalone launcher/);
  assert.match(sheet, /approved launcher accepts only/);
  assert.doesNotMatch(sheet, /node agent-cli\.mjs/);
  assert.match(sheet, /DNS A\/AAAA/);
  assert.match(sheet, /certificate SAN hostname match/);
  assert.match(sheet, /outside the host LAN/);
  assert.match(sheet, /approved evidence room 4/);
  assert.match(sheet, /Stop conditions/);
  assert.doesNotMatch(sheet, new RegExp(fixture.token));
  assert.doesNotMatch(sheet, new RegExp(PLAYER_CREDENTIAL));
  assert.doesNotMatch(sheet, INVITATION_PATTERN);
  assert.doesNotMatch(
    sheet,
    new RegExp(fixture.primaryPrivateKey.export({
      format: "pem",
      type: "pkcs8",
    }).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")),
  );
  assert.equal(fixture.calls.replayLedgerWrites.length, 0);
  assert.equal(fixture.calls.networkRequests, 0);

  assert.deepEqual(verifyOperatorInstructionSheet({
    ...input,
    sheet,
  }), { valid: true, reason: null });
  assert.deepEqual(verifyOperatorInstructionSheet({
    ...input,
    sheet: `${sheet}changed`,
  }), { valid: false, reason: "instruction_sheet_mismatch" });
  assert.deepEqual(verifyOperatorInstructionSheet({
    ...input,
    targetUrl: "https://other.example.net/",
    sheet,
  }), { valid: false, reason: "script_scope_mismatch" });
});

test("the instruction generator refuses unknown fields and unsafe private return channel labels", async () => {
  const fixture = await makeSignedFixture();
  const input = instructionInput(fixture);
  assert.throws(() => generateOperatorInstructionSheet({
    ...input,
    token: fixture.token,
  }), /instruction_input_invalid/);
  assert.throws(() => generateOperatorInstructionSheet({
    ...input,
    privateReturnChannel: "https://private.invalid/return",
  }), /instruction_input_invalid/);
  assert.throws(() => generateOperatorInstructionSheet({
    ...input,
    privateReturnChannel: "credential vault",
  }), /instruction_input_invalid/);

  const invalidDigest = JSON.parse(
    new TextDecoder().decode(fixture.scriptBytes),
  );
  invalidDigest.script_sha256 = "0".repeat(64);
  assert.throws(() => generateOperatorInstructionSheet({
    ...input,
    scriptBytes: new TextEncoder().encode(canonicalize(invalidDigest)),
  }), /script_digest_mismatch/);

  const invalidClaims = structuredClone(fixture.claimsEnvelope);
  invalidClaims.claims_signature =
    invalidClaims.claims_signature[0] === "A"
      ? `B${invalidClaims.claims_signature.slice(1)}`
      : `A${invalidClaims.claims_signature.slice(1)}`;
  assert.throws(() => generateOperatorInstructionSheet({
    ...input,
    claimsBytes: new TextEncoder().encode(canonicalize(invalidClaims)),
  }), /agent_claims_signature_invalid/);
});

test("argv parser accepts only the three file options and rejects secret-looking values", () => {
  assert.deepEqual(parseOperatorAgentArgv([
    "--script", "signed-script.json",
    "--claims", "signed-claims.json",
    "--bundle-out", "bundle-output",
  ]), {
    script: "signed-script.json",
    claims: "signed-claims.json",
    bundleOut: "bundle-output",
  });

  const valid = [
    "--script", "signed-script.json",
    "--claims", "signed-claims.json",
    "--bundle-out", "bundle-output",
  ];
  const invalidArgv = [
    [...valid, "--unknown", "extra"],
    ["--script", "one.json", "--script", "two.json", "--claims", "claims.json", "--bundle-out", "out"],
    ["--script", "one.json", "--claims", "claims.json"],
    [...valid, "positional"],
    ["--script", `${"A".repeat(43)}.json`, "--claims", "claims.json", "--bundle-out", "out"],
    ["--script", "token=raw-value", "--claims", "claims.json", "--bundle-out", "out"],
    ["--script", "player-credential-sentinel", "--claims", "claims.json", "--bundle-out", "out"],
    ["--script", "https://invite.invalid/private", "--claims", "claims.json", "--bundle-out", "out"],
    ["--script", "Bearer private-value", "--claims", "claims.json", "--bundle-out", "out"],
    ["--script", "-----BEGIN ED25519 PRIVATE KEY-----", "--claims", "claims.json", "--bundle-out", "out"],
    ["--script", "-signed-script.json", "--claims", "claims.json", "--bundle-out", "out"],
  ];
  for (const argv of invalidArgv) {
    assert.throws(() => parseOperatorAgentArgv(argv), /agent_cli_arguments_invalid/);
  }
});

test("CLI verifies, prompts without echo, consumes, runs, and bundles only through injected fakes", async () => {
  const fixture = await makeSignedFixture({ nowUtc: SCRIPT_START });
  const events = [];
  const boundary = makeCliBoundary(fixture, events);
  const result = await runOperatorAgentCli({
    argv: [
      "--script", "script.json",
      "--claims", "claims.json",
      "--bundle-out", "bundle-output",
    ],
    boundary,
  });

  assert.deepEqual(result, {
    status: "READY_FOR_PRIMARY_REVIEW",
    booking_id: fixture.script.booking_id,
    run_id: fixture.script.run_id,
    cell: fixture.script.cell,
    script_sha256: fixture.script.script_sha256,
    bundle_sha256: "5".repeat(64),
    row_count: 1,
  });
  assert.equal(fixture.calls.replayLedgerWrites.length, 1);
  assert.equal(fixture.calls.networkRequests, 0);
  assert.equal(boundary.promptIo.input.raw, false);
  assert.equal(boundary.promptIo.output.writes.some((value) =>
    value.includes(fixture.token)
  ), false);
  assert.deepEqual(boundary.sideEffects, {
    network: 0,
    listener: 0,
    browserLaunch: 0,
    provider: 0,
    tunnel: 0,
    hostControl: 0,
  });
  assert.ok(events.indexOf("read-script.json") < events.indexOf("prompt-resume"));
  assert.ok(events.indexOf("prompt-resume") < events.indexOf("client-login"));
  assert.ok(events.indexOf("client-login") < events.indexOf("client-snapshot"));
  assert.ok(events.indexOf("collect") < events.indexOf("bundle-write"));
  assert.equal(events.at(-1), "bundle-write");
});

test("CLI refuses argv secrets before invoking any injected boundary", async () => {
  let calls = 0;
  const result = await runOperatorAgentCli({
    argv: [
      "--script", `${"A".repeat(43)}.json`,
      "--claims", "claims.json",
      "--bundle-out", "bundle-output",
    ],
    boundary: {
      readFile: async () => {
        calls += 1;
        throw new TypeError("should_not_read");
      },
    },
  });
  assert.deepEqual(result, {
    status: "BLOCKED",
    reason: "agent_cli_arguments_invalid",
  });
  assert.equal(calls, 0);
});

test("invalid signatures or target bindings refuse before opening the token prompt", async () => {
  const fixture = await makeSignedFixture();
  const events = [];
  const boundary = makeCliBoundary(fixture, events);
  boundary.targetUrl = "https://wrong-target.example.net/";

  const result = await runOperatorAgentCli({
    argv: [
      "--script", "script.json",
      "--claims", "claims.json",
      "--bundle-out", "bundle-output",
    ],
    boundary,
  });
  assert.deepEqual(result, {
    status: "BLOCKED",
    reason: "script_scope_mismatch",
  });
  assert.equal(events.includes("prompt-resume"), false);
  assert.equal(fixture.calls.replayLedgerWrites.length, 0);
  assert.equal(fixture.calls.networkRequests, 0);
});

test("CLI refuses to write a bundle after a blocked runner result", async () => {
  const fixture = await makeSignedFixture({ nowUtc: SCRIPT_START });
  const events = [];
  const boundary = makeCliBoundary(fixture, events);
  boundary.runner.lane.identity = async () => ({
    os: "linux",
    os_version: "test",
    browser: "firefox",
    browser_version: "test",
  });

  const result = await runOperatorAgentCli({
    argv: [
      "--script", "script.json",
      "--claims", "claims.json",
      "--bundle-out", "bundle-output",
    ],
    boundary,
  });
  assert.deepEqual(result, {
    status: "BLOCKED",
    reason: "lane_mismatch",
  });
  assert.equal(events.includes("bundle-write"), false);
  assert.equal(fixture.calls.networkRequests, 0);
});

test("prompt test boundary uses an in-memory terminal and has no real I/O handles", () => {
  const events = [];
  const prompt = makePromptIo("B".repeat(43), events);
  assert.equal(prompt.input.isTTY, true);
  assert.equal(prompt.output.isTTY, true);
  assert.equal(prompt.input instanceof EventEmitter, true);
  assert.equal(prompt.output.writes.length, 0);
});
