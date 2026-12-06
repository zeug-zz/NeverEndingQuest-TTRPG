// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { spawnSync } from "node:child_process";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  ADAPTER_CONTRACTS,
  assertAdapter,
  N4RunError,
} from "./contracts.mjs";
import {
  createEvidenceSink,
  assertEvidencePreflightUnchanged,
  inspectResumeEvidenceRoot,
  writeEvidenceRunPart,
} from "./evidence-sink.mjs";
import { runAndWrite } from "./drivers/common.mjs";
import { assertScenarioCoverage } from "./scenario-registry.mjs";
import { authorizeLiveRun } from "./live/authorization.mjs";

const ADAPTER_NAMES = Object.freeze(
  Object.keys(ADAPTER_CONTRACTS).filter((name) => name !== "EvidenceSink"),
);
const ADAPTER_BUNDLE_FIELDS = Object.freeze([
  "adapters",
  "fixture",
  "providerIdentity",
  "sensitiveValues",
]);
const REPOSITORY_ROOT = resolve(
  fileURLToPath(new URL("../../../../", import.meta.url)),
);
const HOST_ONLY_INVENTORY_PATH = join(
  REPOSITORY_ROOT,
  "web",
  "frontend",
  "e2e",
  "n4-run",
  "host_only_inventory.py",
);

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, expected) {
  if (!isRecord(value)) return false;
  const keys = Reflect.ownKeys(value);
  return keys.length === expected.length &&
    keys.every((key) => typeof key === "string") &&
    keys.sort().join("\0") === [...expected].sort().join("\0");
}

function boundedText(value, maximum = 128) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= maximum &&
    /^[\x20-\x7e]+$/.test(value);
}

function isDigest(value) {
  return typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
}

function assertFactoryResult(value, manifest, sink, state) {
  if (!exactKeys(value, ADAPTER_BUNDLE_FIELDS) ||
      !isRecord(value.adapters) ||
      Reflect.ownKeys(value.adapters).some((key) => typeof key !== "string") ||
      Object.keys(value.adapters).sort().join("\0") !==
        [...ADAPTER_NAMES].sort().join("\0") ||
      !isRecord(value.fixture) ||
      Object.keys(value.fixture).sort().join("\0") !== "fixture_id\0sha256" ||
      value.fixture.fixture_id !== manifest.seed_identity?.fixture_id ||
      !isDigest(value.fixture.sha256) ||
      !exactKeys(value.providerIdentity, ["model", "provider"]) ||
      !boundedText(value.providerIdentity.model) ||
      !boundedText(value.providerIdentity.provider) ||
      !Array.isArray(value.sensitiveValues) ||
      value.sensitiveValues.some((entry) =>
        !boundedText(entry, 512)
      )) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const adapters = { ...value.adapters };
  for (const name of ADAPTER_NAMES) {
    adapters[name] = assertAdapter(name, adapters[name]);
  }
  adapters.EvidenceSink = assertAdapter(
    "EvidenceSink",
    makeSinkAdapter(sink, state),
  );
  return {
    adapters: Object.freeze(adapters),
    fixture: Object.freeze({ ...value.fixture }),
    providerIdentity: Object.freeze({ ...value.providerIdentity }),
    sensitiveValues: Object.freeze([...value.sensitiveValues]),
  };
}

function makeSinkAdapter(sink, state) {
  return Object.freeze({
    writePreflight: (report) => sink.writePreflight(report),
    writeResult: (identity, result) => {
      const written = sink.writeResult(identity, result);
      state.writtenRows += 1;
      return written;
    },
    writeProviderLedger: (attempts) => sink.writeProviderLedger(attempts),
    writeRun: (record) => sink.writeRun(record),
    writeTeardown: (record) => sink.writeTeardown(record),
    seal: () => sink.seal(),
  });
}

function errorCode(error) {
  if (error instanceof N4RunError) return error.code;
  return "adapter_failed";
}

