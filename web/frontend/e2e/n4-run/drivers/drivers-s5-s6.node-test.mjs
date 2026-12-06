// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  isCanonicalSnapshot,
  isScenarioResult,
  N4RunError,
} from "../contracts.mjs";
import { createEvidenceSink } from "../evidence-sink.mjs";
import { createFakes } from "../fakes.mjs";
import {
  assertScenarioCoverage,
  buildScenarioRegistry,
} from "../scenario-registry.mjs";
import {
  evaluateS5,
  evaluateS6,
  MAX_TUNNEL_INTERRUPTION_SECONDS,
} from "./failure-injection-evaluators.mjs";
import { getScenarioDriver, SCENARIO_DRIVERS } from "./index.mjs";
import { runAndWrite } from "./common.mjs";

const REPOSITORY_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../../..",
);
const CHANGE_ROOT = join(
  REPOSITORY_ROOT,
  "openspec",
  "changes",
  "v2-internet-gameplay-verification",
);
const DRAFT_PATH = join(
  CHANGE_ROOT,
  "reports",
  "n4-live-manifest.draft.json",
);
const PARITY_HELPER_PATH = join(
  dirname(fileURLToPath(import.meta.url)),
  "..",
  "failure-injection-parity.py",
);
const SCRATCH_PARENT = join(REPOSITORY_ROOT, "tmp");
mkdirSync(SCRATCH_PARENT, { recursive: true });
const SCRATCH_ROOT = mkdtempSync(join(SCRATCH_PARENT, "n4-s5-s6-"));
const RUN_ID = "n4-20261206T120000Z-s5-s6-tests";
const FIXTURE_SHA = "3".repeat(64);
const ACCEPTED_REQUEST_ID = "raw-request-marker";
const PENDING_REQUEST_ID = "raw-pending-marker";
const PRIVATE_EPOCH = "raw-epoch-marker";
const PRIVATE_BUILD = "raw-build-marker";
const PRIVATE_ASSET = "raw-asset-marker";
const PRIVATE_PID = "raw-pid-marker";
const PRIVATE_ARGV = "raw-argv-marker";
const CLIENT_IDENTITY = Object.freeze({
  "windows-chrome": ["windows", "chrome"],
  "windows-edge": ["windows", "edge"],
  "linux-chrome": ["linux", "chrome"],
  "linux-firefox": ["linux", "firefox"],
  "macos-safari": ["macos", "safari"],
  "macos-chrome": ["macos", "chrome"],
});

test.after(() => {
  rmSync(SCRATCH_ROOT, { recursive: true, force: true });
});

function clone(value) {
  return structuredClone(value);
}

function hash(value) {
  return createHash("sha256").update(value).digest("hex");
}

function frozenManifest() {
  const manifest = JSON.parse(readFileSync(DRAFT_PATH, "ascii"));
  manifest.description = "Synthetic provider-free S5/S6 driver test manifest.";
  manifest.status = "frozen";
  manifest.model_provider_route = "approved-synthetic-provider-route";
  for (const cell of manifest.matrix.cells) cell.owner_approved = true;
  return manifest;
}

function firstCell(manifest, scenario) {
  const cell = manifest.matrix.cells.find((candidate) =>
    candidate.owner_approved === true &&
    candidate.scenarios.includes(scenario)
  );
  assert.ok(cell, `approved cell not found for ${scenario}`);
  return cell;
}

function makeContext(scenario, options = {}) {
  const manifest = options.manifest ?? frozenManifest();
  const cell = options.cell ?? firstCell(manifest, scenario);
  const fakes = createFakes({
    scripts: options.scripts,
    failures: options.failures,
    providerCaps: options.providerCaps,
  });
  return {
    context: {
      runId: RUN_ID,
      scenario,
      manifest,
      cell,
      fixture: {
        fixture_id: manifest.seed_identity.fixture_id,
        sha256: FIXTURE_SHA,
      },
      adapters: fakes.adapters,
    },
    fakes,
    manifest,
    cell,
  };
}

function failureState(options = {}) {
  return {
    healthy: options.healthy ?? true,
    request_receipts: options.requestReceipts ?? [{
      request_id: ACCEPTED_REQUEST_ID,
      request_count: 1,
      receipt_count: 1,
      applied_count: 1,
      mutation_count: 1,
      duplicate_count: 0,
    }],
    pending_request_ids: options.pendingRequestIds ?? [PENDING_REQUEST_ID],
    client_build_id: options.clientBuildId ?? PRIVATE_BUILD,
    asset_identity: options.assetIdentity ?? PRIVATE_ASSET,
    event_cursor: options.eventCursor ?? 12,
  };
}

