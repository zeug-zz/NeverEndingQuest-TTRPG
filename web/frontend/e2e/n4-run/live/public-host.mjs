// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { isIP } from "node:net";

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

export function isPublicDnsHostname(hostname) {
  if (typeof hostname !== "string" || hostname.length === 0) return false;

  const normalized = hostname.toLowerCase();
  const bracketedIpv6 = normalized[0] === "[" &&
    normalized[normalized.length - 1] === "]" &&
    isIP(normalized.slice(1, -1)) === 6;
  if (isIP(normalized) !== 0 || bracketedIpv6) return false;

  const labels = normalized.split(".");
  return normalized.length <= 253 &&
    labels.length >= 2 &&
    labels.every((label) => DNS_LABEL.test(label)) &&
    !RESERVED_TOP_LEVEL_LABELS.has(labels[labels.length - 1]);
}

function ipv6Words(address) {
  const normalized = address.toLowerCase();
  if (normalized.includes("%")) return null;
  let value = normalized;
  if (value.includes(".")) {
    const lastColon = value.lastIndexOf(":");
    const ipv4 = value.slice(lastColon + 1);
    const bytes = ipv4.split(".").map(Number);
    if (bytes.length !== 4 || bytes.some((byte) => byte < 0 || byte > 255)) {
      return null;
    }
    const high = ((bytes[0] << 8) | bytes[1]).toString(16);
    const low = ((bytes[2] << 8) | bytes[3]).toString(16);
    value = `${value.slice(0, lastColon + 1)}${high}:${low}`;
  }
  const halves = value.split("::");
  if (halves.length > 2) return null;
  const left = halves[0] === "" ? [] : halves[0].split(":");
  const right = halves.length === 1 || halves[1] === ""
    ? []
    : halves[1].split(":");
  const missing = 8 - left.length - right.length;
  if ((halves.length === 1 && missing !== 0) ||
      (halves.length === 2 && missing < 1)) {
    return null;
  }
  const words = [
    ...left,
    ...Array(missing).fill("0"),
    ...right,
  ].map((word) => Number.parseInt(word, 16));
  return words.length === 8 &&
    words.every((word) => Number.isInteger(word) && word >= 0 && word <= 0xffff)
    ? words
    : null;
}

function hasIpv6Prefix(words, prefix, bits) {
  const fullWords = Math.floor(bits / 16);
  const remainder = bits % 16;
  for (let index = 0; index < fullWords; index += 1) {
    if (words[index] !== prefix[index]) return false;
  }
  if (remainder === 0) return true;
  const mask = (0xffff << (16 - remainder)) & 0xffff;
  return (words[fullWords] & mask) === (prefix[fullWords] & mask);
}

const RESERVED_IPV4_RANGES = Object.freeze([
  [0x00000000, 8],
  [0x0a000000, 8],
  [0x64400000, 10],
  [0x7f000000, 8],
  [0xa9fe0000, 16],
  [0xac100000, 12],
  [0xc0000000, 24],
  [0xc0000200, 24],
  [0xc0586300, 24],
  [0xc0a80000, 16],
  [0xc6120000, 15],
  [0xc6336400, 24],
  [0xcb007100, 24],
  [0xe0000000, 4],
  [0xf0000000, 4],
]);

function ipv4Value(address) {
  return address.split(".").reduce(
    (value, part) => ((value << 8) | Number(part)) >>> 0,
    0,
  );
}

function isPublicIpv4(address) {
  const value = ipv4Value(address);
  return RESERVED_IPV4_RANGES.every(([network, bits]) => {
    const mask = bits === 0 ? 0 : (0xffffffff << (32 - bits)) >>> 0;
    return ((value & mask) >>> 0) !== network;
  });
}

export function isPublicIpAddress(address, family = undefined) {
  if (typeof address !== "string") return false;
  const detectedFamily = isIP(address);
  if (detectedFamily === 0 ||
      (family !== undefined && family !== detectedFamily)) {
    return false;
  }
  if (detectedFamily === 4) return isPublicIpv4(address);

  const words = ipv6Words(address);
  if (words === null ||
      (words[0] & 0xe000) !== 0x2000 ||
      // IPv4-mapped, discard-only 6to4, documentation, and special-purpose
      // 2001 allocations are not accepted as public tunnel peers.
      words[0] === 0x2002 ||
      hasIpv6Prefix(words, [0x2001, 0], 23) ||
      hasIpv6Prefix(words, [0x2001, 0x0db8], 32) ||
      hasIpv6Prefix(words, [0x3fff], 20) ||
      words.slice(0, 5).every((word) => word === 0) &&
        words[5] === 0xffff) {
    return false;
  }
  return true;
}