function newTeardown() {
  return {
    owned_processes_stopped: false,
    port_8360_free: false,
    port_8370_free: false,
    public_url_unreachable: false,
    public_url_unreachable_proof_sha256: null,
    port_8357_touched: false,
    gate_identity_revoked_or_deleted: false,
    redacted_evidence_retained: false,
  };
}

function providerAttemptRecord({
  metadata,
  attempt,
  providerIdentity,
  receipt,
}) {
  const rawCost = isRecord(receipt) ? receipt.cost_cents : undefined;
  return {
    host: metadata.host,
    scenario: metadata.scenario,
    task: metadata.task,
    attempt,
    model: providerIdentity.model,
    provider: providerIdentity.provider,
    retry_or_fallback: metadata.retryOrFallback,
    cost_cents: rawCost === "unknown" ||
        (Number.isSafeInteger(rawCost) && rawCost >= 0)
      ? rawCost
      : "unknown",
  };
}

function wrapAdapters(adapters, state, providerIdentity) {
  const wrapped = {};
  const pendingReservations = new Map();
  const attemptCounts = new Map();
  const taskAttemptCounts = new Map();
  for (const [name, adapter] of Object.entries(adapters)) {
    if (name === "EvidenceSink") {
      wrapped[name] = adapter;
      continue;
    }
    const methods = {};
    for (const method of ADAPTER_CONTRACTS[name].methods) {
      const operation = adapter[method];
      methods[method] = async (...args) => {
        if (name === "HostController" && method === "prepareIsolatedCopy") {
          state.hostOwned = true;
          state.hostStopped = false;
          state.port8360Free = false;
          state.port8370Free = false;
        }
        if (name === "HostController" && method === "startSharing") {
          state.sharingAttempted = true;
          state.gateIdentityRevoked = false;
        }
        if (name === "HostController" &&
            ["issuePlayerAccess", "issueInvalidAccess"].includes(method)) {
          state.gateIdentityCreated = true;
        }
        if (name === "TunnelController" && method === "start") {
          state.tunnelOwned = true;
          state.tunnelStopped = false;
          state.tunnelCreations += 1;
        }

        if (name === "ProviderLedger" && method === "reserve") {
          const [request] = args;
          let decision;
          try {
            decision = await operation.apply(adapter, args);
          } catch (error) {
            throw error;
          }
          if (isRecord(request) && isRecord(decision) &&
              decision.granted === true &&
              boundedText(decision.reservationId)) {
            const key = `${request.host}\0${request.scenario}`;
            const attempt = (attemptCounts.get(key) ?? 0) + 1;
            attemptCounts.set(key, attempt);
            const taskKey = `${key}\0${request.task}`;
            const taskAttempt = (taskAttemptCounts.get(taskKey) ?? 0) + 1;
            taskAttemptCounts.set(taskKey, taskAttempt);
            pendingReservations.set(decision.reservationId, {
              host: request.host,
              scenario: request.scenario,
              task: request.task,
              attempt,
              retryOrFallback: request.retry_or_fallback === true ||
                taskAttempt > 1,
            });
          }
          return decision;
        }

        if (name === "ProviderLedger" && method === "record") {
          const [reservation, receipt] = args;
          const reservationId = reservation?.reservationId;
          const metadata = pendingReservations.get(reservationId);
          let result;
          let failure;
          try {
            result = await operation.apply(adapter, args);
          } catch (error) {
            failure = error;
          }
          if (metadata) {
            pendingReservations.delete(reservationId);
            state.providerAttempts.push(providerAttemptRecord({
              metadata,
              attempt: metadata.attempt,
              providerIdentity,
              receipt,
            }));
          } else {
            state.providerLedgerInvalid = true;
          }
          if (failure) throw failure;
          return result;
        }

        let result;
        try {
          result = await operation.apply(adapter, args);
        } catch (error) {
          throw error;
        }

        if (name === "HostController" && method === "revokeSharing") {
          state.gateIdentityRevoked = result === true;
        } else if (name === "HostController" && method === "stopOwned") {
          state.hostStopped = result?.stopped === true;
          state.port8360Free = result?.port_8360_free === true ||
            result?.portsFree === true;
          state.port8370Free = result?.port_8370_free === true ||
            result?.portsFree === true;
          if (result?.port_8357_touched === true) {
            state.port8357Touched = true;
          }
        } else if (name === "TunnelController" && method === "stopOwned") {
          state.tunnelStopped = result?.stopped === true;
        } else if (
          name === "TunnelController" &&
          method === "provePublicUrlUnreachable"
        ) {
          if (result?.unreachable === true &&
              isDigest(result.proofSha256)) {
            state.publicUrlProofSha256 = result.proofSha256;
          }
        }
        return result;
      };
    }
    wrapped[name] = Object.freeze(methods);
  }
  return Object.freeze({
    adapters: Object.freeze(wrapped),
    flushProviderAttempts() {
      for (const [reservationId, metadata] of pendingReservations) {
        state.providerAttempts.push(providerAttemptRecord({
          metadata,
          attempt: metadata.attempt,
          providerIdentity,
          receipt: null,
        }));
        pendingReservations.delete(reservationId);
      }
    },
  });
}

