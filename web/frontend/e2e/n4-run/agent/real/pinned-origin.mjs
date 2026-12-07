// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { isIP } from "node:net";
import { lookup as nativeLookup } from "node:dns/promises";

const PROXY_ENV_KEYS = Object.freeze([
  "HTTP_PROXY",
  "http_proxy",
  "HTTPS_PROXY",
  "https_proxy",
  "ALL_PROXY",
  "all_proxy",
  "NO_PROXY",
  "no_proxy",
  "NODE_USE_ENV_PROXY",
]);
const TLS_OVERRIDE_ENV_KEYS = Object.freeze([
  "NODE_TLS_REJECT_UNAUTHORIZED",
  "NODE_EXTRA_CA_CERTS",
  "SSL_CERT_DIR",
  "SSL_CERT_FILE",
  "SSLKEYLOGFILE",
  "OPENSSL_CONF",
  "OPENSSL_CONF_INCLUDE",
  "OPENSSL_MODULES",
  "NODE_OPTIONS",
]);
const RESERVED_TOP_LEVEL_LABELS = new Set([
  "localhost",
  "local",
  "invalid",
  "test",
  "example",
  "internal",
  "lan",
  "home",
  "corp",
]);
const DNS_LABEL = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const IPV4_DENY_CIDRS = Object.freeze([
  "0.0.0.0/8",
  "10.0.0.0/8",
  "100.64.0.0/10",
  "127.0.0.0/8",
  "169.254.0.0/16",
  "172.16.0.0/12",
  "192.0.0.0/24",
  "192.0.2.0/24",
  "192.31.196.0/24",
  "192.88.99.0/24",
  "192.168.0.0/16",
  "192.175.48.0/24",
  "198.18.0.0/15",
  "198.51.100.0/24",
  "203.0.113.0/24",
  "224.0.0.0/4",
  "240.0.0.0/4",
]);
const IPV6_PUBLIC_CIDR = "2000::/3";
const IPV6_DENY_CIDRS = Object.freeze([
  "::/128",
  "::1/128",
  "::ffff:0:0/96",
  "64:ff9b::/96",
  "64:ff9b:1::/48",
  "100::/64",
  "2001::/23",
  "2001:db8::/32",
  "2002::/16",
  "3fff::/20",
]);
const MAX_DNS_ANSWERS = 32;

function ipv4Number(address) {
  if (typeof address !== "string" || isIP(address) !== 4) return null;
  const parts = address.split(".");
  if (parts.length !== 4) return null;
  let result = 0n;
  for (const part of parts) {
    if (!/^(0|[1-9][0-9]{0,2})$/.test(part)) return null;
    const octet = Number(part);
    if (octet > 255) return null;
    result = (result << 8n) | BigInt(octet);
  }
  return result;
}

function ipv6Number(address) {
  if (typeof address !== "string" ||
      /[%]/.test(address) ||
      isIP(address) !== 6) {
    return null;
  }
  let value = address.toLowerCase();
  const components = value.split(":");
  const finalComponent = components.at(-1);
  if (finalComponent !== undefined && finalComponent.includes(".")) {
    const ipv4 = ipv4Number(finalComponent);
    if (ipv4 === null) return null;
    const dottedWords = [
      Number((ipv4 >> 16n) & 0xffffn).toString(16),
      Number(ipv4 & 0xffffn).toString(16),
    ];
    components.splice(-1, 1, ...dottedWords);
    value = components.join(":");
  }

  const doubleColon = value.indexOf("::");
  if (doubleColon !== -1 &&
      value.indexOf("::", doubleColon + 2) !== -1) {
    return null;
  }
  const leftText = doubleColon === -1 ? value : value.slice(0, doubleColon);
  const rightText = doubleColon === -1 ? "" : value.slice(doubleColon + 2);
  const left = leftText === "" ? [] : leftText.split(":");
  const right = rightText === "" ? [] : rightText.split(":");
  if ([...left, ...right].some((word) => !/^[0-9a-f]{1,4}$/.test(word))) {
    return null;
  }
  const missing = 8 - left.length - right.length;
  if ((doubleColon === -1 && missing !== 0) ||
      (doubleColon !== -1 && missing < 1)) {
    return null;
  }
  const words = [
    ...left,
    ...Array.from({ length: Math.max(0, missing) }, () => "0"),
    ...right,
  ];
  if (words.length !== 8) return null;
  let result = 0n;
  for (const word of words) {
    result = (result << 16n) | BigInt(`0x${word}`);
  }
  return result;
}

function parseCidr(cidr, family) {
  const [address, prefixText] = cidr.split("/");
  const prefix = Number(prefixText);
  const bits = family === 4 ? 32 : 128;
  const value = family === 4 ? ipv4Number(address) : ipv6Number(address);
  if (value === null || !Number.isInteger(prefix) ||
      prefix < 0 || prefix > bits) {
    throw new TypeError("agent_network_policy_invalid");
  }
  const shift = BigInt(bits - prefix);
  const mask = prefix === 0 ? 0n : ((1n << BigInt(prefix)) - 1n) << shift;
  return Object.freeze({ value: value & mask, mask });
}