function canonicalSnapshot(options = {}) {
  return {
    party_sha256: options.partySha ?? "1".repeat(64),
    character_sha256s: options.characterHashes ?? {
      "character-one": "2".repeat(64),
      "character-two": "3".repeat(64),
      "character-three": "4".repeat(64),
      "character-four": "5".repeat(64),
    },
    encounter_sha256s: options.encounterHashes ?? {
      "encounter-one": "6".repeat(64),
    },
    receipts: [],
    revisions: {
      active_character_revision: options.activeRevision ?? 4,
      party_revision: 1,
      encounter_revision: 1,
    },
    instance_id: options.instanceId ?? "fake-instance-before",
    session_epoch_hash: options.sessionEpochHash ?? "8".repeat(64),
    active_character_hash: options.activeCharacterHash ?? "9".repeat(64),
    processing_state: options.processingState ?? "idle",
    event_order_hash: options.eventOrderHash ?? "a".repeat(64),
    mutation_count: options.mutationCount ?? 1,
    roster_count: 4,
    failure_injection: options.failureInjection ?? failureState(),
  };
}

function reconnectResult(snapshot, options = {}) {
  return {
    connected: options.connected ?? true,
    eventCursor:
      options.eventCursor ?? snapshot.failure_injection.event_cursor,
    snapshot,
  };
}

function s5Scripts(options = {}) {
  const before = options.before ?? canonicalSnapshot();
  const after = options.after ?? before;
  const reconnectSnapshot = options.reconnectSnapshot ?? after;
  const tunnelScripts = {};
  const playerScripts = {
    reconnect: reconnectResult(reconnectSnapshot, options.reconnectOptions),
  };
  const clockScripts = {};
  if (options.statuses) {
    tunnelScripts.companionStatus = options.statuses;
  }
  if (options.interrupt) {
    tunnelScripts.interruptOwnedCompanion = options.interrupt;
  }
  if (options.waitRecovered) {
    tunnelScripts.waitRecovered = options.waitRecovered;
  }
  if (options.clockValues) {
    clockScripts.monotonic = options.clockValues;
  }
  return {
    HostController: { snapshot: [before, after, after] },
    TunnelController: tunnelScripts,
    PlayerClient: playerScripts,
    Clock: clockScripts,
  };
}

function s6Scripts(options = {}) {
  const before = options.before ?? canonicalSnapshot({
    partySha: "1".repeat(64),
    instanceId: "fake-instance-before",
    sessionEpochHash: "8".repeat(64),
    failureInjection: failureState({
      requestReceipts: [],
      pendingRequestIds: [],
      eventCursor: 12,
    }),
  });
  let requestId = null;
  const afterSnapshot = () => canonicalSnapshot({
    partySha: options.afterPartySha ?? "b".repeat(64),
    instanceId: options.afterInstanceId ?? "fake-instance-after",
    sessionEpochHash: options.afterSessionEpochHash ?? "c".repeat(64),
    eventOrderHash: "d".repeat(64),
    mutationCount: 2,
    failureInjection: failureState({
      requestReceipts: requestId
        ? [{
          request_id: requestId,
          request_count: options.requestCount ?? 1,
          receipt_count: options.receiptCount ?? 1,
          applied_count: options.appliedCount ?? 1,
          mutation_count: options.mutationCount ?? 1,
          duplicate_count: options.duplicateCount ?? 0,
        }]
        : [],
      pendingRequestIds: [],
      clientBuildId: PRIVATE_BUILD,
      assetIdentity: PRIVATE_ASSET,
      eventCursor: 13,
    }),
  });
  const playerScripts = {
    submit: ({ requestId: observedRequestId }) => {
      requestId = observedRequestId;
      return {
        accepted: true,
        applied: true,
        duplicate: false,
        busy: false,
        revision_after: 5,
        mutation_count_after: 2,
        failure_injection_submission: {
          attempt_count: options.attemptCount ?? 1,
          admitted: options.admitted ?? true,
          committed: options.committed ?? true,
          acknowledgement_lost: options.acknowledgementLost ?? true,
        },
      };
    },
    reconnect: () => reconnectResult(afterSnapshot()),
  };
  if (options.staleSession) {
    playerScripts.attemptStaleSession = options.staleSession;
  }
  if (options.staleAsset) {
    playerScripts.attemptStaleAsset = options.staleAsset;
  }
  return {
    HostController: {
      snapshot: [before, afterSnapshot],
      restartOwnedServer: {
        instanceId: options.afterInstanceId ?? "fake-instance-after",
      },
    },
    PlayerClient: playerScripts,
  };
}

async function expectCode(promise, code) {
  await assert.rejects(promise, (error) => {
    assert.ok(error instanceof N4RunError);
    assert.equal(error.code, code);
    return true;
  });
}

function callRows(fakes, adapter, method) {
  return fakes.calls.filter(
    (call) => call.adapter === adapter && call.method === method,
  );
}

test("S1-S8 registry includes injected S5/S6 drivers and rejects S9", () => {
  assert.deepEqual(Object.keys(SCENARIO_DRIVERS), [
    "S1",
    "S2",
    "S3",
    "S4",
    "S5",
    "S6",
    "S7",
    "S8",
  ]);
  assert.equal(typeof getScenarioDriver("S5").run, "function");
  assert.equal(typeof getScenarioDriver("S6").run, "function");
  assert.throws(() => getScenarioDriver("S9"), {
    code: "scenario_driver_missing",
  });
});