async function attemptTeardown(adapters, state, hostname) {
  const teardown = newTeardown();
  if (adapters === null) return teardown;
  const host = adapters.HostController;
  const tunnel = adapters.TunnelController;

  if (state.sharingAttempted && !state.gateIdentityRevoked) {
    try {
      await host.revokeSharing();
    } catch {
      // The false teardown field is the retained result of the failed attempt.
    }
  }
  if (state.hostOwned && !state.hostStopped) {
    try {
      await host.stopOwned();
    } catch {
      // Still attempt the tunnel stop and public reachability proof below.
    }
  }
  if (state.tunnelOwned && !state.tunnelStopped) {
    try {
      await tunnel.stopOwned();
    } catch {
      // Still attempt the public reachability proof below.
    }
  }
  try {
    await tunnel.provePublicUrlUnreachable({ hostname });
  } catch {
    // The proof remains false unless a bounded proof result was observed.
  }

  teardown.owned_processes_stopped =
    state.hostOwned &&
    state.hostStopped &&
    (!state.tunnelOwned || state.tunnelStopped);
  teardown.port_8360_free = state.hostOwned && state.port8360Free;
  teardown.port_8370_free = state.hostOwned && state.port8370Free;
  teardown.port_8357_touched = state.port8357Touched;
  if (isDigest(state.publicUrlProofSha256)) {
    teardown.public_url_unreachable = true;
    teardown.public_url_unreachable_proof_sha256 =
      state.publicUrlProofSha256;
  }
  teardown.gate_identity_revoked_or_deleted =
    state.gateIdentityRevoked ||
    (!state.sharingAttempted && !state.gateIdentityCreated);
  teardown.redacted_evidence_retained = state.writtenRows > 0;
  return teardown;
}

function teardownIsProven(teardown) {
  return teardown.owned_processes_stopped &&
    teardown.port_8360_free &&
    teardown.port_8370_free &&
    teardown.public_url_unreachable &&
    teardown.port_8357_touched === false &&
    teardown.gate_identity_revoked_or_deleted &&
    teardown.redacted_evidence_retained;
}

function partIdFor(host, client, scenario) {
  return `${host}__${client}__${scenario}`;
}

/**
 * Load the production adapter bundle only after executeRunGate has checked
 * prerequisites, evidence identity, and booking-specific authorization.
 */
export async function productionAdapterFactory(input) {
  const module = await import("./live/factory.mjs");
  return module.createLiveAdapterBundle({
    ...input,
    repositoryRoot: REPOSITORY_ROOT,
  });
}

