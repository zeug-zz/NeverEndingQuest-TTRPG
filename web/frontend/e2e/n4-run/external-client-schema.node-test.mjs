// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import {
  createHash,
  createPublicKey,
  sign as signBytes,
} from "node:crypto";
import test from "node:test";
import {
  canonicalize,
  parseJsonStrict,
} from "./agent/canonical-json.mjs";
import {
  parseStepScript,
  validateStepScript,
} from "./agent/step-script-schema.mjs";
import {
  digestScriptPayload,
  primaryKeySha256,
  verifySignedScript,
} from "./agent/verify-script.mjs";
import {
  makeBaseScript,
  makeSignedFixture,
  signClaimsEnvelope,
  BOOKING_END,
  SCRIPT_END,
  TARGET_URL,
} from "./agent/external-client-test-support.mjs";

const NOW = "2030-04-05T09:30:00Z";
const OPERATION_IDS = ["http:POST:/api/n4/host/snapshot"];

test("canonical JSON uses RFC 8785 key and number serialization", () => {
  assert.equal(
    canonicalize({
      z: [333333333.33333329, -0, 1e-7, 1e+30],
      a: "text/\u2028\u20ac",
    }),
    '{"a":"text/\u2028\u20ac","z":[333333333.3333333,0,1e-7,1e+30]}',
  );
  assert.equal(
    canonicalize({ "\u20ac": 1, "\r": 2, "1": 3, "\ud83d\ude00": 4 }),
    '{"\\r":2,"1":3,"\u20ac":1,"\ud83d\ude00":4}',
  );
  assert.equal(canonicalize(Object.assign(Object.create(null), { b: 2, a: 1 })),
    '{"a":1,"b":2}');
});

test("canonicalization rejects non-JSON values, accessors, cycles, and holes", () => {
  assert.throws(() => canonicalize(Number.NaN), /canonical_json_number_invalid/);
  assert.throws(() => canonicalize(undefined), /canonical_json_value_unsupported/);
  assert.throws(() => canonicalize("\ud800"), /canonical_json_unicode_invalid/);
  assert.throws(
    () => canonicalize([, 1]),
    /canonical_json_array_(?:hole|invalid)/,
  );
  const accessor = {};
  Object.defineProperty(accessor, "value", {
    enumerable: true,
    get() {
      throw new Error("must not invoke getters");
    },
  });
  assert.throws(() => canonicalize(accessor), /canonical_json_accessor_unsupported/);
  const cyclic = {};
  cyclic.self = cyclic;
  assert.throws(() => canonicalize(cyclic), /canonical_json_cycle/);
});

test("strict JSON parsing rejects duplicate keys, invalid UTF-8, and noncanonical bytes", () => {
  assert.throws(
    () => parseJsonStrict('{"outer":{"x":1,"x":2}}'),
    /canonical_json_parse_invalid/,
  );
  assert.throws(
    () => parseJsonStrict(new Uint8Array([0xc3, 0x28])),
    /canonical_json_utf8_invalid/,
  );
  assert.throws(
    () => parseJsonStrict('{"b":2,"a":1}', { requireCanonical: true }),
    /canonical_json_encoding_invalid/,
  );
  assert.throws(
    () => parseJsonStrict('{"a":1.}', { requireCanonical: false }),
    /canonical_json_parse_invalid/,
  );
  assert.throws(
    () => parseJsonStrict(`${"[".repeat(70)}0${"]".repeat(70)}`),
    /canonical_json_parse_invalid/,
  );
  const canonical = new TextEncoder().encode('{"a":1,"b":[true,null]}');
  assert.deepEqual(
    parseJsonStrict(canonical, { requireCanonical: true }),
    Object.assign(Object.create(null), {
      a: 1,
      b: [true, null],
    }),
  );
});

