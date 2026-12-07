// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  generateKeyPairSync,
  sign as signBytes,
} from "node:crypto";
import { canonicalize, parseJsonStrict } from "./canonical-json.mjs";
import {
  digestScriptPayload,
  primaryKeySha256,
} from "./verify-script.mjs";
import { issueOneTimeToken } from "./token.mjs";

export const ISSUE_TIME = "2030-04-05T09:00:00Z";
export const SCRIPT_START = "2030-04-05T09:30:00Z";
export const SCRIPT_END = "2030-04-05T10:00:00Z";
export const BOOKING_START = "2030-04-05T08:00:00Z";
export const BOOKING_END = "2030-04-05T11:00:00Z";
export const TARGET_URL = "https://quest-lane.example.net/";

const DEFAULT_STEPS = Object.freeze([
  {
    step_id: "login-valid",
    type: "login",
    params: { credential_ref: "valid" },
  },
  {
    step_id: "snapshot-start",
    type: "snapshot",
    params: {},
  },
  {
    step_id: "collect-s1",
    type: "collect",
    params: {
      scenario_id: "S1",
      assertion_ids: ["s1-login"],
    },
  },
]);

export function makeBaseScript(overrides = {}) {
  const script = {
    schema_id: "n4-operator-step-script.v1",
    booking_id: "booking-n4-20300405",
    run_id: "run-n4-20300405",
    source_sha: "a".repeat(40),
    manifest_sha256: "b".repeat(64),
    cell: "macos-arm64__windows-chrome",
    scenarios: ["S1"],
    party_shape: "1pc",
    target_hostname: "quest-lane.example.net",
    not_before_utc: SCRIPT_START,
    not_after_utc: SCRIPT_END,
    script_sha256: "0".repeat(64),
    steps: structuredClone(DEFAULT_STEPS),
    ...overrides,
  };
  script.script_sha256 = digestScriptPayload(script);
  return script;
}

export function makeKeyPair() {
  const primary = generateKeyPairSync("ed25519");
  const agent = generateKeyPairSync("ed25519");
  return {
    primaryPrivateKey: primary.privateKey,
    primaryPublicKeyPem: primary.publicKey.export({
      format: "pem",
      type: "spki",
    }),
    agentPrivateKey: agent.privateKey,
    agentPublicKeyPem: agent.publicKey.export({
      format: "pem",
      type: "spki",
    }),
  };
}

export function makeScope(agentPublicKeyPem, overrides = {}) {
  return {
    booking_digest: "c".repeat(64),
    preflight_digest: "d".repeat(64),
    agent_key_sha256: primaryKeySha256(agentPublicKeyPem),
    booking_not_before_utc: BOOKING_START,
    booking_not_after_utc: BOOKING_END,
    client: {
      os: "windows",
      os_version: "11.0",
      browser: "chrome",
      browser_version: "132.0",
    },
    operator_label: "external-operator-01",
    seed_identity: {
      fixture_id: "fixture-n4-seed",
      sha256: "e".repeat(64),
    },
    operation_ids: [],
    ...overrides,
  };
}

export function makeFakeSystem({
  issueAt = ISSUE_TIME,
  consumeResult = undefined,
  randomByte = 0x2a,
} = {}) {
  const calls = {
    randomSizes: [],
    issuerLedgerWrites: [],
    issuerConsumedWrites: [],
    replayLedgerWrites: [],
    networkRequests: 0,
    consumedHashes: new Set(),
  };
  const sys = {
    clock: {
      nowUtc: async () => issueAt,
    },
    crypto: {
      randomBytes: async (size) => {
        calls.randomSizes.push(size);
        return Buffer.alloc(size, size === 32 ? randomByte : randomByte + 1);
      },
    },
    fs: {
      writeIssuerLedger: async (record) => {
        calls.issuerLedgerWrites.push(record);
        return {
          stored: true,
          ledgerSha256: "f".repeat(64),
        };
      },
      consumeReplayLedger: async (record) => {
        calls.replayLedgerWrites.push(record);
        if (consumeResult) return consumeResult(record);
        if (calls.consumedHashes.has(record.tokenSha256)) {
          return {
            consumed: false,
            consumedAt: record.consumedAt,
            uses: 1,
            ledgerSha256: "1".repeat(64),
          };
        }
        calls.consumedHashes.add(record.tokenSha256);
        return {
          consumed: true,
          consumedAt: record.consumedAt,
          uses: 1,
          ledgerSha256: "1".repeat(64),
        };
      },
      markIssuerTokenConsumed: async (record) => {
        calls.issuerConsumedWrites.push(record);
        return {
          consumed: true,
          uses: 1,
          ledgerSha256: "2".repeat(64),
        };
      },
    },
    net: {
      request: async () => {
        calls.networkRequests += 1;
        throw new TypeError("network_forbidden_in_agent_protocol_test");
      },
    },
  };
  return { sys, calls };
}

export async function makeSignedFixture({
  nowUtc = SCRIPT_START,
  issueAt = ISSUE_TIME,
  scriptOverrides = {},
  scopeOverrides = {},
  sys = undefined,
  keyPair = undefined,
} = {}) {
  const keys = keyPair ?? makeKeyPair();
  const script = makeBaseScript(scriptOverrides);
  const scriptBytes = new TextEncoder().encode(canonicalize(script));
  const scriptSignature = signBytes(
    null,
    scriptBytes,
    keys.primaryPrivateKey,
  ).toString("base64url");
  const scope = makeScope(keys.agentPublicKeyPem, scopeOverrides);
  const fake = sys ?? makeFakeSystem({ issueAt });
  const issued = await issueOneTimeToken({
    scriptBytes,
    scriptSignature,
    scope,
    primaryPrivateKey: keys.primaryPrivateKey,
    primaryPublicKeyPem: keys.primaryPublicKeyPem,
    sys: fake.sys,
  });
  fake.sys.clock.nowUtc = async () => nowUtc;
  return {
    ...keys,
    script,
    scriptBytes,
    scriptSignature,
    scope,
    token: issued.token,
    tokenId: issued.tokenId,
    tokenSha256: issued.tokenSha256,
    claimsBytes: issued.claimsBytes,
    claimsEnvelope: parseJsonStrict(issued.claimsBytes, {
      requireCanonical: true,
    }),
    trustedPublicKeySha256: primaryKeySha256(keys.primaryPublicKeyPem),
    targetUrl: TARGET_URL,
    nowUtc,
    sys: fake.sys,
    calls: fake.calls,
  };
}

export function signClaimsEnvelope({
  claims,
  primaryPrivateKey,
  primaryPublicKeyPem,
  scriptSignature,
}) {
  const claimsSignature = signBytes(
    null,
    new TextEncoder().encode(canonicalize(claims)),
    primaryPrivateKey,
  ).toString("base64url");
  return new TextEncoder().encode(canonicalize({
    schema_id: "n4-operator-agent-claims.v1",
    claims,
    claims_signature: claimsSignature,
    script_signature: scriptSignature,
    primary_public_key_pem: primaryPublicKeyPem,
  }));
}