test("S5 happy path returns one 4pc collector row and stops owned adapters", async () => {
  const { context, fakes } = makeContext("S5", {
    scripts: s5Scripts({ clockValues: [10, 12] }),
  });
  const [row] = await getScenarioDriver("S5").run(context);
  assert.equal(row.party_shape, "4pc");
  assert.deepEqual(row.assertions.map((item) => item.id), [
    "S5-authoritative-cursor-restored",
    "S5-accepted-action-not-replayed",
    "S5-interruption-within-cap",
  ]);
  assert.ok(row.assertions.every((item) => item.verdict === "ok"));
  assert.equal(row.failure_injection.interruption.seconds, 2);
  assert.equal(row.failure_injection.interruption.target_checks.length, 3);
  assert.equal(row.failure_injection.interruption.signal_sent, true);
  assert.equal(isScenarioResult(row), true);
  assert.ok(
    callRows(fakes, "PlayerClient", "disconnect")[0].sequence <
      callRows(fakes, "TunnelController", "interruptOwnedCompanion")[0]
        .sequence,
  );
  assert.equal(callRows(fakes, "TunnelController", "stopOwned").length, 1);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S5 marks an authoritative cursor mismatch without changing the other assertions", async () => {
  const after = canonicalSnapshot();
  const { context } = makeContext("S5", {
    scripts: s5Scripts({
      after,
      reconnectOptions: {
        eventCursor: after.failure_injection.event_cursor + 1,
      },
    }),
  });
  const [row] = await getScenarioDriver("S5").run(context);
  assert.deepEqual(row.assertions.map((item) => item.verdict), [
    "fail",
    "ok",
    "ok",
  ]);
});

test("S5 marks a replayed accepted action as a single failed assertion", async () => {
  const after = canonicalSnapshot({
    failureInjection: failureState({
      requestReceipts: [{
        request_id: ACCEPTED_REQUEST_ID,
        request_count: 2,
        receipt_count: 2,
        applied_count: 2,
        mutation_count: 2,
        duplicate_count: 1,
      }],
    }),
  });
  const { context } = makeContext("S5", {
    scripts: s5Scripts({ after }),
  });
  const [row] = await getScenarioDriver("S5").run(context);
  assert.deepEqual(row.assertions.map((item) => item.verdict), [
    "ok",
    "fail",
    "ok",
  ]);
});

test("S5 enforces the 60-second ceiling even when the manifest cap is higher", async () => {
  const scripts = s5Scripts({ clockValues: [10, 71] });
  const manifest = frozenManifest();
  manifest.caps.max_tunnel_interruption_seconds = 120;
  const { context, fakes } = makeContext("S5", { manifest, scripts });
  const [row] = await getScenarioDriver("S5").run(context);
  assert.equal(MAX_TUNNEL_INTERRUPTION_SECONDS, 60);
  assert.equal(row.failure_injection.interruption.effective_cap_seconds, 60);
  assert.deepEqual(row.assertions.map((item) => item.verdict), [
    "ok",
    "ok",
    "fail",
  ]);
  assert.equal(
    callRows(fakes, "TunnelController", "interruptOwnedCompanion")[0]
      .args[0].maxSeconds,
    60,
  );
});

test("S5 refuses to interrupt before a positively identified target", async () => {
  const { context, fakes } = makeContext("S5", {
    scripts: s5Scripts({
      statuses: [{
        ready: true,
        matchingCandidates: 0,
        result: "target_unproven",
        identityHash: null,
      }],
    }),
  });
  const [row] = await getScenarioDriver("S5").run(context);
  assert.equal(callRows(fakes, "TunnelController", "interruptOwnedCompanion").length, 0);
  assert.equal(row.failure_injection.interruption.signal_sent, false);
  assert.equal(row.failure_injection.interruption.target_checks[0].result, "target_unproven");
  assert.deepEqual(row.assertions.map((item) => item.verdict), [
    "fail",
    "ok",
    "fail",
  ]);
});

test("S5 refuses when repeated identity checks change before interruption", async () => {
  const { context, fakes } = makeContext("S5", {
    scripts: s5Scripts({
      statuses: [
        {
          ready: true,
          matchingCandidates: 1,
          result: "target_verified",
          identityHash: "5".repeat(64),
        },
        {
          ready: true,
          matchingCandidates: 1,
          result: "target_verified",
          identityHash: "6".repeat(64),
        },
      ],
    }),
  });
  const [row] = await getScenarioDriver("S5").run(context);
  assert.equal(callRows(fakes, "TunnelController", "interruptOwnedCompanion").length, 0);
  assert.equal(row.failure_injection.interruption.signal_sent, false);
  assert.equal(row.failure_injection.interruption.target_checks[1].result, "target_changed");
});

test("S5 writes no row when recovery is unproven and still cleans up", async () => {
  const { context, fakes } = makeContext("S5", {
    scripts: s5Scripts({ waitRecovered: [{ recovered: false }] }),
  });
  await expectCode(getScenarioDriver("S5").run(context), "recovery_unproven");
  assert.equal(callRows(fakes, "TunnelController", "stopOwned").length, 1);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 2);
});