function inCidr(value, range) {
  return (value & range.mask) === range.value;
}

const IPV4_DENY_RANGES = Object.freeze(
  IPV4_DENY_CIDRS.map((range) => parseCidr(range, 4)),
);
const IPV6_PUBLIC_RANGE = parseCidr(IPV6_PUBLIC_CIDR, 6);
const IPV6_DENY_RANGES = Object.freeze(
  IPV6_DENY_CIDRS.map((range) => parseCidr(range, 6)),
);

export function isPublicUnicastAddress(address) {
  const family = isIP(address);
  if (family === 4) {
    const value = ipv4Number(address);
    return value !== null &&
      !IPV4_DENY_RANGES.some((range) => inCidr(value, range));
  }
  if (family === 6) {
    const value = ipv6Number(address);
    return value !== null &&
      inCidr(value, IPV6_PUBLIC_RANGE) &&
      !IPV6_DENY_RANGES.some((range) => inCidr(value, range));
  }
  return false;
}

export function validateBookedHostname(hostname) {
  if (typeof hostname !== "string" ||
      hostname.length === 0 ||
      hostname.length > 253) {
    throw new TypeError("agent_target_hostname_invalid");
  }
  const normalized = hostname.toLowerCase();
  const labels = normalized.split(".");
  if (hostname !== normalized ||
      isIP(normalized) !== 0 ||
      labels.length < 2 ||
      labels.some((label) => !DNS_LABEL.test(label)) ||
      RESERVED_TOP_LEVEL_LABELS.has(labels.at(-1))) {
    throw new TypeError("agent_target_hostname_invalid");
  }
  return hostname;
}

export function validateBookedTargetUrl(targetUrl, bookedHostname) {
  validateBookedHostname(bookedHostname);
  if (typeof targetUrl !== "string") {
    throw new TypeError("agent_target_url_invalid");
  }
  let parsed;
  try {
    parsed = new URL(targetUrl);
  } catch {
    throw new TypeError("agent_target_url_invalid");
  }
  if (parsed.protocol !== "https:" ||
      parsed.hostname !== bookedHostname ||
      parsed.username !== "" ||
      parsed.password !== "" ||
      parsed.pathname !== "/" ||
      parsed.search !== "" ||
      parsed.hash !== "" ||
      targetUrl !== `https://${bookedHostname}/`) {
    throw new TypeError("agent_target_url_invalid");
  }
  return parsed;
}

export function assertRealAgentEnvironment(env = process.env) {
  const keys = new Set(Object.keys(env).map((key) => key.toLowerCase()));
  if (PROXY_ENV_KEYS.some((key) => keys.has(key.toLowerCase()))) {
    throw new TypeError("agent_proxy_environment_refused");
  }
  if (TLS_OVERRIDE_ENV_KEYS.some((key) => keys.has(key.toLowerCase()))) {
    throw new TypeError("agent_tls_override_environment_refused");
  }
}

export async function resolvePublicAddress(hostname, resolver = nativeLookup) {
  validateBookedHostname(hostname);
  const answers = await resolver(hostname, { all: true, verbatim: true });
  if (!Array.isArray(answers) ||
      answers.length === 0 ||
      answers.length > MAX_DNS_ANSWERS) {
    throw new TypeError("agent_dns_resolution_failed");
  }
  const seen = new Set();
  const checked = [];
  for (const answer of answers) {
    if (answer === null ||
        typeof answer !== "object" ||
        typeof answer.address !== "string" ||
        ![4, 6].includes(isIP(answer.address)) ||
        !isPublicUnicastAddress(answer.address) ||
        (answer.family !== undefined &&
         answer.family !== isIP(answer.address))) {
      throw new TypeError("agent_dns_non_public_answer");
    }
    if (!seen.has(answer.address)) {
      seen.add(answer.address);
      checked.push(Object.freeze({
        address: answer.address,
        family: isIP(answer.address),
      }));
    }
  }
  return Object.freeze({ ...checked[0], hostname });
}

export function pinnedLookup(address) {
  if (address === null ||
      typeof address !== "object" ||
      typeof address.address !== "string" ||
      !isPublicUnicastAddress(address.address) ||
      typeof address.hostname !== "string" ||
      ![4, 6].includes(address.family)) {
    throw new TypeError("agent_dns_non_public_answer");
  }
  return (hostname, options, callback) => {
    if (hostname !== address.hostname) {
      callback(new TypeError("agent_dns_hostname_mismatch"));
      return;
    }
    if (options?.all === true) {
      callback(null, [{ address: address.address, family: address.family }]);
      return;
    }
    callback(null, address.address, address.family);
  };
}

export const REAL_AGENT_NETWORK_POLICY = Object.freeze({
  ipv4DenyCidrs: IPV4_DENY_CIDRS,
  ipv6PublicCidr: IPV6_PUBLIC_CIDR,
  ipv6DenyCidrs: IPV6_DENY_CIDRS,
  maxDnsAnswers: MAX_DNS_ANSWERS,
  proxyEnvironmentKeys: PROXY_ENV_KEYS,
  tlsOverrideEnvironmentKeys: TLS_OVERRIDE_ENV_KEYS,
});