/**
 * Run one approved host/cell/scenario and append immutable rows plus one part.
 *
 * @param {object} input
 * @param {object} dependencies
 */
export async function executeRunGate(input, dependencies = {}) {
  const {
    root,
    pythonPath,
    runId,
    bookingId,
    sourceIdentity,
    manifest,
    manifestDigest,
    bookingDigest,
    preflightDigest,
    preflightReportSha256,
    repositoryRoot,
    cell,
    scenario,
    targetUrl,
    hostOnlyOperations,
  } = input;
  const expected = {
    runId,
    sourceSha: sourceIdentity?.git_sha,
    manifestDigest,
    bookingDigest,
    preflightDigest,
  };
  const layout = inspectResumeEvidenceRoot({
    root,
    expected,
    preflightReportSha256,
  });
  const scenarioCoverage = assertScenarioCoverage(manifest, cell)
    .filter((entry) => entry.scenario === scenario);
  if (scenarioCoverage.length === 0) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const identities = scenarioCoverage.map((entry) => ({
    host: cell.host,
    client: cell.client,
    scenario,
    partyShape: entry.partyShape,
  }));
  if (identities.some((identity) =>
    layout.rowIdentities.has([
      identity.host,
      identity.client,
      identity.scenario,
      identity.partyShape,
    ].join("/"))
  )) {
    throw new N4RunError("duplicate_result_row");
  }
  const partId = partIdFor(cell.host, cell.client, scenario);
  if (layout.runPartIds.has(partId)) {
    throw new N4RunError("duplicate_run_part");
  }
  if (!authorizeLiveRun({
    bookingId,
    authorization: dependencies.liveAdaptersAuthorization,
  })) {
    return {
      row_status: "BLOCKED",
      reason: "live_adapters_unavailable",
      rows_written: 0,
      part_written: false,
    };
  }

  const state = {
    hostOwned: false,
    hostStopped: false,
    port8360Free: false,
    port8370Free: false,
    sharingAttempted: false,
    gateIdentityCreated: false,
    gateIdentityRevoked: false,
    tunnelOwned: false,
    tunnelStopped: false,
    tunnelCreations: 0,
    publicUrlProofSha256: null,
    port8357Touched: false,
    writtenRows: 0,
    providerAttempts: [],
    providerLedgerInvalid: false,
  };
  const startedUtc = dependencies.nowUtc?.() ??
    new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  let createdAdapters = null;
  let adapterTracker = null;
  let rows = [];
  let executionError = null;
  let teardown = newTeardown();
  let adapters = null;
  let sink = null;
  const factory = dependencies.adapterFactory ?? productionAdapterFactory;
  try {
    const result = await factory({
      runId,
      bookingId,
      sourceIdentity,
      manifest,
      manifestDigest,
      bookingDigest,
      preflightDigest,
      cell,
      scenario,
      targetUrl,
      repositoryRoot,
    });
    sink = createEvidenceSink({
      root,
      pythonPath,
      mode: "resume",
      expected,
      preflightReportSha256,
      sensitiveValues: result?.sensitiveValues,
    });
    createdAdapters = assertFactoryResult(result, manifest, sink, state);
    adapterTracker = wrapAdapters(
      createdAdapters.adapters,
      state,
      createdAdapters.providerIdentity,
    );
    adapters = adapterTracker.adapters;
    const beforeHostStop = async () => {
      if (state.sharingAttempted && !state.gateIdentityRevoked) {
        const revoked = await adapters.HostController.revokeSharing();
        if (revoked !== true) throw new N4RunError("revoke_unproven");
      }
    };
    const context = {
      runId,
      manifest,
      cell,
      scenario,
      targetUrl,
      fixture: createdAdapters.fixture,
      adapters,
      beforeHostStop,
      ...(hostOnlyOperations === undefined
        ? {}
        : { hostOnlyOperations }),
    };
    rows = await runAndWrite(context);
    if (state.providerLedgerInvalid) {
      throw new N4RunError("provider_ledger_invalid");
    }
  } catch (error) {
    executionError = errorCode(error);
  } finally {
    adapterTracker?.flushProviderAttempts();
    if (adapters !== null) {
      teardown = await attemptTeardown(
        adapters,
        state,
        new URL(targetUrl).hostname,
      );
    }
  }

  if (sink === null) {
    sink = createEvidenceSink({
      root,
      pythonPath,
      mode: "resume",
      expected,
      preflightReportSha256,
    });
  }

  const assertionFailed = rows.some((row) =>
    row.assertions.some((assertion) => assertion.verdict !== "ok")
  );
  let rowStatus = "BLOCKED";
  let reason = executionError;
  if (assertionFailed) {
    rowStatus = "FAIL";
    reason = "scenario_assertion_failed";
  } else if (executionError === null && teardownIsProven(teardown)) {
    rowStatus = "RECORDED";
    reason = null;
  } else if (executionError === null) {
    reason = "teardown_unproven";
  }

  try {
    assertEvidencePreflightUnchanged(sink);
  } catch (error) {
    rowStatus = "BLOCKED";
    reason = errorCode(error);
  }
  teardown.redacted_evidence_retained = state.writtenRows > 0;
  const started = Date.parse(startedUtc);
  const endedUtc = dependencies.nowUtc?.() ??
    new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  if (!Number.isFinite(started) || !Number.isFinite(Date.parse(endedUtc))) {
    rowStatus = "BLOCKED";
    reason = "adapter_contract_invalid";
  }
  const part = {
    run_id: runId,
    source_sha: sourceIdentity.git_sha,
    manifest_sha256: manifestDigest,
    booking_digest: bookingDigest,
    preflight_digest: preflightDigest,
    host: cell.host,
    cell: `${cell.host}__${cell.client}`,
    scenario,
    started_utc: startedUtc,
    ended_utc: endedUtc,
    tunnel_creations: state.tunnelCreations,
    row_status: rowStatus,
  };
  try {
    writeEvidenceRunPart(sink, part, teardown, state.providerAttempts);
  } catch (error) {
    return {
      row_status: "BLOCKED",
      reason: errorCode(error),
      rows_written: state.writtenRows,
      part_written: false,
    };
  }
  try {
    assertEvidencePreflightUnchanged(sink);
  } catch (error) {
    return {
      row_status: "BLOCKED",
      reason: errorCode(error),
      rows_written: state.writtenRows,
      part_written: true,
    };
  }
  return {
    row_status: rowStatus,
    ...(reason === null ? {} : { reason }),
    rows_written: state.writtenRows,
    part_written: true,
  };
}

export function loadHostOnlyOperations(pythonPath, repositoryRoot = REPOSITORY_ROOT) {
  const environment = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: repositoryRoot,
    PYTHONDONTWRITEBYTECODE: "1",
    PYTHONNOUSERSITE: "1",
  };
  for (const key of ["HOME", "TMPDIR"]) {
    if (process.env[key] !== undefined) environment[key] = process.env[key];
  }
  let result;
  try {
    result = spawnSync(
      pythonPath,
      [HOST_ONLY_INVENTORY_PATH],
      {
        cwd: repositoryRoot,
        env: environment,
        encoding: "utf8",
        timeout: 30_000,
        maxBuffer: 65_536,
        shell: false,
      },
    );
  } catch {
    throw new N4RunError("host_only_inventory_missing");
  }
  if (result.error || result.status !== 0) {
    throw new N4RunError("host_only_inventory_missing");
  }
  try {
    const value = JSON.parse(result.stdout);
    if (!Array.isArray(value) || value.length === 0) {
      throw new Error("empty inventory");
    }
    return value;
  } catch {
    throw new N4RunError("host_only_inventory_missing");
  }
}