test("S5 retries recovery in cleanup after a recovery-adapter exception but writes no row", async () => {
  const { context, fakes } = makeContext("S5", {
    scripts: s5Scripts({
      waitRecovered: [
        { throwCode: "adapter_failed" },
        { recovered: true },
      ],
    }),
  });
  await expectCode(getScenarioDriver("S5").run(context), "adapter_failed");
  assert.equal(callRows(fakes, "TunnelController", "waitRecovered").length, 2);
  assert.equal(callRows(fakes, "TunnelController", "stopOwned").length, 1);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S5 waits for recovery and tears down after an interruption-adapter exception", async () => {
  const { context, fakes } = makeContext("S5", {
    scripts: s5Scripts({
      interrupt: { throwCode: "adapter_failed" },
    }),
  });
  await expectCode(getScenarioDriver("S5").run(context), "adapter_failed");
  assert.equal(callRows(fakes, "TunnelController", "waitRecovered").length, 1);
  assert.equal(callRows(fakes, "TunnelController", "stopOwned").length, 1);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S5 uses only injected virtual time and never calls provider adapters", async () => {
  const { context, fakes } = makeContext("S5", {
    scripts: s5Scripts({ clockValues: [10, 11] }),
  });
  await getScenarioDriver("S5").run(context);
  assert.equal(callRows(fakes, "Clock", "monotonic").length, 2);
  assert.equal(callRows(fakes, "ProviderLedger", "reserve").length, 0);
  assert.equal(callRows(fakes, "PlayerClient", "submit").length, 0);
});

test("S5 rejects malformed manifest interruption caps before side effects", async () => {
  const manifest = frozenManifest();
  manifest.caps.max_tunnel_interruption_seconds = 0;
  const { context, fakes } = makeContext("S5", { manifest });
  await expectCode(getScenarioDriver("S5").run(context), "scenario_registry_invalid");
  assert.equal(callRows(fakes, "TunnelController", "start").length, 0);
  assert.equal(callRows(fakes, "HostController", "start").length, 0);
});

test("S6 happy path records one uncertain submission and a changed server identity", async () => {
  const { context, fakes } = makeContext("S6", {
    scripts: s6Scripts(),
  });
  const [row] = await getScenarioDriver("S6").run(context);
  assert.equal(row.party_shape, "4pc");
  assert.deepEqual(row.assertions.map((item) => item.id), [
    "S6-uncertain-action-not-replayed",
    "S6-instance-identity-changed",
    "S6-stale-client-identity-refused",
  ]);
  assert.ok(row.assertions.every((item) => item.verdict === "ok"));
  assert.equal(row.failure_injection.submission_attempt_count, 1);
  assert.equal(row.failure_injection.owned_restart_attempts, 1);
  assert.equal(row.failure_injection.committed_before_ack_loss, true);
  assert.equal(row.failure_injection.instance_identity_changed, true);
  assert.equal(isScenarioResult(row), true);
  assert.equal(callRows(fakes, "HostController", "cutAckNextSubmission").length, 1);
  assert.equal(callRows(fakes, "HostController", "restartOwnedServer").length, 1);
  assert.equal(callRows(fakes, "PlayerClient", "submit").length, 1);
  assert.equal(callRows(fakes, "ProviderLedger", "reserve").length, 0);
});

test("S6 reports automatic resubmission as a failed assertion instead of hiding it", async () => {
  const { context } = makeContext("S6", {
    scripts: s6Scripts({
      attemptCount: 2,
      requestCount: 2,
      receiptCount: 2,
      appliedCount: 2,
      mutationCount: 2,
      duplicateCount: 1,
    }),
  });
  const [row] = await getScenarioDriver("S6").run(context);
  assert.deepEqual(row.assertions.map((item) => item.verdict), [
    "fail",
    "ok",
    "ok",
  ]);
  assert.equal(row.failure_injection.submission_attempt_count, 2);
});

test("S6 reports an unchanged instance identity after restart", async () => {
  const { context } = makeContext("S6", {
    scripts: s6Scripts({ afterInstanceId: "fake-instance-before" }),
  });
  const [row] = await getScenarioDriver("S6").run(context);
  assert.deepEqual(row.assertions.map((item) => item.verdict), [
    "ok",
    "fail",
    "ok",
  ]);
  assert.equal(row.failure_injection.instance_identity_changed, false);
});

test("S6 reports an accepted stale session as a failed stale-identity assertion", async () => {
  const { context } = makeContext("S6", {
    scripts: s6Scripts({
      staleSession: {
        accepted: true,
        refused: false,
        reauth_required: false,
        forces_reload: false,
      },
    }),
  });
  const [row] = await getScenarioDriver("S6").run(context);
  assert.deepEqual(row.assertions.map((item) => item.verdict), [
    "ok",
    "ok",
    "fail",
  ]);
  assert.equal(
    row.failure_injection.stale_session_refused_or_reauth_required,
    false,
  );
});

