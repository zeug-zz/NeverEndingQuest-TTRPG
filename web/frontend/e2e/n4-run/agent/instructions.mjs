// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { verifySignedScript } from "./verify-script.mjs";

const INPUT_KEYS = Object.freeze([
  "scriptBytes",
  "claimsBytes",
  "targetUrl",
  "trustedPublicKeySha256",
  "nowUtc",
  "privateReturnChannel",
]);
const SECRET_VALUE = /(?:\b[A-Za-z0-9_-]{43}\b|-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|https?:\/\/|(?:^|\s)Bearer\s+[A-Za-z0-9._~-]+)/i;
const SAFE_CHANNEL = /^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$/;
const SECRET_CHANNEL = /(?:token|secret|password|credential|invitation|cookie|private[_ -]?key|api[_ -]?key)/i;
const SAFE_REASON = /^[a-z][a-z0-9_]{0,63}$/;

function exactKeys(value, keys) {
  return value !== null &&
    typeof value === "object" &&
    !Array.isArray(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function validateInput(input) {
  if (!exactKeys(input, INPUT_KEYS) ||
      typeof input.privateReturnChannel !== "string" ||
      !SAFE_CHANNEL.test(input.privateReturnChannel) ||
      SECRET_CHANNEL.test(input.privateReturnChannel) ||
      SECRET_VALUE.test(input.privateReturnChannel)) {
    throw new TypeError("instruction_input_invalid");
  }
  return verifySignedScript({
    scriptBytes: input.scriptBytes,
    claimsBytes: input.claimsBytes,
    targetUrl: input.targetUrl,
    trustedPublicKeySha256: input.trustedPublicKeySha256,
    nowUtc: input.nowUtc,
  });
}

function renderInstructionSheet(verified, privateReturnChannel) {
  const { script, claims, primaryKeySha256 } = verified;
  const scenarios = [...script.scenarios].sort().join(", ");
  return [
    "# N4 External Operator Instructions",
    "",
    "## Approved booking",
    `- Booking: ${script.booking_id}`,
    `- Run: ${script.run_id}`,
    `- Source SHA: ${script.source_sha}`,
    `- Manifest SHA-256: ${script.manifest_sha256}`,
    `- Cell: ${script.cell}`,
    `- Scenarios: ${scenarios}`,
    `- Party shape: ${script.party_shape}`,
    `- Exact booked target hostname: ${script.target_hostname}`,
    `- Script SHA-256: ${script.script_sha256}`,
    `- Script expires at (UTC): ${claims.not_after_utc}`,
    `- Primary public-key SHA-256 pin (DER SPKI): ${primaryKeySha256}`,
    "",
    "## Before running",
    "1. Confirm the booking, run, source SHA, manifest digest, cell, scenarios, party shape, and hostname above match the approved booking packet.",
    "2. Confirm the primary public-key SHA-256 pin matches the independently received trust pin. The agent verifies the signed claims, Ed25519 step-script signature, script digest, and all booking bindings before its first request.",
    "3. Confirm the signed script is within its UTC validity window. The agent checks expiry before every step and stops at the stated expiry.",
    "4. Use the assigned operator device, OS, and browser lane only. Do not launch a browser on the host.",
    "5. Confirm the operator device is on a network outside the host LAN. Record client and host egress hashes, host LAN CIDRs, route evidence, and the operator's different-network attestation.",
    "6. Record DNS A/AAAA answers for the exact hostname, public-address status, TLS chain and validity, certificate SAN hostname match, and certificate fingerprint.",
    "7. Confirm no hosts-file override, OS proxy override, or browser proxy override is active. Record route evidence showing no loopback, RFC1918, or direct host-LAN target.",
    "",
    "## Run and return",
    "1. Use only the signed step script and claims file named for this booking. Do not edit or retarget either file.",
    "2. Use only the primary-supplied approved agent launcher for this booking. This source module is not a standalone launcher; if no approved launcher was supplied, stop and contact the primary through the private channel.",
    "3. The approved launcher accepts only `--script <SIGNED_SCRIPT_FILE> --claims <SIGNED_CLAIMS_FILE> --bundle-out <NEW_OUTPUT_DIRECTORY>`.",
    "4. Enter the separately delivered one-time agent token only at the hidden no-echo prompt. It is consumed before the first request; never place it in argv, environment, files, logs, or evidence.",
    "5. The agent may contact only the exact booked public HTTPS hostname above. Do not use a redirect, alias, LAN address, callback, or host-control endpoint.",
    "6. Return only the generated checksummed bundle through the approved private evidence channel. Do not return credentials, invitations, cookies, authorization headers, session IDs, or signing material.",
    `- Approved private return channel: ${privateReturnChannel}`,
    "",
    "## Stop conditions",
    "- Stop without making a request if the key pin, signature, digest, booking binding, target hostname, or validity window does not verify.",
    "- Stop if the target hostname differs from the approved booking, or any request would leave the public HTTPS origin.",
    "- Stop if the assigned device/browser lane or external-network, DNS, TLS, route, proxy, or hosts-file proof is unavailable or mismatched.",
    "- Stop at token or script expiry, on any timeout, missing observation, replay refusal, or agent BLOCKED/FAIL result. Never retry an action by resubmitting it.",
    "- Stop and use the private channel if a credential, invitation, token, private signing key, cookie, session ID, or other secret could be exposed.",
    "",
  ].join("\n");
}

/**
 * Generate a booking-bound operator sheet only from a verified signed script.
 *
 * @param {object} input
 * @returns {string}
 */
export function generateOperatorInstructionSheet(input = {}) {
  const verified = validateInput(input);
  const sheet = renderInstructionSheet(verified, input.privateReturnChannel);
  if (SECRET_VALUE.test(sheet)) {
    throw new TypeError("instruction_secret_material_refused");
  }
  return sheet;
}

/**
 * Reverify the signed booking material and require byte-for-byte sheet parity.
 *
 * @param {{sheet:string,scriptBytes:Uint8Array|string,claimsBytes:Uint8Array|string,targetUrl:string,trustedPublicKeySha256:string,nowUtc:string,privateReturnChannel:string}} input
 * @returns {Readonly<{valid:boolean,reason:string|null}>}
 */
export function verifyOperatorInstructionSheet(input = {}) {
  try {
    if (!exactKeys(input, [...INPUT_KEYS, "sheet"]) ||
        typeof input.sheet !== "string" ||
        SECRET_VALUE.test(input.sheet)) {
      return Object.freeze({
        valid: false,
        reason: "instruction_sheet_invalid",
      });
    }
    const expected = generateOperatorInstructionSheet({
      scriptBytes: input.scriptBytes,
      claimsBytes: input.claimsBytes,
      targetUrl: input.targetUrl,
      trustedPublicKeySha256: input.trustedPublicKeySha256,
      nowUtc: input.nowUtc,
      privateReturnChannel: input.privateReturnChannel,
    });
    if (input.sheet !== expected) {
      return Object.freeze({
        valid: false,
        reason: "instruction_sheet_mismatch",
      });
    }
    return Object.freeze({ valid: true, reason: null });
  } catch (error) {
    const reason = typeof error?.message === "string" &&
      SAFE_REASON.test(error.message)
      ? error.message
      : "instruction_sheet_invalid";
    return Object.freeze({ valid: false, reason });
  }
}
