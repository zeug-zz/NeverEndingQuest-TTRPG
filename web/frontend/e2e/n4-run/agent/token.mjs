// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  createHash,
  createPublicKey,
  randomBytes as nativeRandomBytes,
  sign as signBytes,
  timingSafeEqual as nativeTimingSafeEqual,
  verify as verifySignature,
} from "node:crypto";
import { canonicalize, parseJsonStrict } from "./canonical-json.mjs";
import {
  digestScriptPayload,
  primaryKeySha256,
  validateAgentClaims,
} from "./verify-script.mjs";
import { parseStepScript } from "./step-script-schema.mjs";

const CLAIMS_SCHEMA_ID = "n4-operator-agent-claims.v1";
export const ONE_TIME_TOKEN_LENGTH = 43;
const SHA256 = /^[a-f0-9]{64}$/;
const SIGNATURE = /^[A-Za-z0-9_-]{86}$/;
const ISSUE_SCOPE_KEYS = Object.freeze([
  "booking_digest",
  "preflight_digest",
  "agent_key_sha256",
  "booking_not_before_utc",
  "booking_not_after_utc",
  "client",
  "operator_label",
  "seed_identity",
  "operation_ids",
]);

function exactKeys(value, keys) {
  return value !== null &&
    typeof value === "object" &&
    !Array.isArray(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

function utcSecond(value) {
  if (typeof value !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) {
    return null;
  }
  const milliseconds = Date.parse(value);
  if (!Number.isFinite(milliseconds) ||
      new Date(milliseconds).toISOString().replace(".000Z", "Z") !== value) {
    return null;
  }
  return milliseconds;
}

function signatureBytes(value) {
  if (typeof value !== "string" || !SIGNATURE.test(value)) {
    throw new TypeError("agent_signature_invalid");
  }
  const bytes = Buffer.from(value, "base64url");
  if (bytes.length !== 64 || bytes.toString("base64url") !== value) {
    throw new TypeError("agent_signature_invalid");
  }
  return bytes;
}

/**
 * Issue a primary-signed, single-use 256-bit secret bound to one verified
 * canonical script. The issuer ledger receives only the secret hash and claims.
 *
 * @param {{scriptBytes:Uint8Array|string,scriptSignature:string,scope:object,primaryPrivateKey:object,primaryPublicKeyPem:string,sys:object}} input
 * @returns {Promise<object>}
 */
export async function issueOneTimeToken({
  scriptBytes,
  scriptSignature,
  scope,
  primaryPrivateKey,
  primaryPublicKeyPem,
  sys,
} = {}) {
  if (!exactKeys(scope, ISSUE_SCOPE_KEYS)) {
    throw new TypeError("agent_token_issuer_unavailable");
  }
  let issuerScope;
  try {
    issuerScope = parseJsonStrict(
      new TextEncoder().encode(canonicalize(scope)),
      { requireCanonical: true },
    );
  } catch {
    throw new TypeError("agent_token_scope_invalid");
  }
  const randomBytes = sys?.crypto?.randomBytes ?? nativeRandomBytes;
  if (!primaryPrivateKey ||
      typeof primaryPublicKeyPem !== "string" ||
      typeof sys?.clock?.nowUtc !== "function" ||
      typeof randomBytes !== "function" ||
      typeof sys?.fs?.writeIssuerLedger !== "function") {
    throw new TypeError("agent_token_issuer_unavailable");
  }
  let signingPublicKey;
  try {
    signingPublicKey = createPublicKey(primaryPrivateKey);
  } catch {
    throw new TypeError("primary_key_invalid");
  }
  if (primaryPrivateKey.type !== "private" ||
      primaryPrivateKey.asymmetricKeyType !== "ed25519" ||
      signingPublicKey.asymmetricKeyType !== "ed25519" ||
      primaryKeySha256(primaryPublicKeyPem) !== sha256(
        signingPublicKey.export({ format: "der", type: "spki" }),
      )) {
    throw new TypeError("primary_key_pin_mismatch");
  }

  const script = parseStepScript(scriptBytes, {
    operationIds: issuerScope.operation_ids,
  });
  if (digestScriptPayload(script) !== script.script_sha256) {
    throw new TypeError("script_digest_mismatch");
  }
  const suppliedScriptSignature = signatureBytes(scriptSignature);
  let scriptVerified = false;
  try {
    scriptVerified = verifySignature(
      null,
      new TextEncoder().encode(canonicalize(script)),
      signingPublicKey,
      suppliedScriptSignature,
    );
  } catch {
    scriptVerified = false;
  }
  if (!scriptVerified) {
    throw new TypeError("script_signature_invalid");
  }

  const issuedAt = await sys.clock.nowUtc();
  const issuedMilliseconds = utcSecond(issuedAt);
  const scriptStart = utcSecond(script.not_before_utc);
  const scriptEnd = utcSecond(script.not_after_utc);
  if (issuedMilliseconds === null ||
      scriptStart === null ||
      scriptEnd === null ||
      issuedMilliseconds > scriptStart ||
      issuedMilliseconds >= scriptEnd) {
    throw new TypeError("agent_token_window_invalid");
  }

  const [secretResult, tokenIdResult] = await Promise.all([
    randomBytes(32),
    randomBytes(16),
  ]);
  if (!(secretResult instanceof Uint8Array) ||
      secretResult.byteLength !== 32 ||
      !(tokenIdResult instanceof Uint8Array) ||
      tokenIdResult.byteLength !== 16) {
    throw new TypeError("agent_token_random_invalid");
  }
  const secretBytes = Buffer.from(secretResult);
  const tokenIdBytes = Buffer.from(tokenIdResult);
  const token = secretBytes.toString("base64url");
  const tokenId = tokenIdBytes.toString("hex");
  const tokenSha256 = sha256(secretBytes);
  secretBytes.fill(0);
  secretResult.fill(0);
  tokenIdBytes.fill(0);
  tokenIdResult.fill(0);

  const claims = {
    schema_id: CLAIMS_SCHEMA_ID,
    token_id: tokenId,
    token_sha256: tokenSha256,
    booking_id: script.booking_id,
    run_id: script.run_id,
    source_sha: script.source_sha,
    manifest_sha256: script.manifest_sha256,
    booking_digest: issuerScope.booking_digest,
    preflight_digest: issuerScope.preflight_digest,
    script_sha256: script.script_sha256,
    cell: script.cell,
    scenarios: script.scenarios,
    party_shape: script.party_shape,
    target_hostname: script.target_hostname,
    agent_key_sha256: issuerScope.agent_key_sha256,
    issued_at_utc: issuedAt,
    not_after_utc: script.not_after_utc,
    booking_not_before_utc: issuerScope.booking_not_before_utc,
    booking_not_after_utc: issuerScope.booking_not_after_utc,
    client: issuerScope.client,
    operator_label: issuerScope.operator_label,
    seed_identity: issuerScope.seed_identity,
    operation_ids: issuerScope.operation_ids,
  };
  validateAgentClaims(claims);
  const claimsSignature = signBytes(
    null,
    new TextEncoder().encode(canonicalize(claims)),
    primaryPrivateKey,
  ).toString("base64url");
  const envelope = {
    schema_id: CLAIMS_SCHEMA_ID,
    claims,
    claims_signature: claimsSignature,
    script_signature: scriptSignature,
    primary_public_key_pem: primaryPublicKeyPem,
  };
  const claimsBytes = new TextEncoder().encode(canonicalize(envelope));
  const stored = await sys.fs.writeIssuerLedger({
    tokenId,
    tokenSha256,
    claimsBytes,
    issuedAt,
    notAfter: script.not_after_utc,
    mode: 0o600,
    currentUserOnly: true,
    createOnly: true,
    storeOnlyHashAndClaims: true,
  });
  if (!stored ||
      stored.stored !== true ||
      typeof stored.ledgerSha256 !== "string" ||
      !SHA256.test(stored.ledgerSha256)) {
    throw new TypeError("agent_token_ledger_write_failed");
  }

  return Object.freeze({
    token,
    tokenId,
    tokenSha256,
    claimsBytes,
    issuerLedgerSha256: stored.ledgerSha256,
  });
}

/**
 * Verify and atomically consume a supplied secret before the first request.
 * Replay storage is keyed by the secret hash and stores no raw token.
 *
 * @param {{token:string,claims:object,sys:object}} input
 * @returns {Promise<object>}
 */
export async function consumeOneTimeToken({ token, claims, sys } = {}) {
  if (typeof token !== "string" ||
      typeof claims?.token_sha256 !== "string" ||
      !SHA256.test(claims.token_sha256) ||
      typeof sys?.clock?.nowUtc !== "function" ||
      typeof sys?.fs?.consumeReplayLedger !== "function") {
    throw new TypeError("agent_token_invalid");
  }
  validateAgentClaims(claims);
  const nowUtc = await sys.clock.nowUtc();
  const now = utcSecond(nowUtc);
  const issued = utcSecond(claims.issued_at_utc);
  const expires = utcSecond(claims.not_after_utc);
  if (now === null ||
      issued === null ||
      expires === null ||
      now < issued ||
      now >= expires) {
    throw new TypeError("agent_token_expired");
  }

  let decoded = null;
  let canonicalToken = false;
  if (token.length === ONE_TIME_TOKEN_LENGTH &&
      /^[A-Za-z0-9_-]{43}$/.test(token)) {
    decoded = Buffer.from(token, "base64url");
    canonicalToken = decoded.length === 32 &&
      decoded.toString("base64url") === token;
  }
  const candidate = canonicalToken
    ? decoded
    : Buffer.from(token.slice(0, 44), "utf8");
  const suppliedDigest = createHash("sha256").update(candidate).digest();
  if (decoded) decoded.fill(0);
  if (candidate !== decoded) candidate.fill(0);

  const expectedDigest = Buffer.from(claims.token_sha256, "hex");
  const digestMatches = suppliedDigest.byteLength === expectedDigest.byteLength &&
    nativeTimingSafeEqual(suppliedDigest, expectedDigest);
  if (!canonicalToken || digestMatches !== true) {
    throw new TypeError("agent_token_invalid");
  }

  const consumed = await sys.fs.consumeReplayLedger({
    tokenSha256: claims.token_sha256,
    consumedAt: nowUtc,
    mode: 0o600,
    currentUserOnly: true,
    createOnly: true,
    storeOnlyHashAndConsumption: true,
  });
  if (!consumed ||
      consumed.consumed !== true ||
      consumed.uses !== 1 ||
      consumed.consumedAt !== nowUtc ||
      typeof consumed.ledgerSha256 !== "string" ||
      !SHA256.test(consumed.ledgerSha256)) {
    throw new TypeError("agent_token_replay");
  }
  return Object.freeze({
    consumed: true,
    consumedAt: nowUtc,
    uses: 1,
    ledgerSha256: consumed.ledgerSha256,
    claimsSha256: sha256(new TextEncoder().encode(canonicalize(claims))),
  });
}

/**
 * Recheck expiry before every signed step; this takes no secret as input.
 *
 * @param {{claims:object,sys:object}} input
 * @returns {Promise<string>}
 */
export async function assertTokenCurrent({ claims, sys } = {}) {
  if (typeof sys?.clock?.nowUtc !== "function" ||
      typeof claims?.issued_at_utc !== "string" ||
      typeof claims?.not_after_utc !== "string") {
    throw new TypeError("agent_token_expired");
  }
  const nowUtc = await sys.clock.nowUtc();
  const now = utcSecond(nowUtc);
  const issued = utcSecond(claims.issued_at_utc);
  const expires = utcSecond(claims.not_after_utc);
  if (now === null ||
      issued === null ||
      expires === null ||
      now < issued ||
      now >= expires) {
    throw new TypeError("agent_token_expired");
  }
  return nowUtc;
}

/**
 * Mark the issuer-side one-use record spent after the primary receives and
 * verifies the returned signed bundle.
 *
 * @param {{claims:object,bundleSha256:string,sys:object}} input
 * @returns {Promise<object>}
 */
export async function markIssuerTokenConsumed({
  claims,
  bundleSha256,
  sys,
} = {}) {
  if (typeof sys?.fs?.markIssuerTokenConsumed !== "function" ||
      typeof sys?.clock?.nowUtc !== "function" ||
      typeof bundleSha256 !== "string" ||
      !SHA256.test(bundleSha256)) {
    throw new TypeError("agent_token_issuer_unavailable");
  }
  validateAgentClaims(claims);
  const consumedAt = await sys.clock.nowUtc();
  if (utcSecond(consumedAt) === null) {
    throw new TypeError("agent_token_time_invalid");
  }
  const result = await sys.fs.markIssuerTokenConsumed({
    tokenId: claims.token_id,
    tokenSha256: claims.token_sha256,
    claimsSha256: sha256(
      new TextEncoder().encode(canonicalize(claims)),
    ),
    bundleSha256,
    consumedAt,
    mode: 0o600,
    currentUserOnly: true,
    exactSingleUse: true,
  });
  if (!result ||
      result.consumed !== true ||
      result.uses !== 1 ||
      typeof result.ledgerSha256 !== "string" ||
      !SHA256.test(result.ledgerSha256)) {
    throw new TypeError("agent_token_issuer_replay");
  }
  return Object.freeze({
    consumed: true,
    consumedAt,
    uses: 1,
    ledgerSha256: result.ledgerSha256,
  });
}