test("S6 reports an accepted stale asset as a failed stale-identity assertion", async () => {
  const { context } = makeContext("S6", {
    scripts: s6Scripts({
      staleAsset: {
        accepted: true,
        refused: false,
        reauth_required: false,
        forces_reload: false,
      },
    }),
  });
  const [row] = await getScenarioDriver("S6").run(context);
  assert.equal(row.assertions[2].verdict, "fail");
  assert.equal(
    row.failure_injection.stale_asset_refused_or_reload_required,
    false,
  );
});

test("S6 rejects an uncertain submit without committed acknowledgement loss and cleans up", async () => {
  const { context, fakes } = makeContext("S6", {
    scripts: s6Scripts({ committed: false }),
  });
  await expectCode(getScenarioDriver("S6").run(context), "adapter_failed");
  assert.equal(callRows(fakes, "HostController", "restartOwnedServer").length, 0);
  assert.equal(callRows(fakes, "PlayerClient", "submit").length, 1);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 1);
});

test("S6 performs stale probes with private prior identity but emits only booleans", async () => {
  const { context, fakes } = makeContext("S6", {
    scripts: s6Scripts(),
  });
  const [row] = await getScenarioDriver("S6").run(context);
  const serialized = JSON.stringify(row);
  for (const privateValue of [
    PRIVATE_EPOCH,
    PRIVATE_BUILD,
    PRIVATE_ASSET,
    "raw-request-marker",
  ]) {
    assert.equal(serialized.includes(privateValue), false);
  }
  const staleSessionArgs = callRows(fakes, "PlayerClient", "attemptStaleSession")[0]
    .args[0];
  assert.equal(staleSessionArgs.priorIdentity.client_build_id, PRIVATE_BUILD);
  assert.equal(callRows(fakes, "PlayerClient", "attemptStaleAsset").length, 1);
});

test("S5 result rows omit raw process, argv, session, and request markers", async () => {
  const { context } = makeContext("S5", {
    scripts: s5Scripts(),
  });
  const [row] = await getScenarioDriver("S5").run(context);
  const serialized = JSON.stringify(row);
  for (const privateValue of [
    PRIVATE_PID,
    PRIVATE_ARGV,
    PRIVATE_EPOCH,
    PRIVATE_BUILD,
    PRIVATE_ASSET,
    ACCEPTED_REQUEST_ID,
    PENDING_REQUEST_ID,
  ]) {
    assert.equal(serialized.includes(privateValue), false);
  }
  assert.match(
    row.failure_injection.interruption.pid_identity_hash,
    /^[a-f0-9]{64}$/,
  );
});

test("S5 and S6 results are deterministic for the same injected observations", async () => {
  for (const [scenario, scripts] of [
    ["S5", () => s5Scripts()],
    ["S6", () => s6Scripts()],
  ]) {
    const first = makeContext(scenario, { scripts: scripts() });
    const second = makeContext(scenario, { scripts: scripts() });
    assert.deepEqual(
      await getScenarioDriver(scenario).run(first.context),
      await getScenarioDriver(scenario).run(second.context),
    );
  }
});

test("S5 and S6 fail closed when required adapter methods throw", async () => {
  const s5 = makeContext("S5", {
    scripts: s5Scripts(),
    failures: { TunnelController: { companionStatus: "adapter_failed" } },
  });
  await expectCode(getScenarioDriver("S5").run(s5.context), "adapter_failed");
  assert.equal(callRows(s5.fakes, "TunnelController", "stopOwned").length, 1);

  const s6 = makeContext("S6", {
    scripts: s6Scripts(),
    failures: { HostController: { cutAckNextSubmission: "adapter_failed" } },
  });
  await expectCode(getScenarioDriver("S6").run(s6.context), "adapter_failed");
  assert.equal(callRows(s6.fakes, "HostController", "stopOwned").length, 1);
});

function paritySnapshot(options = {}) {
  return {
    canonical_state_digests: options.digests ?? {
      party: "a".repeat(64),
      encounter: "b".repeat(64),
    },
    receipts: options.receipts ?? [],
    instance_id: options.instanceId ?? "instance-before",
    session_epoch: options.sessionEpoch ?? PRIVATE_EPOCH,
    client_build_id: options.clientBuildId ?? PRIVATE_BUILD,
    asset_identity: options.assetIdentity ?? PRIVATE_ASSET,
    event_cursor: options.eventCursor ?? 12,
    active_pc: options.activePc ?? "pc-hash-before",
    active_pc_revision: options.activePcRevision ?? 4,
    combat_state_digest: options.combatDigest ?? "combat-before",
    busy_state: options.busyState ?? true,
    healthy: true,
    pending_request_ids: options.pendingRequestIds ?? [],
  };
}

function parityReceipt(requestId, options = {}) {
  return {
    request_id: requestId,
    request_count: options.requestCount ?? 1,
    receipt_count: options.receiptCount ?? 1,
    applied_count: options.appliedCount ?? 1,
    mutation_count: options.mutationCount ?? 1,
    duplicate_count: options.duplicateCount ?? 0,
  };
}

