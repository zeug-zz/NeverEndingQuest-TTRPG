// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";

export const N4_REAL_PORTS_FACTORY_TOKEN = Symbol("n4-real-ports-factory");

export const REAL_PORTS_LIMITS = Object.freeze({
  maxDigestBytes: 16 * 1024 * 1024,
  maxOutputBytes: 64 * 1024,
  maxCommandMs: 30_000,
  maxHttpMs: 10_000,
});

const DEFAULT_ENV_ALLOWLIST = Object.freeze([
  "HOME",
  "LANG",
  "LC_ALL",
  "LC_CTYPE",
  "PATH",
  "TEMP",
  "TMP",
  "TMPDIR",
]);

function safeOwner(value) {
  return typeof value === "string" &&
    /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(value);
}

function validPid(value) {
  return Number.isSafeInteger(value) && value > 0;
}

function validDigest(value) {
  return typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
}

function toBytes(value) {
  if (typeof value === "string") return new TextEncoder().encode(value);
  if (value instanceof Uint8Array) return value;
  throw new N4RunError("adapter_contract_invalid");
}

/**
 * Require the factory capability and two independent exact booking-ID guards.
 * The environment and runtime facts are supplied by the injected sys object.
 *
 * @param {object} options
 * @returns {string}
 */
export function assertRealPortsArmed({
  input,
  sys,
  factoryToken,
} = {}) {
  const bookingId = input?.bookingId;
  const env = sys?.env;
  if (factoryToken !== N4_REAL_PORTS_FACTORY_TOKEN ||
      typeof bookingId !== "string" ||
      bookingId.length === 0 ||
      env === null ||
      typeof env !== "object" ||
      env.N4_LIVE_ADAPTERS_AUTHORIZED !== bookingId ||
      env.N4_REAL_PORTS_ARMED !== bookingId ||
      typeof sys?.runtime?.isTestEnvironment !== "function" ||
      sys.runtime.isTestEnvironment() !== false) {
    throw new N4RunError("live_adapters_unavailable");
  }
  return bookingId;
}

/**
 * Create a child environment from an explicit allowlist. Extra values must be
 * supplied by the caller and must not shadow inherited values accidentally.
 *
 * @param {object} source
 * @param {object} additions
 * @param {string[]} allowlist
 * @returns {object}
 */
