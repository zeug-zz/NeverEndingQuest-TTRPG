// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { createHash, sign as signBytes } from "node:crypto";
import { EventEmitter } from "node:events";
import test from "node:test";
import {
  authorizationReceiptSha256,
  authorizeOperatorAgent,
} from "./agent/authorization.mjs";
import { readAgentTokenNoEcho } from "./agent/no-echo-prompt.mjs";
import {
  assertTokenCurrent,
  issueOneTimeToken,
  markIssuerTokenConsumed,
} from "./agent/token.mjs";
import { canonicalize } from "./agent/canonical-json.mjs";
import {
  ISSUE_TIME,
  makeBaseScript,
  makeFakeSystem,
  makeKeyPair,
  makeScope,
  makeSignedFixture,
  signClaimsEnvelope,
  SCRIPT_END,
  TARGET_URL,
} from "./agent/external-client-test-support.mjs";

function authorizationInput(fixture, overrides = {}) {
  return {
    scriptBytes: fixture.scriptBytes,
    claimsBytes: fixture.claimsBytes,
    token: fixture.token,
    targetUrl: fixture.targetUrl,
    trustedPublicKeySha256: fixture.trustedPublicKeySha256,
    sys: fixture.sys,
    ...overrides,
  };
}

test("issuer generates and binds a raw 256-bit token without writing it to the private ledger", async () => {
  const fixture = await makeSignedFixture();
  const rawSecret = Buffer.from(fixture.token, "base64url");
  const expectedHash = createHash("sha256").update(rawSecret).digest("hex");
  rawSecret.fill(0);

  assert.match(fixture.token, /^[A-Za-z0-9_-]{43}$/);
  assert.equal(fixture.tokenSha256, expectedHash);
  assert.deepEqual(fixture.calls.randomSizes, [32, 16]);
  assert.equal(fixture.calls.issuerLedgerWrites.length, 1);
  const stored = fixture.calls.issuerLedgerWrites[0];
  assert.equal(stored.tokenSha256, expectedHash);
  assert.equal(stored.storeOnlyHashAndClaims, true);
  assert.equal(stored.mode, 0o600);
  assert.equal(stored.currentUserOnly, true);
  assert.equal(stored.createOnly, true);
  assert.equal(Buffer.from(stored.claimsBytes).includes(Buffer.from(fixture.token)), false);
  assert.equal(JSON.stringify(stored).includes(fixture.token), false);
  assert.equal(fixture.claimsEnvelope.claims.script_sha256, fixture.script.script_sha256);
  assert.equal(fixture.claimsEnvelope.claims.booking_id, fixture.script.booking_id);
  assert.equal(fixture.claimsEnvelope.claims.cell, fixture.script.cell);
  assert.equal(fixture.calls.networkRequests, 0);
});

test("issuer snapshots the signed scope before asynchronous clock and random boundaries", async () => {
  const keys = makeKeyPair();
  const script = makeBaseScript();
  const scriptBytes = new TextEncoder().encode(canonicalize(script));
  const scriptSignature = signBytes(
    null,
    scriptBytes,
    keys.primaryPrivateKey,
  ).toString("base64url");
  const scope = makeScope(keys.agentPublicKeyPem);
  const fake = makeFakeSystem({ issueAt: ISSUE_TIME });
  fake.sys.clock.nowUtc = async () => {
    scope.operator_label = "mutated-after-issuer-entry";
    scope.seed_identity.sha256 = "0".repeat(64);
    return ISSUE_TIME;
  };

  const issued = await issueOneTimeToken({
    scriptBytes,
    scriptSignature,
    scope,
    primaryPrivateKey: keys.primaryPrivateKey,
    primaryPublicKeyPem: keys.primaryPublicKeyPem,
    sys: fake.sys,
  });
  const envelope = JSON.parse(Buffer.from(issued.claimsBytes).toString("utf8"));
  assert.equal(envelope.claims.operator_label, "external-operator-01");
  assert.equal(envelope.claims.seed_identity.sha256, "e".repeat(64));
  assert.equal(fake.calls.issuerLedgerWrites.length, 1);
});

