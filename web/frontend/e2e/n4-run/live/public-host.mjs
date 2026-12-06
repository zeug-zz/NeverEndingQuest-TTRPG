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

export function isPublicDnsHostname(hostname) {
  if (typeof hostname !== "string" || hostname.length === 0) return false;

  const normalized = hostname.toLowerCase();
  const bracketedIpv6 = normalized[0] === "[" &&
    normalized[normalized.length - 1] === "]" &&
    isIP(normalized.slice(1, -1)) === 6;
  if (isIP(normalized) !== 0 || bracketedIpv6) return false;

  const labels = normalized.split(".");
  return labels.length >= 2 &&
    labels.every((label) => label.length > 0) &&
    !RESERVED_TOP_LEVEL_LABELS.has(labels[labels.length - 1]);
}