function parityReconnect(snapshot, options = {}) {
  return {
    connected: options.connected ?? true,
    event_cursor: options.eventCursor ?? snapshot.event_cursor,
    canonical_state_digests: options.digests ??
      snapshot.canonical_state_digests,
    active_pc: options.activePc ?? snapshot.active_pc,
    active_pc_revision:
      options.activePcRevision ?? snapshot.active_pc_revision,
    combat_state_digest:
      options.combatDigest ?? snapshot.combat_state_digest,
    busy_state: options.busyState ?? snapshot.busy_state,
  };
}

function s5ParityFixture(name, options = {}) {
  const acceptedId = "raw-request-marker";
  const pendingId = "raw-pending-marker";
  const before = paritySnapshot({
    receipts: [parityReceipt(acceptedId)],
    pendingRequestIds: [pendingId],
  });
  const after = options.after ?? clone(before);
  const interruption = {
    start: options.start ?? 10,
    end: options.end ?? 12,
    seconds: options.seconds ?? 2,
    effective_cap_seconds: options.effectiveCap ?? 60,
    pid_identity_hash: options.pidHash === undefined
      ? "c".repeat(64)
      : options.pidHash,
    target_checks: options.targetChecks ?? [1, 2, 3].map((observation) => ({
      observation,
      matching_candidates: 1,
      result: "target_verified",
      identity_hash: "c".repeat(64),
    })),
    signal_attempted: options.signalSent ?? true,
    signal_sent: options.signalSent ?? true,
    accepted_request_id: acceptedId,
    pending_request_id: pendingId,
    reconnect: options.reconnect ?? parityReconnect(after),
  };
  return {
    name,
    scenario: "S5",
    manifest_cap: options.manifestCap ?? 60,
    before,
    after,
    interruption,
  };
}

function s6ParityFixture(name, options = {}) {
  const requestId = "raw-request-marker";
  const before = paritySnapshot();
  const after = paritySnapshot({
    digests: {
      party: "d".repeat(64),
      encounter: "b".repeat(64),
    },
    instanceId: options.instanceId ?? "instance-after",
    sessionEpoch: options.sessionEpoch ?? "raw-next-epoch-marker",
    eventCursor: 13,
    activePc: "pc-hash-after",
    activePcRevision: 5,
    combatDigest: "combat-after",
    busyState: false,
    receipts: [parityReceipt(requestId, options.receipt)],
  });
  const staleSession = options.staleSession ?? {
    accepted: false,
    refused: true,
    reauth_required: false,
    forces_reload: false,
  };
  const staleAsset = options.staleAsset ?? {
    accepted: false,
    refused: true,
    reauth_required: false,
    forces_reload: false,
  };
  return {
    name,
    scenario: "S6",
    before,
    after,
    probes: {
      request_id: requestId,
      submission: {
        request_id: requestId,
        attempt_count: options.attemptCount ?? 1,
        admitted: true,
        committed: true,
        acknowledgement_lost: true,
      },
      reconnect: options.reconnect ?? parityReconnect(after),
      stale_session: staleSession,
      stale_asset: staleAsset,
      owned_restart_attempts: 1,
    },
  };
}

function parityFixtures() {
  const s5ReplayAfter = paritySnapshot({
    receipts: [parityReceipt(ACCEPTED_REQUEST_ID, {
      requestCount: 2,
      receiptCount: 2,
      appliedCount: 2,
      mutationCount: 2,
      duplicateCount: 1,
    })],
    pendingRequestIds: [PENDING_REQUEST_ID],
  });
  const s6Replay = {
    attemptCount: 2,
    receipt: {
      requestCount: 2,
      receiptCount: 2,
      appliedCount: 2,
      mutationCount: 2,
      duplicateCount: 1,
    },
  };
  return [
    s5ParityFixture("s5-all-ok"),
    s5ParityFixture("s5-authoritative-cursor-fails", {
      reconnect: parityReconnect(paritySnapshot(), { eventCursor: 99 }),
    }),
    s5ParityFixture("s5-accepted-action-replay-fails", {
      after: s5ReplayAfter,
      reconnect: parityReconnect(s5ReplayAfter),
    }),
    s5ParityFixture("s5-interruption-over-manifest-cap", {
      manifestCap: 5,
      effectiveCap: 5,
      end: 16,
      seconds: 6,
    }),
    s5ParityFixture("s5-sixty-second-ceiling", {
      manifestCap: 90,
      effectiveCap: 60,
      end: 70.5,
      seconds: 60.5,
    }),
    s5ParityFixture("s5-target-ownership-mismatch", {
      start: null,
      end: null,
      seconds: null,
      effectiveCap: 60,
      pidHash: null,
      signalSent: false,
      targetChecks: [{
        observation: 1,
        matching_candidates: 0,
        result: "target_unproven",
        identity_hash: null,
      }],
    }),
    s6ParityFixture("s6-all-ok-no-auto-resubmit"),
    s6ParityFixture("s6-uncertain-action-replay-fails", s6Replay),
    s6ParityFixture("s6-instance-identity-unchanged", {
      instanceId: "instance-before",
    }),
    s6ParityFixture("s6-stale-session-accepted", {
      staleSession: {
        accepted: true,
        refused: false,
        reauth_required: false,
        forces_reload: false,
      },
    }),
    s6ParityFixture("s6-stale-asset-accepted", {
      staleAsset: {
        accepted: true,
        refused: false,
        reauth_required: false,
        forces_reload: false,
      },
    }),
  ];
}

