// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash, createPublicKey, verify as verifySignature } from "node:crypto";
import { canonicalize, parseJsonStrict } from "./canonical-json.mjs";
import { parseStepScript } from "./step-script-schema.mjs";
import { validateBookedHostname } from "./real/pinned-origin.mjs";

const CLAIMS_SCHEMA_ID = "n4-operator-agent-claims.v1";
const CLAIMS_KEYS = Object.freeze([
  "schema_id",
  "token_id",
  "token_sha256",
  "booking_id",
  "run_id",
  "source_sha",
  "manifest_sha256",
  "booking_digest",
  "preflight_digest",
  "script_sha256",
  "cell",
  "scenarios",
  "party_shape",
  "target_hostname",
  "agent_key_sha256",
  "issued_at_utc",
  "not_after_utc",
  "booking_not_before_utc",
  "booking_not_after_utc",
  "client",
  "operator_label",
  "seed_identity",
  "operation_ids",
]);
const ENVELOPE_KEYS = Object.freeze([
  "schema_id",
  "claims",
  "claims_signature",
  "script_signature",
  "primary_public_key_pem",
]);
const SHA256 = /^[a-f0-9]{64}$/;
const SOURCE_SHA = /^[a-f0-9]{40}$/;
const BASE64URL_SIGNATURE = /^[A-Za-z0-9_-]{86}$/;
const CELL_LANE = Object.freeze({
  "windows-chrome": Object.freeze({ os: "windows", browser: "chrome" }),
  "windows-edge": Object.freeze({ os: "windows", browser: "edge" }),
  "linux-chrome": Object.freeze({ os: "linux", browser: "chrome" }),
  "linux-firefox": Object.freeze({ os: "linux", browser: "firefox" }),
  "macos-safari": Object.freeze({ os: "macos", browser: "safari" }),
  "macos-chrome": Object.freeze({ os: "macos", browser: "chrome" }),
});

function isPublicDnsHostname(hostname) {
  try {
    validateBookedHostname(hostname);
    return true;
  } catch {
    return false;
  }
}

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function canonicalUtc(value) {
  if (typeof value !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) {
    return null;
  }
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed) ||
      new Date(parsed).toISOString().replace(".000Z", "Z") !== value) {
    return null;
  }
  return parsed;
}

function deepFreeze(value) {
  if (value !== null && typeof value === "object" && !Object.isFrozen(value)) {
    for (const child of Object.values(value)) deepFreeze(child);
    Object.freeze(value);
  }
  return value;
}

function digestHex(value) {
  return createHash("sha256").update(value).digest("hex");
}

function publicKeyHash(publicKey) {
  return createHash("sha256")
    .update(publicKey.export({ format: "der", type: "spki" }))
    .digest("hex");
}

function isPublicKeyPem(value) {
  return typeof value === "string" &&
    value.startsWith("-----BEGIN PUBLIC KEY-----\n") &&
    value.endsWith("-----END PUBLIC KEY-----\n") &&
    !value.includes("PRIVATE KEY");
}

function decodeSignature(value) {
  if (typeof value !== "string" || !BASE64URL_SIGNATURE.test(value)) {
    throw new TypeError("primary_signature_invalid");
  }
  const bytes = Buffer.from(value, "base64url");
  if (bytes.byteLength !== 64 || bytes.toString("base64url") !== value) {
    throw new TypeError("primary_signature_invalid");
  }
  return bytes;
}

function parsePublicTarget(value) {
  if (typeof value !== "string" || value.length > 2048) {
    throw new TypeError("booked_target_invalid");
  }
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    throw new TypeError("booked_target_invalid");
  }
  const exactTargetForms = [
    `https://${parsed.hostname}`,
    `https://${parsed.hostname}/`,
    `https://${parsed.hostname}:443`,
    `https://${parsed.hostname}:443/`,
  ];
  if (parsed.protocol !== "https:" ||
      parsed.username !== "" ||
      parsed.password !== "" ||
      parsed.port !== "" && parsed.port !== "443" ||
      parsed.hash !== "" ||
      parsed.search !== "" ||
      parsed.pathname !== "/" ||
      !isPublicDnsHostname(parsed.hostname) ||
      !exactTargetForms.some((targetForm) => value === targetForm)) {
    throw new TypeError("booked_target_invalid");
  }
  return Object.freeze({ hostname: parsed.hostname, origin: parsed.origin });
}