test("the exact step schema accepts every D19 step and typed prior-step references", () => {
  const steps = [
    { step_id: "login", type: "login", params: { credential_ref: "valid" } },
    { step_id: "snapshot", type: "snapshot", params: {} },
    {
      step_id: "snapshot-after",
      type: "snapshot",
      params: { after_event_cursor: { from_step: "snapshot", field: "event_cursor" } },
    },
    {
      step_id: "select-pc",
      type: "select_pc",
      params: { character_key: "pc-01" },
    },
    {
      step_id: "submit",
      type: "submit",
      params: { action: "Move to the stone arch.", request_id: "request-01" },
    },
    {
      step_id: "await-ready",
      type: "await_condition",
      params: { condition: "public_ready", timeout_ms: 60000 },
    },
    {
      step_id: "await-connected",
      type: "await_condition",
      params: { condition: "player_connected", timeout_ms: 15000 },
    },
    {
      step_id: "await-cursor",
      type: "await_condition",
      params: {
        condition: "event_cursor_at_least",
        event_cursor: { from_step: "snapshot", field: "event_cursor" },
        timeout_ms: 30000,
      },
    },
    {
      step_id: "await-processing",
      type: "await_condition",
      params: {
        condition: "processing_state",
        processing_state: { from_step: "snapshot", field: "processing_state" },
        timeout_ms: 30000,
      },
    },
    {
      step_id: "await-receipt",
      type: "await_condition",
      params: {
        condition: "request_receipt",
        request_id: { from_step: "submit", field: "request_id" },
        timeout_ms: 30000,
      },
    },
    {
      step_id: "await-denied",
      type: "await_condition",
      params: { condition: "access_denied", timeout_ms: 15000 },
    },
    {
      step_id: "await-changed",
      type: "await_condition",
      params: {
        condition: "snapshot_changed",
        prior_sha256: { from_step: "snapshot", field: "snapshot_sha256" },
        timeout_ms: 30000,
      },
    },
    {
      step_id: "await-resync",
      type: "await_condition",
      params: {
        condition: "snapshot_resynchronized",
        prior_snapshot_step_id: "snapshot",
        timeout_ms: 30000,
      },
    },
    {
      step_id: "reconnect",
      type: "reconnect",
      params: { max_attempts: 5, backoff_ms: 1000 },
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
      step_id: "host-surface",
      type: "host_surface_probe",
      params: { operation_ids: [...OPERATION_IDS] },
    },
    {
      step_id: "canary-scan",
      type: "canary_scan",
      params: { canary_handle_ref: "opaque-handle-01", scope: "snapshot" },
    },
    {
      step_id: "collect",
      type: "collect",
      params: { scenario_id: "S1", assertion_ids: ["s1-join", "s1-login"] },
    },
    { step_id: "disconnect", type: "disconnect", params: {} },
  ];
  const script = makeBaseScript({ steps });
  assert.equal(validateStepScript(script, { operationIds: OPERATION_IDS }), script);
});

test("step scripts reject unknown fields, unsafe destinations, and wrong typed references", () => {
  const valid = makeBaseScript();
  assert.throws(
    () => validateStepScript({ ...valid, extra: true }),
    /step_script_invalid/,
  );
  const unknownStepField = makeBaseScript({
    steps: [
      { step_id: "login", type: "login", params: { credential_ref: "valid", url: "https://evil.example" } },
    ],
  });
  assert.throws(() => validateStepScript(unknownStepField), /step_script_step_invalid/);

  const urlAction = makeBaseScript({
    steps: [
      {
        step_id: "submit",
        type: "submit",
        params: { action: "https://evil.example", request_id: "request-01" },
      },
    ],
  });
  assert.throws(() => validateStepScript(urlAction), /step_script_step_invalid/);

  const embeddedUrlAction = makeBaseScript({
    steps: [
      {
        step_id: "submit",
        type: "submit",
        params: {
          action: "Open the door;https://evil.example/path",
          request_id: "request-02",
        },
      },
    ],
  });
  assert.throws(
    () => validateStepScript(embeddedUrlAction),
    /step_script_step_invalid/,
  );

  const wrongReference = makeBaseScript({
    steps: [
      { step_id: "login", type: "login", params: { credential_ref: "valid" } },
      {
        step_id: "await",
        type: "await_condition",
        params: {
          condition: "event_cursor_at_least",
          event_cursor: { from_step: "login", field: "accepted" },
          timeout_ms: 1000,
        },
      },
    ],
  });
  assert.throws(() => validateStepScript(wrongReference), /step_script_step_invalid/);

  const unlistedHostOperation = makeBaseScript({
    steps: [
      {
        step_id: "probe",
        type: "host_surface_probe",
        params: { operation_ids: ["http:POST:/api/n4/host/restart"] },
      },
    ],
  });
  assert.throws(
    () => validateStepScript(unlistedHostOperation, { operationIds: OPERATION_IDS }),
    /step_script_step_invalid/,
  );
});

