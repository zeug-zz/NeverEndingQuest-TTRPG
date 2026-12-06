// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";
import { assertLivePorts } from "./ports.contract.mjs";
import { isPublicDnsHostname } from "./public-host.mjs";

const HOST_LANES = new Set(["linux-arm64", "macos-arm64"]);
const MAX_INTERRUPTION_SECONDS = 60;
const DIGEST_PATTERN = /^[a-f0-9]{64}$/;
const RUN_ID_PATTERN =
  /^n4-20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3])[0-5]\d[0-5]\dZ-[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/;
const TARGET_RESULTS = new Set([
  "target_verified",
  "target_unproven",
  "target_ambiguous",
  "owned_host_unproven",
  "target_changed",
  "observation_unavailable",
  "observation_invalid",
]);

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function publicHttpsUrl(value) {
  if (typeof value !== "string" || value.length > 2048) return null;
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    return null;
  }
  const hostname = parsed.hostname.toLowerCase();
  if (parsed.protocol !== "https:" ||
      parsed.username !== "" ||
      parsed.password !== "" ||
      (parsed.port !== "" && parsed.port !== "443") ||
      parsed.hash !== "" ||
      !isPublicDnsHostname(hostname)) {
    return null;
  }
  return Object.freeze({ url: parsed.href, hostname });
}

function assertHostAndRun(host, runId) {
  if (!HOST_LANES.has(host) ||
      typeof runId !== "string" ||
      !RUN_ID_PATTERN.test(runId)) {
    throw new N4RunError("adapter_contract_invalid");
  }
}

/**
 * Adapter for the run-owned tunnel port. The tunnel port receives only the
 * fixed local listener and run identity; raw process identifiers never leave
 * the port boundary.
 *
 * @param {{ports: object, targetUrl: string}} options
 * @returns {object}
 */
export function createTunnelController({ ports, targetUrl } = {}) {
  const checked = assertLivePorts(ports);
  const target = publicHttpsUrl(targetUrl);
  if (!target) throw new N4RunError("adapter_contract_invalid");
  const port = checked.TunnelPort;
  let runId = null;
  let host = null;
  let started = false;
  let stopped = false;
  let lastVerifiedIdentity = null;

  return Object.freeze({
    async start(request) {
      if (!exactKeys(request, ["host", "runId"])) {
        throw new N4RunError("adapter_contract_invalid");
      }
      assertHostAndRun(request.host, request.runId);
      if (started) throw new N4RunError("adapter_contract_invalid");
      const result = await port.start({
        host: request.host,
        runId: request.runId,
        localPort: 8360,
        playerPort: 8370,
        targetHostname: target.hostname,
      });
      const observedTarget = publicHttpsUrl(result?.url);
      if (!exactKeys(result, ["started", "url", "hostname"]) ||
          result.started !== true ||
          !observedTarget ||
          result.hostname !== observedTarget.hostname ||
          observedTarget.hostname !== target.hostname) {
        throw new N4RunError("adapter_contract_invalid");
      }
      host = request.host;
      runId = request.runId;
      started = true;
      stopped = false;
      lastVerifiedIdentity = null;
      return Object.freeze({ started: true, hostname: target.hostname });
    },

    async companionStatus() {
      if (!started) throw new N4RunError("adapter_contract_invalid");
      const result = await port.companionStatus({ host, runId });
      if (!exactKeys(result, [
        "ready",
        "matchingCandidates",
        "result",
        "identityHash",
      ]) ||
          typeof result.ready !== "boolean" ||
          !Number.isSafeInteger(result.matchingCandidates) ||
          result.matchingCandidates < 0 ||
          !TARGET_RESULTS.has(result.result) ||
          (result.identityHash !== null &&
            !DIGEST_PATTERN.test(result.identityHash))) {
        throw new N4RunError("adapter_contract_invalid");
      }
      lastVerifiedIdentity =
        result.ready === true &&
          result.matchingCandidates === 1 &&
          result.result === "target_verified" &&
          typeof result.identityHash === "string"
          ? result.identityHash
          : null;
      return Object.freeze({ ...result });
    },

    async interruptOwnedCompanion(request) {
      if (!exactKeys(request, ["maxSeconds", "expectedIdentityHash"]) ||
          !Number.isSafeInteger(request.maxSeconds) ||
          request.maxSeconds <= 0 ||
          request.maxSeconds > MAX_INTERRUPTION_SECONDS ||
          !DIGEST_PATTERN.test(request.expectedIdentityHash) ||
          !started ||
          request.expectedIdentityHash !== lastVerifiedIdentity) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.interruptOwnedCompanion({
        host,
        runId,
        maxSeconds: request.maxSeconds,
        expectedIdentityHash: lastVerifiedIdentity,
      });
      if (!exactKeys(result, ["signalSent"]) ||
          typeof result.signalSent !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({ signalSent: result.signalSent });
    },

    async waitRecovered(request) {
      if (!exactKeys(request, ["deadlineMonotonic"]) ||
          typeof request.deadlineMonotonic !== "number" ||
          !Number.isFinite(request.deadlineMonotonic) ||
          request.deadlineMonotonic < 0 ||
          !started) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.waitRecovered({
        host,
        runId,
        deadlineMonotonic: request.deadlineMonotonic,
        maxSeconds: MAX_INTERRUPTION_SECONDS,
      });
      if (!exactKeys(result, ["recovered"]) ||
          typeof result.recovered !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({ recovered: result.recovered });
    },

    async stopOwned() {
      const result = await port.stopOwned({ host, runId });
      if (!exactKeys(result, ["stopped"]) ||
          typeof result.stopped !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      stopped = result.stopped;
      started = !stopped && started;
      lastVerifiedIdentity = null;
      return Object.freeze({ stopped });
    },

    async provePublicUrlUnreachable(request) {
      if (!exactKeys(request, ["hostname"]) ||
          request.hostname !== target.hostname) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.provePublicUrlUnreachable({
        hostname: target.hostname,
        runId,
        host,
      });
      if (!exactKeys(result, ["unreachable", "proofSha256"]) ||
          typeof result.unreachable !== "boolean" ||
          (result.unreachable
            ? !DIGEST_PATTERN.test(result.proofSha256)
            : result.proofSha256 !== null)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({ ...result });
    },
  });
}