export function validateAgentClaims(claims) {
  canonicalize(claims);
  if (!exactKeys(claims, CLAIMS_KEYS) ||
      claims.schema_id !== CLAIMS_SCHEMA_ID ||
      typeof claims.token_id !== "string" ||
      !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(claims.token_id) ||
      typeof claims.token_sha256 !== "string" ||
      !SHA256.test(claims.token_sha256) ||
      typeof claims.booking_id !== "string" ||
      !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(claims.booking_id) ||
      typeof claims.run_id !== "string" ||
      !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(claims.run_id) ||
      typeof claims.source_sha !== "string" ||
      !SOURCE_SHA.test(claims.source_sha) ||
      typeof claims.manifest_sha256 !== "string" ||
      !SHA256.test(claims.manifest_sha256) ||
      typeof claims.booking_digest !== "string" ||
      !SHA256.test(claims.booking_digest) ||
      typeof claims.preflight_digest !== "string" ||
      !SHA256.test(claims.preflight_digest) ||
      typeof claims.script_sha256 !== "string" ||
      !SHA256.test(claims.script_sha256) ||
      typeof claims.cell !== "string" ||
      !/^(?:linux|macos)-arm64__(?:windows-chrome|windows-edge|linux-chrome|linux-firefox|macos-safari|macos-chrome)$/.test(claims.cell) ||
      !Array.isArray(claims.scenarios) ||
      claims.scenarios.length < 1 ||
      claims.scenarios.length > 8 ||
      new Set(claims.scenarios).size !== claims.scenarios.length ||
      !claims.scenarios.every((item) => /^S[1-8]$/.test(item)) ||
      !["1pc", "4pc"].includes(claims.party_shape) ||
      typeof claims.target_hostname !== "string" ||
      claims.target_hostname !== claims.target_hostname.toLowerCase() ||
      !isPublicDnsHostname(claims.target_hostname) ||
      typeof claims.agent_key_sha256 !== "string" ||
      !SHA256.test(claims.agent_key_sha256) ||
      canonicalUtc(claims.issued_at_utc) === null ||
      canonicalUtc(claims.not_after_utc) === null ||
      canonicalUtc(claims.booking_not_before_utc) === null ||
      canonicalUtc(claims.booking_not_after_utc) === null ||
      !exactKeys(claims.client, ["os", "os_version", "browser", "browser_version"]) ||
       !["windows", "linux", "macos"].includes(claims.client.os) ||
       !["chrome", "edge", "firefox", "safari"].includes(claims.client.browser) ||
      [claims.client.os_version, claims.client.browser_version].some((value) =>
        typeof value !== "string" ||
        value.length < 1 ||
        value.length > 128 ||
        !/^[\x20-\x7e]+$/.test(value)
      ) ||
      typeof claims.operator_label !== "string" ||
      claims.operator_label.length < 1 ||
      claims.operator_label.length > 128 ||
      !/^[\x20-\x7e]+$/.test(claims.operator_label) ||
      !exactKeys(claims.seed_identity, ["fixture_id", "sha256"]) ||
      typeof claims.seed_identity.fixture_id !== "string" ||
      !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(claims.seed_identity.fixture_id) ||
      typeof claims.seed_identity.sha256 !== "string" ||
      !SHA256.test(claims.seed_identity.sha256) ||
      !Array.isArray(claims.operation_ids) ||
      claims.operation_ids.length > 256 ||
      new Set(claims.operation_ids).size !== claims.operation_ids.length ||
      claims.operation_ids.some((value) =>
        typeof value !== "string" ||
        !/^(?:http|inbound|emission):[A-Za-z0-9._:/<>-]{1,200}$/.test(value)
      )) {
    throw new TypeError("agent_claims_invalid");
  }
  const lane = claims.cell.split("__", 2)[1];
  const expectedClient = CELL_LANE[lane];
  if (!expectedClient ||
      claims.client.os !== expectedClient.os ||
      claims.client.browser !== expectedClient.browser) {
    throw new TypeError("agent_claims_lane_mismatch");
  }
  const bookingStart = canonicalUtc(claims.booking_not_before_utc);
  const bookingEnd = canonicalUtc(claims.booking_not_after_utc);
  const issued = canonicalUtc(claims.issued_at_utc);
  const expiry = canonicalUtc(claims.not_after_utc);
  if (bookingStart >= bookingEnd ||
      issued < bookingStart ||
      issued >= bookingEnd ||
      expiry <= issued ||
      expiry > bookingEnd) {
    throw new TypeError("agent_claims_window_invalid");
  }
  return claims;
}

/**
 * Verify primary-signed claims, script digest/signature, instruction-sheet key
 * pin, and all booking/script bindings before returning a network-ready record.
 *
 * @param {{scriptBytes: Uint8Array|string, claimsBytes: Uint8Array|string, targetUrl: string, trustedPublicKeySha256: string, nowUtc: string}} input
 * @returns {object}
 */
