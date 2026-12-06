// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";
import { createPlayerClient } from "./player-client.mjs";
import { assertLivePorts } from "./ports.contract.mjs";
import { isPublicDnsHostname } from "./public-host.mjs";

const HOST_LANES = new Set(["linux-arm64", "macos-arm64"]);
const CLIENT_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/;

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function isPublicHttps(value) {
  if (typeof value !== "string" || value.length > 2048) return false;
  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    return false;
  }
  return parsed.protocol === "https:" &&
    parsed.username === "" &&
    parsed.password === "" &&
    (parsed.port === "" || parsed.port === "443") &&
    parsed.hash === "" &&
    isPublicDnsHostname(parsed.hostname);
}

/**
 * Request an operator lane without moving credentials into evidence, then
 * bind the resulting player adapter to the single approved public URL.
 *
 * @param {{ports: object, targetUrl: string}} options
 * @returns {object}
 */
export function createExternalClientHandoff({ ports, targetUrl } = {}) {
  const checked = assertLivePorts(ports);
  if (!isPublicHttps(targetUrl)) {
    throw new N4RunError("external_lane_unavailable");
  }
  const handoffPort = checked.ExternalClientHandoffPort;

  return Object.freeze({
    async requestLane(request) {
      if (!exactKeys(request, ["host", "client", "scenario", "partyShape"]) ||
          !HOST_LANES.has(request.host) ||
          typeof request.client !== "string" ||
          !CLIENT_PATTERN.test(request.client) ||
          !/^S[1-8]$/.test(request.scenario) ||
          !["1pc", "4pc"].includes(request.partyShape)) {
        throw new N4RunError("external_lane_unavailable");
      }
      const result = await handoffPort.requestLane({
        ...request,
        targetUrl,
      });
      if (!exactKeys(result, ["laneId", "url"]) ||
          typeof result.laneId !== "string" ||
          result.laneId.length === 0 ||
          result.laneId.length > 256 ||
          !/^[\x20-\x7e]+$/.test(result.laneId) ||
          result.url !== targetUrl) {
        throw new N4RunError("external_lane_unavailable");
      }
      const client = createPlayerClient({
        ports: checked,
        targetUrl,
        host: request.host,
        client: request.client,
        laneId: result.laneId,
      });
      return Object.freeze({ client, url: targetUrl });
    },
  });
}