test("the agent verifies signatures and consumes the scoped token before returning authorization", async () => {
  const fixture = await makeSignedFixture();
  const authorization = await authorizeOperatorAgent(authorizationInput(fixture));

  assert.equal(authorization.scriptSha256, fixture.script.script_sha256);
  assert.equal(authorization.claims.run_id, fixture.script.run_id);
  assert.equal(authorization.claims.cell, fixture.script.cell);
  assert.equal(authorization.tokenConsumption.consumed, true);
  assert.equal(authorization.tokenConsumption.uses, 1);
  assert.equal(fixture.calls.replayLedgerWrites.length, 1);
  const replayRecord = fixture.calls.replayLedgerWrites[0];
  assert.equal(replayRecord.tokenSha256, fixture.tokenSha256);
  assert.equal(replayRecord.mode, 0o600);
  assert.equal(replayRecord.currentUserOnly, true);
  assert.equal(replayRecord.createOnly, true);
  assert.equal(replayRecord.storeOnlyHashAndConsumption, true);
  assert.equal(JSON.stringify(replayRecord).includes(fixture.token), false);
  const serializedAuthorization = JSON.stringify(authorization);
  assert.equal(serializedAuthorization.includes(fixture.token), false);
  assert.equal(serializedAuthorization.includes(fixture.tokenSha256), false);
  assert.equal(serializedAuthorization.includes(fixture.tokenId), false);
  assert.equal(fixture.scriptBytes.includes(Buffer.from(fixture.token)), false);
  assert.equal(fixture.claimsBytes.includes(Buffer.from(fixture.token)), false);
  assert.match(authorizationReceiptSha256(authorization), /^[a-f0-9]{64}$/);
  assert.equal(await authorization.assertCurrent(), fixture.nowUtc);
  assert.equal(fixture.calls.networkRequests, 0);
});

test("wrong token, replay, expired token, bad key pin, and wrong target refuse before network or ledger effects", async () => {
  const wrongTokenFixture = await makeSignedFixture();
  const wrongToken = "A".repeat(43);
  await assert.rejects(
    authorizeOperatorAgent(authorizationInput(wrongTokenFixture, {
      token: wrongToken,
    })),
    /agent_token_invalid/,
  );
  assert.equal(wrongTokenFixture.calls.replayLedgerWrites.length, 0);
  assert.equal(wrongTokenFixture.calls.networkRequests, 0);

  const replayFixture = await makeSignedFixture();
  await authorizeOperatorAgent(authorizationInput(replayFixture));
  await assert.rejects(
    authorizeOperatorAgent(authorizationInput(replayFixture)),
    /agent_token_replay/,
  );
  assert.equal(replayFixture.calls.replayLedgerWrites.length, 2);
  assert.equal(replayFixture.calls.networkRequests, 0);

  const expiredFixture = await makeSignedFixture({ nowUtc: SCRIPT_END });
  await assert.rejects(
    authorizeOperatorAgent(authorizationInput(expiredFixture)),
    /script_window_invalid/,
  );
  assert.equal(expiredFixture.calls.replayLedgerWrites.length, 0);
  assert.equal(expiredFixture.calls.networkRequests, 0);

  const wrongPinFixture = await makeSignedFixture();
  await assert.rejects(
    authorizeOperatorAgent(authorizationInput(wrongPinFixture, {
      trustedPublicKeySha256: "f".repeat(64),
    })),
    /primary_key_pin_mismatch/,
  );
  assert.equal(wrongPinFixture.calls.replayLedgerWrites.length, 0);
  assert.equal(wrongPinFixture.calls.networkRequests, 0);

  const wrongTargetFixture = await makeSignedFixture();
  await assert.rejects(
    authorizeOperatorAgent(authorizationInput(wrongTargetFixture, {
      targetUrl: "https://wrong-target.example.net/",
    })),
    /script_scope_mismatch/,
  );
  assert.equal(wrongTargetFixture.calls.replayLedgerWrites.length, 0);
  assert.equal(wrongTargetFixture.calls.networkRequests, 0);
  assert.equal(TARGET_URL, wrongTargetFixture.targetUrl);
});

