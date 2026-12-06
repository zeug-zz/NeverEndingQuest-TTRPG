// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  isBroadcastSummary,
  isCanonicalSnapshot,
  isCredentialHandle,
  isExternalNetworkProof,
  isLedgerTotals,
  isLoginResult,
  isProviderCallReceipt,
  isSubmissionReceipt,
  N4RunError,
} from "../contracts.mjs";
import { assertLivePorts } from "./ports.contract.mjs";
import { isPublicDnsHostname } from "./public-host.mjs";

const CLIENT_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/;
const HOST_LANES = new Set(["linux-arm64", "macos-arm64"]);
const DIGEST_PATTERN = /^[a-f0-9]{64}$/;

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
  return Object.freeze({ href: parsed.href, hostname });
}

function safeText(value, max = 512) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= max &&
    /^[\x20-\x7e]+$/.test(value);
}

function assertPublicUrl(value, expected) {
  const actual = publicHttpsUrl(value);
  if (!actual || actual.href !== expected.href) {
    throw new N4RunError("external_lane_unavailable");
  }
  return actual.href;
}

function cloneProof(proof) {
  return Object.freeze(Object.fromEntries(
    Object.entries(proof).map(([key, value]) => [
      key,
      Array.isArray(value) ? Object.freeze([...value]) : value,
    ]),
  ));
}

/**
 * Wrap the external player's I/O port. URLs are parsed structurally (never by
 * substring) and every request remains bound to one approved public HTTPS lane.
 *
 * @param {{ports: object, targetUrl: string, host: string, client: string, laneId: string}} options
 * @returns {object}
 */
export function createPlayerClient({
  ports,
  targetUrl,
  host,
  client,
  laneId,
} = {}) {
  const checked = assertLivePorts(ports);
  const target = publicHttpsUrl(targetUrl);
  if (!target ||
      !HOST_LANES.has(host) ||
      typeof client !== "string" ||
      !CLIENT_PATTERN.test(client) ||
      !safeText(laneId)) {
    throw new N4RunError("external_lane_unavailable");
  }
  const port = checked.PlayerPort;
  const base = Object.freeze({
    host,
    client,
    laneId,
    targetUrl: target.href,
  });

  return Object.freeze({
    async identity() {
      const result = await port.identity(base);
      if (!exactKeys(result, [
        "os",
        "os_version",
        "browser",
        "browser_version",
      ]) ||
          Object.values(result).some((value) => !safeText(value))) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({ ...result });
    },

    async login(url, credentialHandle) {
      const safeUrl = assertPublicUrl(url, target);
      if (!isCredentialHandle(credentialHandle)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.login({
        ...base,
        url: safeUrl,
        credentialHandle,
      });
      if (!isLoginResult(result)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({ ...result });
    },

    async snapshot() {
      const result = await port.snapshot(base);
      if (!isCanonicalSnapshot(result)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return result;
    },

    async selectPc(request) {
      if (!exactKeys(request, ["characterKey"]) ||
          !safeText(request.characterKey, 128)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.selectPc({ ...base, ...request });
      if (!exactKeys(result, ["selected", "revision"]) ||
          typeof result.selected !== "boolean" ||
          !Number.isSafeInteger(result.revision) ||
          result.revision < 0) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({ ...result });
    },

    async submit(request) {
      if (!exactKeys(request, ["action", "requestId"]) ||
          !safeText(request.action, 4096) ||
          !safeText(request.requestId, 128)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.submit({ ...base, ...request });
      if (!isSubmissionReceipt(result) && !isProviderCallReceipt(result)) {
        throw new N4RunError("receipt_invalid");
      }
      return Object.freeze({ ...result });
    },

    async reconnect() {
      const result = await port.reconnect(base);
      if (!isRecord(result) ||
          result.connected !== true ||
          !Number.isSafeInteger(result.eventCursor) ||
          result.eventCursor < 0 ||
          !isCanonicalSnapshot(result.snapshot)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({
        connected: true,
        eventCursor: result.eventCursor,
        snapshot: result.snapshot,
      });
    },

    async attemptStaleSession(request) {
      if (!exactKeys(request, ["priorIdentity"]) || !isRecord(request.priorIdentity)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.attemptStaleSession({ ...base, ...request });
      if (!isRecord(result) ||
          typeof result.accepted !== "boolean" ||
          typeof result.refused !== "boolean" ||
          typeof result.reauth_required !== "boolean" ||
          typeof result.forces_reload !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({
        accepted: result.accepted,
        refused: result.refused,
        reauth_required: result.reauth_required,
        forces_reload: result.forces_reload,
      });
    },

    async attemptStaleAsset(request) {
      if (!exactKeys(request, ["priorIdentity"]) || !isRecord(request.priorIdentity)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.attemptStaleAsset({ ...base, ...request });
      if (!isRecord(result) ||
          typeof result.accepted !== "boolean" ||
          typeof result.refused !== "boolean" ||
          typeof result.reauth_required !== "boolean" ||
          typeof result.forces_reload !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({
        accepted: result.accepted,
        refused: result.refused,
        reauth_required: result.reauth_required,
        forces_reload: result.forces_reload,
      });
    },

    async probeHostOnlySurface(request) {
      if (!exactKeys(request, ["operation"]) || !isRecord(request.operation)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.probeHostOnlySurface({ ...base, ...request });
      return result === "denied" ? "denied" : "not-denied";
    },

    async scanSnapshotCanaries(request) {
      if (!exactKeys(request, ["canaryHandle"]) ||
          !isRecord(request.canaryHandle) ||
          request.canaryHandle.kind !== "canary-handle") {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.scanSnapshotCanaries({ ...base, ...request });
      if (typeof result !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      return result;
    },

    async collectBroadcasts(request) {
      if (!exactKeys(request, ["canaryHandle"]) ||
          !isRecord(request.canaryHandle) ||
          request.canaryHandle.kind !== "canary-handle") {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.collectBroadcasts({ ...base, ...request });
      if (!isBroadcastSummary(result)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({ ...result });
    },

    async probeUnsafeRendering() {
      const result = await port.probeUnsafeRendering(base);
      if (result !== "rejected" && result !== "rendered") {
        throw new N4RunError("adapter_contract_invalid");
      }
      return result;
    },

    async disconnect() {
      const result = await port.disconnect(base);
      if (!exactKeys(result, ["disconnected"]) ||
          result.disconnected !== true) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return Object.freeze({ disconnected: true });
    },

    async exportBundle(request) {
      if (!exactKeys(request, ["rows"]) ||
          !Array.isArray(request.rows) ||
          request.rows.length === 0 ||
          request.rows.some((row) =>
            !exactKeys(row, ["scenario", "party_shape"]) ||
            !/^S[1-8]$/.test(row.scenario) ||
            !["1pc", "4pc"].includes(row.party_shape)
          )) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await port.exportBundle({ ...base, ...request });
      if (!isRecord(result) ||
          !isExternalNetworkProof(result.external_network_proof)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const proof = cloneProof(result.external_network_proof);
      return Object.freeze({
        exported: true,
        rowCount: request.rows.length,
        external_network_proof: proof,
      });
    },
  });
}