function parityEnvironment() {
  const env = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
  };
  for (const key of ["HOME", "TMPDIR"]) {
    if (process.env[key] !== undefined) env[key] = process.env[key];
  }
  return env;
}

function testPythonPath() {
  const pythonPath = process.env.N4_GATE_TEST_PYTHON;
  assert.ok(
    typeof pythonPath === "string" && isAbsolute(pythonPath),
    "N4_GATE_TEST_PYTHON must be an absolute repository-venv Python path.",
  );
  return pythonPath;
}

test("Python evaluator parity covers S5/S6 success, individual failures, cap, and identity cases", () => {
  const fixturePath = join(SCRATCH_ROOT, "evaluator-fixtures.json");
  const fixtures = parityFixtures();
  writeFileSync(
    fixturePath,
    `${JSON.stringify(fixtures, null, 2)}\n`,
    { flag: "wx", mode: 0o600 },
  );
  const sameFixtures = JSON.parse(readFileSync(fixturePath, "ascii"));
  const jsResults = sameFixtures.map((fixture) => {
    if (fixture.scenario === "S5") {
      const evaluation = evaluateS5(
        fixture.before,
        fixture.after,
        fixture.interruption,
        fixture.manifest_cap,
      );
      return {
        name: fixture.name,
        assertions: evaluation.assertions,
        reasons: evaluation.reasons,
        failure_injection: evaluation.failure_injection,
      };
    }
    const evaluation = evaluateS6(
      fixture.before,
      fixture.after,
      fixture.probes,
    );
    return {
      name: fixture.name,
      assertions: evaluation.assertions,
      reasons: evaluation.reasons,
      failure_injection: evaluation.failure_injection,
    };
  });
  const result = spawnSync(
    testPythonPath(),
    [PARITY_HELPER_PATH, fixturePath],
    {
      cwd: REPOSITORY_ROOT,
      env: parityEnvironment(),
      encoding: "utf8",
      timeout: 30_000,
      maxBuffer: 65_536,
    },
  );
  assert.equal(result.error, undefined, result.error?.message ?? "");
  assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
  assert.deepEqual(jsResults, JSON.parse(result.stdout));
});