test("concurrent uses of the same token have one winner in the atomic replay ledger", async () => {
  const fixture = await makeSignedFixture();
  const results = await Promise.allSettled([
    authorizeOperatorAgent(authorizationInput(fixture)),
    authorizeOperatorAgent(authorizationInput(fixture)),
  ]);
  assert.equal(results.filter((result) => result.status === "fulfilled").length, 1);
  assert.equal(results.filter((result) =>
    result.status === "rejected" &&
    /agent_token_replay/.test(String(result.reason)),
  ).length, 1);
  assert.equal(fixture.calls.replayLedgerWrites.length, 2);
  assert.equal(fixture.calls.networkRequests, 0);
});

test("invalid signatures and claims scope refuse before consuming the secret", async () => {
  const signatureFixture = await makeSignedFixture();
  const badBytes = Buffer.from(signatureFixture.claimsBytes);
  const marker = Buffer.from(signatureFixture.scriptSignature);
  const position = badBytes.indexOf(marker);
  assert.notEqual(position, -1);
  badBytes[position] = badBytes[position] === 0x41 ? 0x42 : 0x41;
  await assert.rejects(
    authorizeOperatorAgent(authorizationInput(signatureFixture, {
      claimsBytes: badBytes,
    })),
    /agent_claims_signature_invalid|script_signature_invalid/,
  );
  assert.equal(signatureFixture.calls.replayLedgerWrites.length, 0);
  assert.equal(signatureFixture.calls.networkRequests, 0);

  const claimsSignatureFixture = await makeSignedFixture();
  const changedEnvelope = structuredClone(claimsSignatureFixture.claimsEnvelope);
  changedEnvelope.claims_signature =
    changedEnvelope.claims_signature[0] === "A"
      ? "B" + changedEnvelope.claims_signature.slice(1)
      : "A" + changedEnvelope.claims_signature.slice(1);
  const changedClaimsSignature = new TextEncoder().encode(canonicalize(changedEnvelope));
  await assert.rejects(
    authorizeOperatorAgent(authorizationInput(claimsSignatureFixture, {
      claimsBytes: changedClaimsSignature,
    })),
    /agent_claims_signature_invalid/,
  );
  assert.equal(claimsSignatureFixture.calls.replayLedgerWrites.length, 0);
  assert.equal(claimsSignatureFixture.calls.networkRequests, 0);

  const scopeFixture = await makeSignedFixture();
  const changedClaims = structuredClone(scopeFixture.claimsEnvelope.claims);
  changedClaims.booking_id = "other-booking";
  const claimsBytes = signClaimsEnvelope({
    claims: changedClaims,
    primaryPrivateKey: scopeFixture.primaryPrivateKey,
    primaryPublicKeyPem: scopeFixture.primaryPublicKeyPem,
    scriptSignature: scopeFixture.scriptSignature,
  });
  await assert.rejects(
    authorizeOperatorAgent(authorizationInput(scopeFixture, { claimsBytes })),
    /script_scope_mismatch/,
  );
  assert.equal(scopeFixture.calls.replayLedgerWrites.length, 0);
  assert.equal(scopeFixture.calls.networkRequests, 0);
});

test("token expiry is rechecked without needing to retain the raw token", async () => {
  const fixture = await makeSignedFixture();
  const authorization = await authorizeOperatorAgent(authorizationInput(fixture));
  fixture.sys.clock.nowUtc = async () => SCRIPT_END;
  await assert.rejects(authorization.assertCurrent(), /agent_token_expired/);
  await assert.rejects(
    assertTokenCurrent({
      claims: {
        issued_at_utc: fixture.claimsEnvelope.claims.issued_at_utc,
        not_after_utc: fixture.claimsEnvelope.claims.not_after_utc,
      },
      sys: fixture.sys,
    }),
    /agent_token_expired/,
  );
});