export function makeSafeEnvironment(
  source,
  additions = {},
  allowlist = DEFAULT_ENV_ALLOWLIST,
) {
  if (source === null ||
      typeof source !== "object" ||
      Array.isArray(source) ||
      additions === null ||
      typeof additions !== "object" ||
      Array.isArray(additions) ||
      !Array.isArray(allowlist) ||
      allowlist.some((key) => typeof key !== "string" || key.length === 0)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const allowed = new Set(allowlist);
  const result = Object.create(null);
  for (const key of allowlist) {
    const value = source[key];
    if (typeof value === "string" &&
        value.length > 0 &&
        value.length <= 4096 &&
        !/[\0\r\n]/.test(value)) {
      result[key] = value;
    }
  }
  for (const [key, value] of Object.entries(additions)) {
    if (!allowed.has(key) ||
        typeof value !== "string" ||
        value.length === 0 ||
        value.length > 4096 ||
        /[\0\r\n]/.test(value)) {
      throw new N4RunError("adapter_contract_invalid");
    }
    result[key] = value;
  }
  return Object.freeze(result);
}

/**
 * Read a bounded regular file through sys and compare its SHA-256 to a pin.
 *
 * @param {object} sys
 * @param {string} path
 * @param {string} expectedSha256
 * @param {number} [maxBytes]
 * @returns {Promise<boolean>}
 */
export async function verifyPinnedDigest(
  sys,
  path,
  expectedSha256,
  maxBytes = REAL_PORTS_LIMITS.maxDigestBytes,
) {
  if (typeof path !== "string" ||
      !validDigest(expectedSha256) ||
      !Number.isSafeInteger(maxBytes) ||
      maxBytes < 1 ||
      maxBytes > REAL_PORTS_LIMITS.maxDigestBytes ||
      typeof sys?.fs?.readFileBounded !== "function" ||
      typeof sys?.crypto?.sha256 !== "function") {
    return false;
  }
  try {
    const bytes = toBytes(await sys.fs.readFileBounded(path, maxBytes));
    if (bytes.byteLength > maxBytes) return false;
    const actual = await sys.crypto.sha256(bytes);
    return validDigest(actual) && actual === expectedSha256;
  } catch {
    return false;
  }
}

/**
 * Keep process output bounded while preserving whether any bytes were omitted.
 *
 * @param {Iterable<string|Uint8Array>} chunks
 * @param {number} [maxBytes]
 * @returns {{text: string, bytes: number, truncated: boolean}}
 */
export function collectBoundedOutput(
  chunks,
  maxBytes = REAL_PORTS_LIMITS.maxOutputBytes,
) {
  if (chunks === null ||
      chunks === undefined ||
      typeof chunks[Symbol.iterator] !== "function" ||
      !Number.isSafeInteger(maxBytes) ||
      maxBytes < 0 ||
      maxBytes > REAL_PORTS_LIMITS.maxOutputBytes) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const selected = [];
  let bytes = 0;
  let truncated = false;
  for (const chunk of chunks) {
    const encoded = toBytes(chunk);
    if (encoded.byteLength > maxBytes - bytes) {
      const remaining = maxBytes - bytes;
      if (remaining > 0) selected.push(encoded.subarray(0, remaining));
      bytes += remaining;
      truncated = true;
      break;
    }
    selected.push(encoded);
    bytes += encoded.byteLength;
  }
  const joined = new Uint8Array(bytes);
  let offset = 0;
  for (const chunk of selected) {
    joined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return Object.freeze({
    text: new TextDecoder("utf-8", { fatal: false }).decode(joined),
    bytes,
    truncated,
  });
}

/**
 * Run one injected operation under an injected timer; invoke cleanup after a
 * timeout and never depend on a process-global timer in adapter code.
 *
 * @param {object} sys
 * @param {() => Promise<unknown>|unknown} operation
 * @param {number} timeoutMs
 * @param {() => Promise<unknown>|unknown} [onTimeout]
 * @returns {Promise<unknown>}
 */
export async function withRealPortTimeout(
  sys,
  operation,
  timeoutMs,
  onTimeout,
) {
  if (typeof operation !== "function" ||
      !Number.isSafeInteger(timeoutMs) ||
      timeoutMs < 1 ||
      timeoutMs > REAL_PORTS_LIMITS.maxCommandMs ||
      typeof sys?.timers?.setTimeout !== "function" ||
      typeof sys?.timers?.clearTimeout !== "function" ||
      (onTimeout !== undefined && typeof onTimeout !== "function")) {
    throw new N4RunError("adapter_contract_invalid");
  }
  let timer;
  let timedOut = false;
  const timeout = new Promise((_, reject) => {
    timer = sys.timers.setTimeout(async () => {
      timedOut = true;
      try {
        await onTimeout?.();
      } catch {
        // The caller receives the stable timeout code; cleanup is best effort.
      }
      reject(new N4RunError("live_adapters_unavailable"));
    }, timeoutMs);
  });
  try {
    return await Promise.race([
      Promise.resolve().then(operation),
      timeout,
    ]);
  } finally {
    if (!timedOut) sys.timers.clearTimeout(timer);
  }
}

/**
 * A small ownership registry. It never signals by itself; callers can only
 * obtain process handles registered under the exact run/instance owner.
 *
 * @returns {object}
 */
export function createOwnedPidRegistry() {
  const entries = new Map();
  return Object.freeze({
    register(owner, pid, handle) {
      if (!safeOwner(owner) || !validPid(pid) || handle === null ||
          handle === undefined) {
        throw new N4RunError("adapter_contract_invalid");
      }
      let owned = entries.get(owner);
      if (owned === undefined) {
        owned = new Map();
        entries.set(owner, owned);
      }
      if (owned.has(pid)) throw new N4RunError("adapter_contract_invalid");
      owned.set(pid, handle);
      return true;
    },
    get(owner, pid) {
      if (!safeOwner(owner) || !validPid(pid)) return undefined;
      return entries.get(owner)?.get(pid);
    },
    has(owner, pid) {
      return this.get(owner, pid) !== undefined;
    },
    pids(owner) {
      if (!safeOwner(owner)) return Object.freeze([]);
      return Object.freeze([...(entries.get(owner)?.keys() ?? [])]);
    },
    remove(owner, pid) {
      if (!safeOwner(owner) || !validPid(pid)) return false;
      const owned = entries.get(owner);
      if (owned === undefined) return false;
      const removed = owned.delete(pid);
      if (owned.size === 0) entries.delete(owner);
      return removed;
    },
  });
}