test("step scripts bind collection scenarios and stable request identities", () => {
  const outsideScenario = makeBaseScript({
    steps: [
      {
        step_id: "collect-s2",
        type: "collect",
        params: { scenario_id: "S2", assertion_ids: ["s2-event"] },
      },
    ],
  });
  assert.throws(() => validateStepScript(outsideScenario), /step_script_scope_invalid/);

  const reusedId = makeBaseScript({
    steps: [
      {
        step_id: "submit-one",
        type: "submit",
        params: { action: "Open the door.", request_id: "same-id" },
      },
      {
        step_id: "submit-two",
        type: "submit",
        params: { action: "Close the door.", request_id: "same-id" },
      },
    ],
  });
  assert.throws(() => validateStepScript(reusedId), /step_script_request_replay_invalid/);
});

test("canonical script bytes must contain the declared digest and exact schema", async () => {
  const fixture = await makeSignedFixture();
  const parsed = parseStepScript(fixture.scriptBytes);
  assert.equal(parsed.script_sha256, fixture.script.script_sha256);
  const digestPayload = structuredClone(fixture.script);
  delete digestPayload.script_sha256;
  assert.equal(
    fixture.script.script_sha256,
    createHash("sha256")
      .update(canonicalize(digestPayload))
      .digest("hex"),
  );
});

test("Ed25519 script and claims verify only for the pinned, in-scope booking", async () => {
  const fixture = await makeSignedFixture();
  const verified = verifySignedScript({
    scriptBytes: fixture.scriptBytes,
    claimsBytes: fixture.claimsBytes,
    targetUrl: TARGET_URL,
    trustedPublicKeySha256: fixture.trustedPublicKeySha256,
    nowUtc: NOW,
  });
  assert.equal(verified.scriptSha256, fixture.script.script_sha256);
  assert.equal(verified.target.hostname, fixture.script.target_hostname);
  assert.equal(
    primaryKeySha256(fixture.primaryPublicKeyPem),
    fixture.trustedPublicKeySha256,
  );
  const publicKeyDer = createPublicKey(fixture.primaryPublicKeyPem)
    .export({ format: "der", type: "spki" });
  assert.equal(
    fixture.trustedPublicKeySha256,
    createHash("sha256").update(publicKeyDer).digest("hex"),
  );
  assert.notEqual(
    fixture.trustedPublicKeySha256,
    createHash("sha256").update(fixture.primaryPublicKeyPem).digest("hex"),
  );
  for (const exactTarget of [
    "https://quest-lane.example.net",
    "https://quest-lane.example.net/",
    "https://quest-lane.example.net:443",
    "https://quest-lane.example.net:443/",
  ]) {
    assert.equal(verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: fixture.claimsBytes,
      targetUrl: exactTarget,
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: NOW,
    }).target.hostname, fixture.script.target_hostname);
  }

  const wrongPin = "f".repeat(64);
  assert.throws(
    () => verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: fixture.claimsBytes,
      targetUrl: TARGET_URL,
      trustedPublicKeySha256: wrongPin,
      nowUtc: NOW,
    }),
    /primary_key_pin_mismatch/,
  );
  assert.throws(
    () => verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: fixture.claimsBytes,
      targetUrl: "https://other-lane.example.net/",
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: NOW,
    }),
    /script_scope_mismatch/,
  );
  assert.throws(
    () => verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: fixture.claimsBytes,
      targetUrl: "http://quest-lane.example.net/",
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: NOW,
    }),
    /booked_target_invalid/,
  );
  assert.throws(
    () => verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: fixture.claimsBytes,
      targetUrl: "https://QUEST-LANE.example.net/",
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: NOW,
    }),
    /booked_target_invalid/,
  );
});

