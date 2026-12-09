// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { LIVE_PORT_CONTRACTS, assertLivePorts } from "./ports.contract.mjs";

const DIGEST = "1".repeat(64);

function defaultHostSnapshot(instanceId) {
  return Object.freeze({
    party_sha256: DIGEST,
    character_sha256s: Object.freeze({ character_001: DIGEST }),
    encounter_sha256s: Object.freeze({}),
    receipts: Object.freeze([]),
    revisions: Object.freeze({
      active_character_revision: 0,
      encounter_revision: 0,
      party_revision: 0,
    }),
    instance_id: instanceId,
    session_epoch_hash: DIGEST,
    active_character_hash: DIGEST,
    processing_state: "idle",
    event_order_hash: DIGEST,
    mutation_count: 0,
    roster_count: 1,
  });
}

function defaultExternalProof() {
  return {
    client_egress_sha256: "1".repeat(64),
    host_egress_sha256: "2".repeat(64),
    host_lan_cidrs: ["10.0.0.0/8"],
    client_routes_avoid_host_lan: true,
    route_evidence_sha256: "3".repeat(64),
    operator_attests_different_network: true,
    client_target_hostname: "neq-n4.example.org",
    request_scheme: "https",
    observed_at_utc: "2026-12-07T12:00:00Z",
    dns_a_records: ["1.1.1.1"],
    dns_aaaa_records: ["2606:4700:4700::1111"],
    tls_chain_valid: true,
    tls_hostname_match: true,
    tls_certificate_valid: true,
    certificate_fingerprint_sha256: "4".repeat(64),
    hosts_file_override_absent: true,
    os_proxy_override_absent: true,
    browser_proxy_override_absent: true,
    request_target_not_local_or_private: true,
    no_direct_route_to_host_lan: true,
    host_access_only_configured_ingress: true,
    host_access_record_sha256: "5".repeat(64),
    forwarded_client_ip_headers_trusted: false,
  };
}

const DEFAULTS = Object.freeze({
  HostPort: Object.freeze({
    inspectPath: ({ path }) => ({
      exists: true,
      isDirectory: true,
      isSymlink: false,
      realPath: path,
    }),
    fixtureIdentity: ({ fixtureId }) => ({
      fixtureId,
      seedSha256: DIGEST,
    }),
    prepareIsolatedCopy: () => ({
      fixtureId: "n4-capture-arena-seed-v1",
      seedSha256: DIGEST,
      sandboxRoot: "tmp/combat_capture",
    }),
    spawn: () => ({ instanceId: "fake-instance-1", pids: [83601] }),
    kill: () => ({ stopped: true }),
    inspectTeardown: () => ({
      port_8360_free: true,
      port_8370_free: true,
      port_8357_touched: false,
    }),
    startSharing: () => ({ laneId: "fake-lane-1" }),
    issuePlayerAccess: (slot) => Object.freeze({
      kind: "credential-handle",
      handle: `fake-player-${slot}`,
    }),
    issueInvalidAccess: () => Object.freeze({
      kind: "credential-handle",
      handle: "fake-invalid",
    }),
    seedCanaries: () => Object.freeze({
      kind: "canary-handle",
      handle: "fake-canary",
    }),
    snapshot: () => defaultHostSnapshot(),
    submitHostAction: () => ({
      accepted: true,
      applied: true,
      duplicate: false,
      busy: false,
      revision_after: 0,
      mutation_count_after: 0,
    }),
    revokeSharing: () => true,
    restartOwnedServer: ({ ownedPids = [] } = {}) => ({
      instanceId: "fake-instance-2",
      pids: [83602],
      stoppedPids: [...ownedPids],
    }),
    cutAckNextSubmission: () => ({ cut: true }),
  }),
  TunnelPort: Object.freeze({
    start: () => ({
      started: true,
      url: "https://neq-n4.example.org",
      hostname: "neq-n4.example.org",
    }),
    companionStatus: () => ({
      ready: true,
      matchingCandidates: 1,
      result: "target_verified",
      identityHash: DIGEST,
    }),
    interruptOwnedCompanion: () => ({ signalSent: true }),
    waitRecovered: () => ({ recovered: true }),
    stopOwned: () => ({ stopped: true }),
    provePublicUrlUnreachable: () => ({
      unreachable: true,
      proofSha256: DIGEST,
    }),
  }),
  PlayerPort: Object.freeze({
    identity: () => ({
      os: "windows",
      os_version: "fake-os",
      browser: "chrome",
      browser_version: "1.0.0",
    }),
    login: ({ credentialHandle }) => ({
      accepted: credentialHandle?.handle?.startsWith("fake-player-") === true,
      status: credentialHandle?.handle?.startsWith("fake-player-") === true
        ? 200
        : 401,
    }),
    snapshot: () => defaultHostSnapshot("fake-instance-1"),
    selectPc: () => ({ selected: true, revision: 2 }),
    submit: () => ({
      accepted: true,
      applied: true,
      duplicate: false,
      busy: false,
      revision_after: 1,
      mutation_count_after: 1,
    }),
    reconnect: () => ({
      connected: true,
      eventCursor: 0,
      snapshot: defaultHostSnapshot("fake-instance-1"),
    }),
    attemptStaleSession: () => ({
      accepted: false,
      refused: true,
      reauth_required: false,
      forces_reload: false,
    }),
    attemptStaleAsset: () => ({
      accepted: false,
      refused: true,
      reauth_required: false,
      forces_reload: false,
    }),
    probeHostOnlySurface: () => "denied",
    scanSnapshotCanaries: () => false,
    collectBroadcasts: () => ({
      sha256: DIGEST,
      count: 0,
      canary_found: false,
    }),
    probeUnsafeRendering: () => "rejected",
    disconnect: () => ({ disconnected: true }),
    exportBundle: ({ rows }) => ({
      exported: true,
      rowCount: rows.length,
      external_network_proof: defaultExternalProof(),
    }),
  }),
  ExternalClientHandoffPort: Object.freeze({
    requestLane: ({ targetUrl }) => ({
      laneId: "fake-lane-1",
      url: targetUrl,
    }),
  }),
  ProviderPort: Object.freeze({
    identity: () => ({
      model: "synthetic-model",
      provider: "synthetic-provider",
    }),
  }),
  ClockPort: Object.freeze({
    nowUtc: () => "2026-12-07T12:00:00Z",
    monotonic: () => 0,
    sleep: () => undefined,
  }),
});

