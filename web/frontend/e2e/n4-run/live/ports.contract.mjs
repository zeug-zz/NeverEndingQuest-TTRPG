// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";

const freezePort = (description, methods) => Object.freeze({
  description,
  methods: Object.freeze([...methods]),
});

/**
 * All effects outside the N4 adapter process cross one of these injected ports.
 * The adapters own policy and evidence shaping; ports own narrowly-scoped I/O.
 */
export const LIVE_PORT_CONTRACTS = Object.freeze({
  HostPort: freezePort("Isolated local host lifecycle and canonical state.", [
    "inspectPath",
    "fixtureIdentity",
    "prepareIsolatedCopy",
    "spawn",
    "kill",
    "inspectTeardown",
    "startSharing",
    "issuePlayerAccess",
    "issueInvalidAccess",
    "seedCanaries",
    "snapshot",
    "submitHostAction",
    "revokeSharing",
    "restartOwnedServer",
    "cutAckNextSubmission",
  ]),
  TunnelPort: freezePort("Owned public tunnel lifecycle and bounded recovery.", [
    "start",
    "companionStatus",
    "interruptOwnedCompanion",
    "waitRecovered",
    "stopOwned",
    "provePublicUrlUnreachable",
  ]),
  PlayerPort: freezePort(
    "Cell-bound verified observations; this port performs no network I/O.",
    [
      "identity",
      "login",
      "snapshot",
      "selectPc",
      "submit",
      "reconnect",
      "attemptStaleSession",
      "attemptStaleAsset",
      "probeHostOnlySurface",
      "scanSnapshotCanaries",
      "collectBroadcasts",
      "probeUnsafeRendering",
      "disconnect",
      "exportBundle",
    ],
  ),
  ExternalClientHandoffPort: freezePort(
    "Issues signed cell instructions and waits for a verified private return.",
    ["requestLane"],
  ),
  ProviderPort: freezePort("Approved model/provider identity, without dispatch.", [
    "identity",
  ]),
  ClockPort: freezePort("Injectable UTC and monotonic time.", [
    "nowUtc",
    "monotonic",
    "sleep",
  ]),
});

function isPlainRecord(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const prototype = Object.getPrototypeOf(value);
  return prototype === Object.prototype || prototype === null;
}

/**
 * Reject unexpected port names/methods so they cannot silently widen the
 * authority given to an adapter.
 *
 * @param {unknown} ports
 * @returns {object}
 */
export function assertLivePorts(ports) {
  const names = Object.keys(LIVE_PORT_CONTRACTS);
  if (!isPlainRecord(ports) ||
      Reflect.ownKeys(ports).some((key) => typeof key !== "string") ||
      Object.keys(ports).sort().join("\0") !== [...names].sort().join("\0")) {
    throw new N4RunError("adapter_contract_invalid");
  }

  for (const [name, contract] of Object.entries(LIVE_PORT_CONTRACTS)) {
    const port = ports[name];
    if (!isPlainRecord(port) ||
        Reflect.ownKeys(port).some((key) => typeof key !== "string") ||
        Object.keys(port).sort().join("\0") !== [...contract.methods].sort().join("\0") ||
        contract.methods.some((method) => typeof port[method] !== "function")) {
      throw new N4RunError("adapter_contract_invalid");
    }
  }
  return ports;
}