test("signature, digest, and claims tampering refuse without compatibility parsing", async () => {
  const fixture = await makeSignedFixture();
  const badSignature = fixture.scriptSignature[0] === "A" ? "B" : "A";
  const tamperedSignature = signClaimsEnvelope({
    claims: fixture.claimsEnvelope.claims,
    primaryPrivateKey: fixture.primaryPrivateKey,
    primaryPublicKeyPem: fixture.primaryPublicKeyPem,
    scriptSignature: badSignature + fixture.scriptSignature.slice(1),
  });
  assert.throws(
    () => verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: tamperedSignature,
      targetUrl: TARGET_URL,
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: NOW,
    }),
    /script_signature_invalid/,
  );

  const changedScript = structuredClone(fixture.script);
  changedScript.steps[0].params.credential_ref = "invalid";
  const changedBytes = new TextEncoder().encode(canonicalize(changedScript));
  assert.throws(
    () => verifySignedScript({
      scriptBytes: changedBytes,
      claimsBytes: fixture.claimsBytes,
      targetUrl: TARGET_URL,
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: NOW,
    }),
    /script_digest_mismatch/,
  );

  const changedClaims = structuredClone(fixture.claimsEnvelope.claims);
  changedClaims.run_id = "other-run";
  const wrongScopeBytes = signClaimsEnvelope({
    claims: changedClaims,
    primaryPrivateKey: fixture.primaryPrivateKey,
    primaryPublicKeyPem: fixture.primaryPublicKeyPem,
    scriptSignature: fixture.scriptSignature,
  });
  assert.throws(
    () => verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: wrongScopeBytes,
      targetUrl: TARGET_URL,
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: NOW,
    }),
    /script_scope_mismatch/,
  );

  const mismatchedExpiryClaims = structuredClone(fixture.claimsEnvelope.claims);
  mismatchedExpiryClaims.not_after_utc = BOOKING_END;
  const mismatchedExpiryBytes = signClaimsEnvelope({
    claims: mismatchedExpiryClaims,
    primaryPrivateKey: fixture.primaryPrivateKey,
    primaryPublicKeyPem: fixture.primaryPublicKeyPem,
    scriptSignature: fixture.scriptSignature,
  });
  assert.throws(
    () => verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: mismatchedExpiryBytes,
      targetUrl: TARGET_URL,
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: NOW,
    }),
    /script_window_invalid/,
  );
});

test("every signed booking identity field must match the canonical script", async () => {
  const fixture = await makeSignedFixture();
  const mutations = [
    (claims) => { claims.booking_id = "other-booking"; },
    (claims) => { claims.run_id = "other-run"; },
    (claims) => { claims.source_sha = "f".repeat(40); },
    (claims) => { claims.manifest_sha256 = "0".repeat(64); },
    (claims) => {
      claims.cell = "macos-arm64__windows-edge";
      claims.client.browser = "edge";
    },
    (claims) => { claims.scenarios = ["S2"]; },
    (claims) => { claims.party_shape = "4pc"; },
    (claims) => { claims.target_hostname = "other-lane.example.net"; },
  ];
  for (const mutate of mutations) {
    const claims = structuredClone(fixture.claimsEnvelope.claims);
    mutate(claims);
    const claimsBytes = signClaimsEnvelope({
      claims,
      primaryPrivateKey: fixture.primaryPrivateKey,
      primaryPublicKeyPem: fixture.primaryPublicKeyPem,
      scriptSignature: fixture.scriptSignature,
    });
    assert.throws(
      () => verifySignedScript({
        scriptBytes: fixture.scriptBytes,
        claimsBytes,
        targetUrl: TARGET_URL,
        trustedPublicKeySha256: fixture.trustedPublicKeySha256,
        nowUtc: NOW,
      }),
      /script_scope_mismatch/,
    );
  }
});

test("script and claims expiry windows are bounded by the booking", async () => {
  const fixture = await makeSignedFixture({ nowUtc: SCRIPT_END });
  assert.throws(
    () => verifySignedScript({
      scriptBytes: fixture.scriptBytes,
      claimsBytes: fixture.claimsBytes,
      targetUrl: TARGET_URL,
      trustedPublicKeySha256: fixture.trustedPublicKeySha256,
      nowUtc: SCRIPT_END,
    }),
    /script_window_invalid/,
  );

  const currentFixture = await makeSignedFixture();
  const shorterExpiryClaims = structuredClone(currentFixture.claimsEnvelope.claims);
  shorterExpiryClaims.not_after_utc = "2030-04-05T09:45:00Z";
  const shorterExpiryBytes = signClaimsEnvelope({
    claims: shorterExpiryClaims,
    primaryPrivateKey: currentFixture.primaryPrivateKey,
    primaryPublicKeyPem: currentFixture.primaryPublicKeyPem,
    scriptSignature: currentFixture.scriptSignature,
  });
  const verified = verifySignedScript({
    scriptBytes: currentFixture.scriptBytes,
    claimsBytes: shorterExpiryBytes,
    targetUrl: TARGET_URL,
    trustedPublicKeySha256: currentFixture.trustedPublicKeySha256,
    nowUtc: NOW,
  });
  assert.equal(verified.claims.not_after_utc, shorterExpiryClaims.not_after_utc);
});