function externalProof() {
  return {
    client_egress_sha256: "1".repeat(64),
    host_egress_sha256: "2".repeat(64),
    host_lan_cidrs: ["192.168.1.0/24"],
    client_routes_avoid_host_lan: true,
    route_evidence_sha256: "3".repeat(64),
    operator_attests_different_network: true,
    client_target_hostname: "neq-n4.example.org",
    request_scheme: "https",
    observed_at_utc: "2026-12-06T12:15:00Z",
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

function syntheticResult(manifest, cell, scenarioId, partyShape) {
  const [os, browser] = CLIENT_IDENTITY[cell.client];
  const scenario = manifest.scenarios.find(({ id }) => id === scenarioId);
  const result = {
    cell: `${cell.host}__${cell.client}`,
    scenario: scenarioId,
    party_shape: partyShape,
    seed_identity: {
      fixture_id: manifest.seed_identity.fixture_id,
      sha256: FIXTURE_SHA,
    },
    client: {
      os,
      os_version: "synthetic-os",
      browser,
      browser_version: "1.0.0",
    },
    external_network_proof: externalProof(),
    assertions: scenario.assertion_ids.map((id) => ({
      id,
      expected: "synthetic expected outcome",
      observed: "synthetic expected outcome",
      verdict: "ok",
    })),
  };
  if (scenarioId === "S5") {
    result.failure_injection = {
      schema: "n4-failure-injection.v1",
      scenario_id: "S5",
      interruption: {
        start: 10,
        end: 11,
        seconds: 1,
        effective_cap_seconds: 60,
        pid_identity_hash: "7".repeat(64),
        target_checks: [],
        signal_sent: true,
      },
    };
  } else if (scenarioId === "S6") {
    result.failure_injection = {
      schema: "n4-failure-injection.v1",
      scenario_id: "S6",
      submission_attempt_count: 1,
      ack_lost_after_admission: true,
      committed_before_ack_loss: true,
      owned_restart_attempts: 1,
      instance_identity_changed: true,
      session_epoch_changed: true,
      stale_session_refused_or_reauth_required: true,
      stale_asset_refused_or_reload_required: true,
    };
  }
  return result;
}

function preflightReport(digest) {
  const runId = "n4-20261206T120000Z-s5-s6-tests";
  return {
    run_id: runId,
    manifest_sha256: digest,
    booking_digest: digest,
    preflight_digest: digest,
    source_identity: {
      git_sha: "a".repeat(40),
      git_worktree_state: "clean",
      git_worktree_clean: true,
    },
    provider_attempts: 0,
    tunnel_creations: 0,
    network_contacts: 0,
    checks: [
      {
        id: "run-id-format",
        expected: "n4-<utc yyyymmddThhmmssZ>-<slug>",
        observed: runId,
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "manifest-digest-binding",
        expected: "raw-byte SHA-256 matches booking and preflight digests",
        observed: { booking_matches: true, preflight_matches: true },
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "manifest-freeze-readiness",
        expected: "freeze-ready",
        observed: "freeze-ready",
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
      {
        id: "evidence-directory",
        expected: "contained and empty before report write",
        observed: "contained-and-empty",
        verdict: "READY_FOR_PRIMARY_REVIEW",
      },
    ],
    verdict: "READY_FOR_PRIMARY_REVIEW",
  };
}

function runRecord(digest) {
  return {
    run_id: RUN_ID,
    source_sha: "a".repeat(40),
    clean_tree: true,
    manifest_sha256: digest,
    booking_digest: digest,
    preflight_digest: digest,
    started_utc: "2026-12-06T12:00:00Z",
    ended_utc: "2026-12-06T12:30:00Z",
    host_lanes: ["macos-arm64", "linux-arm64"],
    tunnel_creations: {
      "macos-arm64": 1,
      "linux-arm64": 1,
    },
  };
}

function teardownRecord() {
  return {
    owned_processes_stopped: true,
    port_8360_free: true,
    port_8370_free: true,
    public_url_unreachable: true,
    public_url_unreachable_proof_sha256: "6".repeat(64),
    port_8357_touched: false,
    gate_identity_revoked_or_deleted: true,
    redacted_evidence_retained: true,
  };
}

function invokeCollector(bundleRoot, manifestPath, digest) {
  const environment = parityEnvironment();
  return spawnSync(
    testPythonPath(),
    [
      "-m",
      "scripts.n4_gate.collector",
      "verify",
      bundleRoot,
      "--manifest",
      manifestPath,
      "--booking-digest",
      digest,
      "--preflight-digest",
      digest,
    ],
    {
      cwd: REPOSITORY_ROOT,
      env: environment,
      encoding: "utf8",
      timeout: 30_000,
      maxBuffer: 65_536,
    },
  );
}

test("S5/S6 driver rows pass through the real collector in a complete bundle", async () => {
  const manifest = frozenManifest();
  const selectedCell = manifest.matrix.cells.find((cell) =>
    cell.host === "macos-arm64" &&
    cell.client === "windows-chrome" &&
    cell.scenarios.includes("S5") &&
    cell.scenarios.includes("S6")
  );
  assert.ok(selectedCell);
  const bundleRoot = join(SCRATCH_ROOT, "collector-bundle");
  mkdirSync(bundleRoot);
  const manifestBytes = Buffer.from(
    `${JSON.stringify(manifest, null, 2)}\n`,
    "ascii",
  );
  const manifestPath = join(SCRATCH_ROOT, "frozen-manifest.json");
  writeFileSync(manifestPath, manifestBytes, { flag: "wx" });
  const digest = hash(manifestBytes);
  const sink = createEvidenceSink({
    root: bundleRoot,
    pythonPath: testPythonPath(),
  });
  sink.writePreflight(preflightReport(digest));
  sink.writeRun(runRecord(digest));
  sink.writeProviderLedger([]);

  const actualRows = new Set();
  for (const scenario of ["S5", "S6"]) {
    const scripts = scenario === "S5" ? s5Scripts() : s6Scripts();
    const { context } = makeContext(scenario, {
      manifest,
      cell: selectedCell,
      scripts,
    });
    context.adapters = { ...context.adapters, EvidenceSink: sink };
    const rows = await runAndWrite(context);
    for (const row of rows) {
      assert.ok(row.assertions.every((assertion) => assertion.verdict === "ok"));
      actualRows.add(`${scenario}/${row.party_shape}`);
    }
  }

  let rowCount = 0;
  for (const cell of manifest.matrix.cells) {
    for (const coverage of assertScenarioCoverage(manifest, cell)) {
      const key = `${coverage.scenario}/${coverage.partyShape}`;
      if (cell === selectedCell && actualRows.has(key)) {
        rowCount += 1;
        continue;
      }
      sink.writeResult(
        {
          host: cell.host,
          client: cell.client,
          scenario: coverage.scenario,
          partyShape: coverage.partyShape,
        },
        syntheticResult(
          manifest,
          cell,
          coverage.scenario,
          coverage.partyShape,
        ),
      );
      rowCount += 1;
    }
  }
  assert.ok(actualRows.has("S5/4pc"));
  assert.ok(actualRows.has("S6/4pc"));
  sink.writeTeardown(teardownRecord());
  sink.seal();
  const result = invokeCollector(bundleRoot, manifestPath, digest);
  assert.equal(result.error, undefined, result.error?.message ?? "");
  assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
  assert.match(result.stdout, /^READY_FOR_PRIMARY_REVIEW\n/);
  assert.ok(rowCount > 0);
});