export function verifySignedScript({
  scriptBytes,
  claimsBytes,
  targetUrl,
  trustedPublicKeySha256,
  nowUtc,
} = {}) {
  if (typeof trustedPublicKeySha256 !== "string" ||
      !SHA256.test(trustedPublicKeySha256)) {
    throw new TypeError("instruction_key_pin_invalid");
  }
  const envelope = parseJsonStrict(claimsBytes, { requireCanonical: true });
  if (!exactKeys(envelope, ENVELOPE_KEYS) ||
      envelope.schema_id !== CLAIMS_SCHEMA_ID ||
      !isPublicKeyPem(envelope.primary_public_key_pem) ||
      envelope.primary_public_key_pem.length > 4096) {
    throw new TypeError("agent_claims_envelope_invalid");
  }
  const claims = validateAgentClaims(envelope.claims);
  let primaryKey;
  try {
    primaryKey = createPublicKey(envelope.primary_public_key_pem);
  } catch {
    throw new TypeError("primary_key_invalid");
  }
  if (primaryKey.type !== "public" ||
      primaryKey.asymmetricKeyType !== "ed25519" ||
      publicKeyHash(primaryKey) !== trustedPublicKeySha256) {
    throw new TypeError("primary_key_pin_mismatch");
  }
  const claimSignature = decodeSignature(envelope.claims_signature);
  const claimBytes = new TextEncoder().encode(canonicalize(claims));
  let claimsVerified = false;
  try {
    claimsVerified = verifySignature(null, claimBytes, primaryKey, claimSignature);
  } catch {
    claimsVerified = false;
  }
  if (!claimsVerified) {
    throw new TypeError("agent_claims_signature_invalid");
  }

  const script = parseStepScript(scriptBytes, {
    operationIds: claims.operation_ids,
  });
  const scriptPayload = Object.assign(Object.create(null), script);
  delete scriptPayload.script_sha256;
  const computedDigest = digestHex(canonicalize(scriptPayload));
  if (computedDigest !== script.script_sha256 ||
      claims.script_sha256 !== script.script_sha256) {
    throw new TypeError("script_digest_mismatch");
  }
  const scriptSignature = decodeSignature(envelope.script_signature);
  const signedScript = new TextEncoder().encode(canonicalize(script));
  let scriptVerified = false;
  try {
    scriptVerified = verifySignature(null, signedScript, primaryKey, scriptSignature);
  } catch {
    scriptVerified = false;
  }
  if (!scriptVerified) {
    throw new TypeError("script_signature_invalid");
  }

  const target = parsePublicTarget(targetUrl);
  if (script.booking_id !== claims.booking_id ||
      script.run_id !== claims.run_id ||
      script.source_sha !== claims.source_sha ||
      script.manifest_sha256 !== claims.manifest_sha256 ||
      script.cell !== claims.cell ||
      script.party_shape !== claims.party_shape ||
      script.target_hostname !== claims.target_hostname ||
      script.target_hostname !== target.hostname ||
      [...script.scenarios].sort().join("\0") !== [...claims.scenarios].sort().join("\0")) {
    throw new TypeError("script_scope_mismatch");
  }
  const bookingStart = canonicalUtc(claims.booking_not_before_utc);
  const bookingEnd = canonicalUtc(claims.booking_not_after_utc);
  const scriptStart = canonicalUtc(script.not_before_utc);
  const scriptEnd = canonicalUtc(script.not_after_utc);
  const claimsIssued = canonicalUtc(claims.issued_at_utc);
  const claimsExpiry = canonicalUtc(claims.not_after_utc);
  const now = canonicalUtc(nowUtc);
  if (now === null ||
      scriptStart === null ||
      scriptEnd === null ||
      claimsIssued === null ||
      claimsExpiry === null ||
      scriptStart < bookingStart ||
       scriptEnd > bookingEnd ||
       scriptStart < claimsIssued ||
       claimsExpiry > scriptEnd ||
       now >= scriptEnd) {
    throw new TypeError("script_window_invalid");
  }
  return Object.freeze({
    script: deepFreeze(script),
    claims: deepFreeze(claims),
    target,
    scriptSha256: computedDigest,
    primaryKeySha256: trustedPublicKeySha256,
  });
}

export function digestScriptPayload(script) {
  if (!isRecord(script)) throw new TypeError("step_script_invalid");
  canonicalize(script);
  const payload = Object.assign(Object.create(null), script);
  delete payload.script_sha256;
  return digestHex(canonicalize(payload));
}

export function primaryKeySha256(publicKeyPem) {
  if (!isPublicKeyPem(publicKeyPem)) {
    throw new TypeError("primary_key_type_invalid");
  }
  const key = createPublicKey(publicKeyPem);
  if (key.asymmetricKeyType !== "ed25519" ||
      key.type !== "public" && key.type !== "private") {
    throw new TypeError("primary_key_type_invalid");
  }
  return publicKeyHash(key);
}

export function claimsSchemaKeys() {
  return [...CLAIMS_KEYS];
}

export function claimsEnvelopeSchemaKeys() {
  return [...ENVELOPE_KEYS];
}