test("primary issuer marks a verified returned bundle as consumed exactly once", async () => {
  const fixture = await makeSignedFixture();
  const result = await markIssuerTokenConsumed({
    claims: fixture.claimsEnvelope.claims,
    bundleSha256: "9".repeat(64),
    sys: fixture.sys,
  });
  assert.equal(result.consumed, true);
  assert.equal(result.uses, 1);
  assert.equal(fixture.calls.issuerConsumedWrites.length, 1);
  const ledgerRecord = fixture.calls.issuerConsumedWrites[0];
  assert.equal(ledgerRecord.tokenSha256, fixture.tokenSha256);
  assert.equal(ledgerRecord.bundleSha256, "9".repeat(64));
  assert.equal(ledgerRecord.exactSingleUse, true);
  assert.equal(ledgerRecord.mode, 0o600);
  assert.equal(JSON.stringify(ledgerRecord).includes(fixture.token), false);
});

test("one-time token prompt disables echo and never writes entered data", async () => {
  class FakeInput extends EventEmitter {
    constructor() {
      super();
      this.isTTY = true;
      this.rawModes = [];
      this.paused = false;
    }

    setRawMode(enabled) {
      this.rawModes.push(enabled);
    }

    resume() {}

    pause() {
      this.paused = true;
    }
  }
  const input = new FakeInput();
  const output = {
    isTTY: true,
    writes: [],
    write(value) {
      this.writes.push(value);
      return true;
    },
  };
  const token = "Q".repeat(43);
  const pending = readAgentTokenNoEcho({ input, output });
  input.emit("data", Buffer.from(`${token}\r`));
  assert.equal(await pending, token);
  assert.deepEqual(input.rawModes, [true, false]);
  assert.equal(input.paused, true);
  assert.equal(output.writes.join("").includes(token), false);
  assert.match(output.writes[0], /input hidden/);
  assert.equal(output.writes.at(-1), "\n");
});

test("token prompt refuses non-interactive input and malformed values", async () => {
  assert.throws(
    () => readAgentTokenNoEcho({
      input: { isTTY: false },
      output: { isTTY: false },
    }),
    /agent_prompt_tty_required/,
  );
  class FakeInput extends EventEmitter {
    constructor() {
      super();
      this.isTTY = true;
      this.rawModes = [];
    }

    setRawMode(enabled) {
      this.rawModes.push(enabled);
    }

    resume() {}

    pause() {}
  }
  const input = new FakeInput();
  const output = { isTTY: true, write() { return true; } };
  const pending = readAgentTokenNoEcho({ input, output });
  input.emit("data", Buffer.from("not-a-valid-token\r"));
  await assert.rejects(pending, /agent_prompt_token_invalid/);
  assert.deepEqual(input.rawModes, [true, false]);
});

test("token prompt refuses if it cannot restore raw mode or safely finish output", async () => {
  class FakeInput extends EventEmitter {
    constructor({ failRestore = false } = {}) {
      super();
      this.isTTY = true;
      this.rawModes = [];
      this.failRestore = failRestore;
    }

    setRawMode(enabled) {
      this.rawModes.push(enabled);
      if (!enabled && this.failRestore) throw new Error("restore denied");
    }

    resume() {}

    pause() {}
  }
  const token = "R".repeat(43);
  const restoreInput = new FakeInput({ failRestore: true });
  const normalOutput = { isTTY: true, write() { return true; } };
  const restorePending = readAgentTokenNoEcho({
    input: restoreInput,
    output: normalOutput,
  });
  restoreInput.emit("data", Buffer.from(`${token}\r`));
  await assert.rejects(restorePending, /agent_prompt_restore_failed/);

  const outputInput = new FakeInput();
  const brokenOutput = {
    isTTY: true,
    writes: 0,
    write() {
      this.writes += 1;
      if (this.writes > 1) throw new Error("output unavailable");
      return true;
    },
  };
  const outputPending = readAgentTokenNoEcho({
    input: outputInput,
    output: brokenOutput,
  });
  outputInput.emit("data", Buffer.from(`${token}\r`));
  await assert.rejects(outputPending, /agent_prompt_restore_failed/);
  assert.deepEqual(outputInput.rawModes, [true, false]);
});