function cloneCallValue(value) {
  if (value === null || typeof value !== "object") return value;
  if (Array.isArray(value)) return value.map(cloneCallValue);
  const copy = {};
  for (const [key, child] of Object.entries(value)) {
    copy[key] = cloneCallValue(child);
  }
  return copy;
}

/**
 * Construct deterministic ports that cannot start processes, browsers,
 * listeners, tunnels, providers, or network requests. Calls and injected
 * failures are observable for adapter tests.
 *
 * @param {{overrides?: object, failures?: object}} options
 * @returns {{ports: object, calls: Array<object>}}
 */
export function createFakePorts({ overrides = {}, failures = {} } = {}) {
  const calls = [];
  const ports = {};
  const fakeHostState = {
    instanceId: "fake-instance-1",
    pids: [83601],
  };

  for (const [name, contract] of Object.entries(LIVE_PORT_CONTRACTS)) {
    const portOverrides = overrides[name] ?? {};
    const portFailures = failures[name] ?? {};
    if (Reflect.ownKeys(portOverrides).some((key) =>
      typeof key !== "string" || !contract.methods.includes(key) ||
      typeof portOverrides[key] !== "function"
    ) || Reflect.ownKeys(portFailures).some((key) =>
      typeof key !== "string" || !contract.methods.includes(key)
    )) {
      throw new TypeError("Fake port overrides must match the port contract.");
    }

    const implementation = {};
    for (const method of contract.methods) {
      implementation[method] = async (...args) => {
        calls.push(Object.freeze({
          port: name,
          method,
          args: cloneCallValue(args),
        }));
        const failure = portFailures[method];
        if (failure) {
          throw new Error(typeof failure === "string" ? failure : "fake_port_failure");
        }
        const operation = portOverrides[method] ??
          (name === "HostPort" && method === "snapshot"
            ? () => defaultHostSnapshot(fakeHostState.instanceId)
            : DEFAULTS[name][method]);
        const result = await operation(...args);
        if (name === "HostPort" &&
            method === "spawn" &&
            portOverrides[method] === undefined &&
            result !== null &&
            typeof result === "object") {
          fakeHostState.instanceId = result.instanceId;
          fakeHostState.pids = [...result.pids];
        }
        if (name === "HostPort" &&
            method === "restartOwnedServer" &&
            portOverrides[method] === undefined &&
            result !== null &&
            typeof result === "object") {
          fakeHostState.instanceId = result.instanceId;
          fakeHostState.pids = [...result.pids];
        }
        return result;
      };
    }
    ports[name] = Object.freeze(implementation);
  }

  return Object.freeze({
    ports: Object.freeze(assertLivePorts(Object.freeze(ports))),
    calls,
  });
}
