// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash } from "node:crypto";
import { canonicalize } from "./canonical-json.mjs";
import { verifySignedScript } from "./verify-script.mjs";
import {
  assertTokenCurrent,
  consumeOneTimeToken,
} from "./token.mjs";

const AUTHORIZED_AGENTS = new WeakSet();

function deepFreeze(value) {
  if (value !== null && typeof value === "object" && !Object.isFrozen(value)) {
    for (const child of Object.values(value)) deepFreeze(child);
    Object.freeze(value);
  }
  return value;
}

function publicClaims(claims) {
  const {
    token_id: ignoredId,
    token_sha256: ignoredHash,
    ...safeClaims
  } = claims;
  void ignoredId;
  void ignoredHash;
  return deepFreeze(safeClaims);
}

/**
 * Verify the signed script and booking claims, then consume the one-time
 * secret in the private replay ledger. This function performs no network I/O
 * and intentionally does not return the supplied secret or its digest.
 *
 * @param {{scriptBytes:Uint8Array|string,claimsBytes:Uint8Array|string,token:string,targetUrl:string,trustedPublicKeySha256:string,nowUtc:string,sys:object}} input
 * @returns {Promise<object>}
 */
export async function authorizeOperatorAgent({
  scriptBytes,
  claimsBytes,
  token,
  targetUrl,
  trustedPublicKeySha256,
  sys,
} = {}) {
  try {
    if (typeof sys?.clock?.nowUtc !== "function") {
      throw new TypeError("agent_authorization_invalid");
    }
    const nowUtc = await sys.clock.nowUtc();
    const verified = verifySignedScript({
      scriptBytes,
      claimsBytes,
      targetUrl,
      trustedPublicKeySha256,
      nowUtc,
    });
    const consumption = await consumeOneTimeToken({
      token,
      claims: verified.claims,
      sys,
    });
    const authorization = Object.freeze({
      script: verified.script,
      claims: publicClaims(verified.claims),
      target: verified.target,
      scriptSha256: verified.scriptSha256,
      primaryKeySha256: verified.primaryKeySha256,
      tokenConsumption: Object.freeze({
        consumed: true,
        consumedAt: consumption.consumedAt,
        uses: 1,
        claimsSha256: consumption.claimsSha256,
        ledgerSha256: consumption.ledgerSha256,
      }),
      assertCurrent: () => assertTokenCurrent({
        claims: verified.claims,
        sys,
      }),
    });
    AUTHORIZED_AGENTS.add(authorization);
    return authorization;
  } finally {
    token = "";
  }
}

/**
 * Identify authorization records produced by this module without making
 * caller-constructed objects eligible for signed-script execution.
 *
 * @param {unknown} value
 * @returns {boolean}
 */
export function isOperatorAgentAuthorization(value) {
  return value !== null &&
    (typeof value === "object" || typeof value === "function") &&
    AUTHORIZED_AGENTS.has(value);
}

/**
 * Return a stable digest of the public, token-redacted authorization receipt.
 *
 * @param {object} authorization
 * @returns {string}
 */
export function authorizationReceiptSha256(authorization) {
  if (authorization === null ||
      typeof authorization !== "object" ||
      !authorization.tokenConsumption ||
      authorization.tokenConsumption.consumed !== true) {
    throw new TypeError("agent_authorization_invalid");
  }
  const receipt = {
    script_sha256: authorization.scriptSha256,
    primary_key_sha256: authorization.primaryKeySha256,
    booking_id: authorization.claims.booking_id,
    run_id: authorization.claims.run_id,
    cell: authorization.claims.cell,
    consumed_at_utc: authorization.tokenConsumption.consumedAt,
    claims_sha256: authorization.tokenConsumption.claimsSha256,
    replay_ledger_sha256: authorization.tokenConsumption.ledgerSha256,
  };
  return createHash("sha256")
    .update(canonicalize(receipt), "utf8")
    .digest("hex");
}
