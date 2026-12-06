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
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  isCanonicalSnapshot,
  isCredentialHandle,
  isProviderCallReceipt,
  isScenarioResult,
  isSubmissionReceipt,
  N4RunError,
} from "../contracts.mjs";
import { createEvidenceSink } from "../evidence-sink.mjs";
import { createFakes } from "../fakes.mjs";
import {
  canonicalSnapshotEqual,
  getScenarioContext,
  resultSetFor,
  runAndWrite,
} from "./common.mjs";
import {
  getScenarioDriver,
  SCENARIO_DRIVERS,
} from "./index.mjs";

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
const HOST_ONLY_INVENTORY_PATH = join(
  REPOSITORY_ROOT,
  "web",
  "frontend",
  "e2e",
  "n4-run",
  "host_only_inventory.py",
);
const SCRATCH_PARENT = join(REPOSITORY_ROOT, "tmp");
mkdirSync(SCRATCH_PARENT, { recursive: true });
const SCRATCH_ROOT = mkdtempSync(join(SCRATCH_PARENT, "n4-s1-s4-"));
const RUN_ID = "n4-20261206T120000Z-driver-tests";
const FIXTURE_SHA = "3".repeat(64);
const RESERVED_HOSTNAME = "neq-n4.example.org";

test.after(() => {
  rmSync(SCRATCH_ROOT, { recursive: true, force: true });
});

function clone(value) {
  return structuredClone(value);
}

function collectStringValues(value) {
  if (typeof value === "string") return [value];
  if (Array.isArray(value)) return value.flatMap(collectStringValues);
  if (value !== null && typeof value === "object") {
    return Object.values(value).flatMap(collectStringValues);
  }
  return [];
}

function hash(value) {
  return createHash("sha256").update(value).digest("hex");
}

function frozenManifest() {
  const manifest = JSON.parse(readFileSync(DRAFT_PATH, "ascii"));
  manifest.description = "Synthetic provider-free S1-S4 driver test manifest.";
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
  const context = {
    runId: RUN_ID,
    scenario,
    manifest,
    cell,
    fixture: {
      fixture_id: manifest.seed_identity.fixture_id,
      sha256: FIXTURE_SHA,
    },
    adapters: fakes.adapters,
    ...(options.hostOnlyOperations === undefined
      ? {}
      : { hostOnlyOperations: options.hostOnlyOperations }),
  };
  return { context, fakes, manifest, cell };
}

async function expectCode(promise, code) {
  await assert.rejects(promise, (error) => {
    assert.ok(error instanceof N4RunError);
    assert.equal(error.code, code);
    return true;
  });
}

function eventReceipt(index, revision = index + 1) {
  return {
    receipt_sha256: (index + 1).toString(16).repeat(64),
    event_cursor: index,
    revision,
  };
}

function makeSnapshot(options = {}) {
  const rosterCount = options.rosterCount ?? 1;
  const characterHashes = Object.fromEntries(
    Array.from({ length: rosterCount }, (_, index) => [
      `character-${index + 1}`,
      (index + 2).toString(16).repeat(64),
    ]),
  );
  const receiptCount = options.receiptCount ?? 0;
  return {
    party_sha256: options.partySha ?? "1".repeat(64),
    character_sha256s: options.characterHashes ?? characterHashes,
    encounter_sha256s: options.encounterHashes ?? {},
    receipts: options.receipts ??
      Array.from({ length: receiptCount }, (_, index) =>
        eventReceipt(index, index + 2)
      ),
    revisions: {
      active_character_revision: options.activeRevision ?? receiptCount + 1,
      party_revision: options.partyRevision ?? 1,
      encounter_revision: options.encounterRevision ?? 0,
    },
    instance_id: options.instanceId ?? "fake-instance-1",
    session_epoch_hash: options.sessionEpoch ?? "8".repeat(64),
    active_character_hash: options.activeCharacterHash ?? "9".repeat(64),
    processing_state: options.processingState ?? "idle",
    event_order_hash: options.eventOrderHash ??
      (String.fromCharCode(97 + Math.min(receiptCount, 20))).repeat(64),
    mutation_count: options.mutationCount ?? 0,
    roster_count: rosterCount,
  };
}

function actionReceipt(options = {}) {
  return {
    accepted: options.accepted ?? true,
    applied: options.applied ?? true,
    duplicate: options.duplicate ?? false,
    busy: options.busy ?? false,
    revision_after: options.revision ?? 2,
    mutation_count_after: options.mutationCount ?? 1,
    ...(options.costCents === undefined
      ? {}
      : { cost_cents: options.costCents }),
  };
}

function s7Scripts() {
  const before = makeSnapshot({
    rosterCount: 4,
    activeRevision: 1,
    mutationCount: 0,
    eventOrderHash: "a".repeat(64),
  });
  const after = makeSnapshot({
    partySha: "b".repeat(64),
    characterHashes: { "character-1": "c".repeat(64) },
    receipts: [eventReceipt(1, 2)],
    rosterCount: 4,
    activeRevision: 2,
    mutationCount: 1,
    eventOrderHash: "d".repeat(64),
  });
  return {
    HostController: {
      snapshot: [before, before, after, after],
      submitHostAction: actionReceipt({ revision: 2, mutationCount: 1 }),
    },
    PlayerClient: {
      snapshot: [
        { throwCode: "access_denied" },
        { throwCode: "access_denied" },
      ],
      submit: [
        { throwCode: "access_denied" },
        { throwCode: "access_denied" },
      ],
    },
  };
}

function s2Scripts(options = {}) {
  const before = makeSnapshot({
    rosterCount: 4,
    activeRevision: 1,
    mutationCount: 0,
    eventOrderHash: "a".repeat(64),
  });
  const exploration = makeSnapshot({
    rosterCount: 4,
    receiptCount: 3,
    activeRevision: 4,
    mutationCount: 3,
    eventOrderHash: "b".repeat(64),
  });
  const combat = makeSnapshot({
    rosterCount: 4,
    receiptCount: 6,
    activeRevision: 7,
    mutationCount: 6,
    encounterHashes: { "encounter-a": "c".repeat(64) },
    encounterRevision: 1,
    eventOrderHash: "c".repeat(64),
    processingState: options.processingState ?? "idle",
  });
  const playerSnapshots = [
    ...Array.from({ length: 4 }, () => clone(exploration)),
    ...Array.from({ length: 4 }, () => clone(combat)),
  ];
  if (options.clientEventMismatch) {
    playerSnapshots[0] = {
      ...playerSnapshots[0],
      event_order_hash: "f".repeat(64),
    };
  }
  const hostReceipts = [
    actionReceipt({ revision: 2, mutationCount: 1 }),
    actionReceipt({
      revision: 5,
      mutationCount: 4,
      applied: options.hostActionApplied ?? true,
    }),
  ];
  const playerReceipts = [
    actionReceipt({ revision: 3, mutationCount: 2, costCents: 1 }),
    actionReceipt({ revision: 4, mutationCount: 3, costCents: 1 }),
    actionReceipt({ revision: 6, mutationCount: 5, costCents: 1 }),
    actionReceipt({ revision: 7, mutationCount: 6, costCents: 1 }),
  ];
  if (options.providerReceipt) playerReceipts[0] = options.providerReceipt;
  return {
    before,
    exploration,
    combat,
    scripts: {
      HostController: {
        snapshot: [
          clone(before),
          clone(exploration),
          clone(combat),
        ],
        submitHostAction: hostReceipts,
      },
      PlayerClient: {
        snapshot: playerSnapshots,
        submit: playerReceipts,
      },
      ...(options.ledger
        ? { ProviderLedger: options.ledger }
        : {}),
    },
  };
}

function s3Scripts(options = {}) {
  const one = makeSnapshot({
    rosterCount: options.rosterMismatch ? 2 : 1,
    instanceId: "one-pc-instance",
  });
  const four = makeSnapshot({
    rosterCount: 4,
    instanceId: "four-pc-instance",
  });
  const clients = [
    clone(one),
    clone(one),
    clone(four),
    clone(four),
    clone(four),
    clone(four),
  ];
  if (options.clientMismatch) {
    clients[0] = {
      ...clients[0],
      party_sha256: "f".repeat(64),
    };
  }
  return {
    one,
    four,
    scripts: {
      HostController: {
        snapshot: [clone(one), clone(four)],
      },
      PlayerClient: {
        snapshot: clients,
      },
    },
  };
}

function makeS4Snapshot(state) {
  return makeSnapshot({
    rosterCount: state.rosterCount,
    partySha: state.partySha,
    characterHashes: state.characterHashes,
    encounterHashes: {},
    activeRevision: state.activeRevision,
    activeCharacterHash: state.activeCharacterHash,
    processingState: state.processingState,
    eventOrderHash: state.events.length === 0
      ? "a".repeat(64)
      : (String.fromCharCode(96 + state.events.length)).repeat(64),
    mutationCount: state.mutationCount,
    receipts: state.events.map((event) => ({ ...event })),
    instanceId: state.instanceId,
  });
}

function s4Scripts(options = {}) {
  let state;
  function resetState(partyShape) {
    const rosterCount = Number.parseInt(partyShape, 10);
    state = {
      rosterCount,
      partySha: (rosterCount + 1).toString(16).repeat(64),
      characterHashes: Object.fromEntries(
        Array.from({ length: rosterCount }, (_, index) => [
          `character-${index + 1}`,
          (index + 2).toString(16).repeat(64),
        ]),
      ),
      activeRevision: 1,
      activeCharacterHash: "9".repeat(64),
      processingState: "idle",
      mutationCount: 0,
      events: [],
      submitCount: 0,
      snapshotCount: 0,
      instanceId: `instance-${partyShape}`,
      releaseBusy: null,
    };
  }
  const pushEvent = () => {
    state.events.push(eventReceipt(
      state.events.length,
      state.activeRevision,
    ));
  };
  const incrementAction = () => {
    state.activeRevision += 1;
    state.mutationCount += 1;
    state.activeCharacterHash =
      (Number.parseInt(state.activeCharacterHash[0], 16) + 1)
        .toString(16).repeat(64);
    pushEvent();
  };
  const receipt = (values = {}) => actionReceipt({
    revision: state.activeRevision,
    mutationCount: state.mutationCount,
    ...values,
  });

  return {
    HostController: {
      prepareIsolatedCopy: ({ partyShape, fixtureId }) => {
        resetState(partyShape);
        return {
          fixtureId,
          seedSha256: FIXTURE_SHA,
        };
      },
      snapshot: () => {
        state.snapshotCount += 1;
        const value = makeS4Snapshot(state);
        if (state.snapshotCount === 7) state.releaseBusy?.();
        return clone(value);
      },
    },
    PlayerClient: {
      snapshot: () => clone(makeS4Snapshot(state)),
      selectPc: () => {
        state.activeRevision += 1;
        state.activeCharacterHash = "a".repeat(64);
        pushEvent();
        return {
          selected: true,
          revision: state.activeRevision,
        };
      },
      submit: ({ action }) => {
        state.submitCount += 1;
        if (state.submitCount === 1) {
          incrementAction();
          return receipt();
        }
        if (state.submitCount === 2) {
          incrementAction();
          return options.repeatMutation
            ? receipt()
            : receipt();
        }
        if (state.submitCount === 3) {
          if (options.repeatMutation) {
            incrementAction();
            return receipt();
          }
          return receipt({ applied: false, duplicate: true });
        }
        if (state.submitCount === 4 || action === "busy-source") {
          state.processingState = options.busyState === false
            ? "idle"
            : "busy";
          return new Promise((resolve) => {
            state.releaseBusy = () => {
              state.processingState = "idle";
              incrementAction();
              resolve(receipt());
            };
          });
        }
        if (state.submitCount === 5 || action === "busy-contender") {
          if (options.busyState === false) {
            incrementAction();
            return receipt();
          }
          return receipt({
            accepted: true,
            applied: false,
            duplicate: false,
            busy: true,
          });
        }
        return actionReceipt();
      },
    },
  };
}

function externalProof() {
  return {
    client_egress_sha256: "1".repeat(64),
    host_egress_sha256: "2".repeat(64),
    host_lan_cidrs: ["10.0.0.0/8"],
    client_routes_avoid_host_lan: true,
    route_evidence_sha256: "3".repeat(64),
    operator_attests_different_network: true,
    client_target_hostname: RESERVED_HOSTNAME,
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

function syntheticResult(manifest, cell, scenario, partyShape) {
  const [os, browser] = {
    "windows-chrome": ["windows", "chrome"],
    "windows-edge": ["windows", "edge"],
    "linux-chrome": ["linux", "chrome"],
    "linux-firefox": ["linux", "firefox"],
    "macos-safari": ["macos", "safari"],
    "macos-chrome": ["macos", "chrome"],
  }[cell.client];
  const scenarioDefinition = manifest.scenarios.find(
    (entry) => entry.id === scenario,
  );
  const result = {
    cell: `${cell.host}__${cell.client}`,
    scenario,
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
    assertions: scenarioDefinition.assertion_ids.map((id) => ({
      id,
      expected: "observed",
      observed: "observed",
      verdict: "ok",
    })),
  };
  if (scenario === "S5") {
    result.failure_injection = {
      schema: "n4-failure-injection.v1",
      scenario_id: "S5",
      interruption: {
        start: 10,
        end: 11,
        seconds: 1,
        effective_cap_seconds: 60,
        pid_identity_hash: "8".repeat(64),
        target_checks: [],
        signal_sent: true,
      },
    };
  } else if (scenario === "S6") {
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

function testPythonPath() {
  const value = process.env.N4_GATE_TEST_PYTHON;
  assert.ok(
    typeof value === "string" && value.length > 0,
    "N4_GATE_TEST_PYTHON must be supplied by scripts.test_n4_run_drivers.",
  );
  return value;
}

function readHostOnlyOperations() {
  const environment = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
  };
  for (const key of ["HOME", "TMPDIR"]) {
    if (process.env[key] !== undefined) environment[key] = process.env[key];
  }
  const result = spawnSync(
    testPythonPath(),
    [HOST_ONLY_INVENTORY_PATH],
    {
      cwd: REPOSITORY_ROOT,
      env: environment,
      encoding: "utf8",
      timeout: 30_000,
      maxBuffer: 65_536,
      shell: false,
    },
  );
  assert.equal(result.error, undefined, result.error?.message ?? "");
  assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
  return JSON.parse(result.stdout);
}

function preflightReport(digest) {
  return {
    run_id: RUN_ID,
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
        observed: RUN_ID,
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
  const python = testPythonPath();
  const env = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
  };
  for (const key of ["HOME", "TMPDIR"]) {
    if (process.env[key] !== undefined) env[key] = process.env[key];
  }
  return spawnSync(
    python,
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
      env,
      encoding: "utf8",
      timeout: 30_000,
      maxBuffer: 65_536,
    },
  );
}

test("driver registry exposes S1-S8 and rejects later scenario ids", () => {
  assert.deepEqual(
    Object.keys(SCENARIO_DRIVERS),
    ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"],
  );
  for (const scenario of Object.keys(SCENARIO_DRIVERS)) {
    assert.equal(typeof getScenarioDriver(scenario).run, "function");
  }
  assert.throws(() => getScenarioDriver("S9"), {
    code: "scenario_driver_missing",
  });
});

test("driver context is bound to approved manifest coverage", () => {
  const { context, manifest, cell } = makeContext("S1");
  assert.equal(getScenarioContext(context, "S1").partyShapes[0], "1pc");
  const blocked = clone(manifest);
  blocked.matrix.cells[0].owner_approved = false;
  assert.throws(() => getScenarioContext({
    ...context,
    manifest: blocked,
    cell: blocked.matrix.cells[0],
  }, "S1"), { code: "scenario_registry_invalid" });
  assert.equal(cell.owner_approved, true);
});

test("driver rejects scenario and fixture identity drift", () => {
  const { context } = makeContext("S1");
  assert.throws(() => getScenarioContext({
    ...context,
    scenario: "S2",
  }, "S1"), { code: "scenario_registry_invalid" });
  assert.throws(() => getScenarioContext({
    ...context,
    fixture: { ...context.fixture, sha256: "not-a-digest" },
  }, "S1"), { code: "scenario_registry_invalid" });
});

test("credential handles are frozen opaque references", () => {
  assert.equal(isCredentialHandle(Object.freeze({
    kind: "credential-handle",
    handle: "opaque-reference",
  })), true);
  assert.equal(isCredentialHandle({
    kind: "credential-handle",
    handle: "opaque-reference",
  }), false);
  assert.equal(isCredentialHandle(Object.freeze({
    kind: "credential-handle",
    handle: "opaque-reference",
    credential: "secret",
  })), false);
});

test("S1 rejects the invalid handle, accepts the valid handle, and writes a redacted row", async () => {
  const { context, fakes } = makeContext("S1");
  const rows = await getScenarioDriver("S1").run(context);
  assert.equal(rows.length, 1);
  assert.ok(rows[0].assertions.every((row) => row.verdict === "ok"));
  assert.equal(isScenarioResult(rows[0]), true);
  assert.equal(rows[0].external_network_proof.client_target_hostname, RESERVED_HOSTNAME);
  assert.equal(JSON.stringify(rows).includes("fake-player-handle"), false);
  const calls = fakes.calls;
  assert.equal(calls.some((call) => call.method === "start"), true);
  assert.equal(calls.some((call) => call.method === "startSharing"), true);
  assert.equal(calls.some((call) => call.method === "issueInvalidAccess"), true);
  assert.equal(calls.some((call) => call.method === "issuePlayerAccess"), true);
});

test("S1 marks a stale client session epoch without exposing its digest", async () => {
  const current = makeSnapshot();
  const { context } = makeContext("S1", {
    scripts: {
      PlayerClient: {
        snapshot: { ...current, session_epoch_hash: "f".repeat(64) },
      },
    },
  });
  const [row] = await getScenarioDriver("S1").run(context);
  assert.equal(row.assertions[2].verdict, "fail");
  assert.equal(JSON.stringify(row.assertions).includes("ffffffff"), false);
});

test("S1 detects a canonical state mutation during login", async () => {
  const before = makeSnapshot();
  const after = {
    ...makeSnapshot(),
    mutation_count: 1,
    party_sha256: "f".repeat(64),
  };
  const { context } = makeContext("S1", {
    scripts: {
      HostController: {
        snapshot: [before, after],
      },
    },
  });
  const [row] = await getScenarioDriver("S1").run(context);
  assert.equal(row.assertions[3].verdict, "fail");
});

test("S1 rejects a non-opaque credential handle and still tears down the host", async () => {
  const { context, fakes } = makeContext("S1", {
    scripts: {
      HostController: {
        issueInvalidAccess: {
          kind: "credential-handle",
          handle: "not-frozen",
        },
      },
    },
  });
  await expectCode(getScenarioDriver("S1").run(context), "adapter_contract_invalid");
  assert.equal(fakes.calls.some((call) => call.method === "stopOwned"), true);
});

test("S1 reports either login status mismatch as a failed assertion", async () => {
  for (const [loginResults, assertionIndex] of [
    [
      [
        { accepted: false, status: 403 },
        { accepted: true, status: 200 },
      ],
      0,
    ],
    [
      [
        { accepted: false, status: 401 },
        { accepted: true, status: 201 },
      ],
      1,
    ],
  ]) {
    const { context } = makeContext("S1", {
      scripts: { PlayerClient: { login: loginResults } },
    });
    const [row] = await getScenarioDriver("S1").run(context);
    assert.equal(row.assertions[assertionIndex].verdict, "fail");
  }
});

test("external lanes refuse localhost, private IP, HTTP, and invalid hostnames", async () => {
  for (const url of [
    "https://localhost/join",
    "https://192.168.1.20/join",
    "https://203.0.113.2/join",
    "https://1.1.1.1/join",
    "http://neq-n4.example.org/join",
    "https://join.example.invalid/join",
  ]) {
    const { context, fakes } = makeContext("S1");
    context.adapters = {
      ...context.adapters,
      ExternalClientHandoff: {
        requestLane: () => ({ client: fakes.adapters.PlayerClient, url }),
      },
    };
    await expectCode(
      getScenarioDriver("S1").run(context),
      "external_lane_unavailable",
    );
  }
});

test("external lane rejects descriptors that add invitation or host data", async () => {
  const { context, fakes } = makeContext("S1");
  context.adapters = {
    ...context.adapters,
    ExternalClientHandoff: {
      requestLane: () => ({
        client: fakes.adapters.PlayerClient,
        url: `https://${RESERVED_HOSTNAME}/join`,
        invitation: "must-not-escape",
      }),
    },
  };
  await expectCode(getScenarioDriver("S1").run(context), "external_lane_unavailable");
});

test("S1 rejects missing external-network proof", async () => {
  const { context } = makeContext("S1", {
    scripts: {
      PlayerClient: {
        exportBundle: { external_network_proof: { client_target_hostname: RESERVED_HOSTNAME } },
      },
    },
  });
  await expectCode(getScenarioDriver("S1").run(context), "adapter_contract_invalid");
});

test("external proof accepts the reserved example hostname only in its proof row", async () => {
  const { context } = makeContext("S1");
  const [row] = await getScenarioDriver("S1").run(context);
  assert.equal(row.external_network_proof.client_target_hostname, RESERVED_HOSTNAME);
  assert.equal(JSON.stringify(row).includes("10.0.0.0"), true);
  assert.equal(
    collectStringValues(row.assertions)
      .filter((leaf) =>
        leaf.split(/[^A-Za-z0-9.-]+/).some((token) => token === RESERVED_HOSTNAME)
      ).length,
    0,
  );
  assert.equal(Object.hasOwn(row, "client_target_hostname"), false);
});

test("S2 completes ordered exploration and combat with four provider receipts", async () => {
  const fixture = s2Scripts();
  const { context, fakes } = makeContext("S2", { scripts: fixture.scripts });
  const [row] = await getScenarioDriver("S2").run(context);
  assert.ok(row.assertions.every((assertion) => assertion.verdict === "ok"));
  const totals = fakes.adapters.ProviderLedger.totals();
  assert.deepEqual(totals, {
    attempts: 4,
    cost_cents: 4,
    unknown_cost_count: 0,
  });
  assert.equal(Object.hasOwn(totals, "unknown_cost_outstanding"), false);
});

test("S2 detects event-order divergence from one client", async () => {
  const fixture = s2Scripts({ clientEventMismatch: true });
  const { context } = makeContext("S2", { scripts: fixture.scripts });
  const [row] = await getScenarioDriver("S2").run(context);
  assert.equal(row.assertions[0].verdict, "fail");
});

test("S2 requires processing to return to idle on every client", async () => {
  const fixture = s2Scripts({ processingState: "busy" });
  const { context } = makeContext("S2", { scripts: fixture.scripts });
  const [row] = await getScenarioDriver("S2").run(context);
  assert.equal(row.assertions[3].verdict, "fail");
});

test("S2 treats an unapplied host action as a failed event-order assertion", async () => {
  const fixture = s2Scripts({ hostActionApplied: false });
  const { context } = makeContext("S2", { scripts: fixture.scripts });
  const [row] = await getScenarioDriver("S2").run(context);
  assert.equal(row.assertions[0].verdict, "fail");
});

test("S2 refuses a provider reservation before player transport", async () => {
  const fixture = s2Scripts({
    ledger: {
      reserve: { granted: false, reason: "cap_attempts" },
    },
  });
  const { context, fakes } = makeContext("S2", { scripts: fixture.scripts });
  await expectCode(getScenarioDriver("S2").run(context), "provider_budget_refused");
  assert.equal(
    fakes.calls.some(
      (call) => call.adapter === "PlayerClient" && call.method === "submit",
    ),
    false,
  );
});

test("S2 charges the full reservation for unknown and malformed provider costs", async () => {
  for (const costCents of ["unknown", "not-priced"]) {
    const fixture = s2Scripts({
      providerReceipt: actionReceipt({
        revision: 3,
        mutationCount: 2,
        costCents,
      }),
    });
    const { context, fakes } = makeContext("S2", { scripts: fixture.scripts });
    await expectCode(getScenarioDriver("S2").run(context), "receipt_invalid");
    const totals = fakes.adapters.ProviderLedger.totals();
    assert.equal(totals.attempts, 1);
    assert.equal(totals.cost_cents, 7);
    assert.equal(totals.unknown_cost_count, 1);
  }
});

test("S2 rejects extra provider receipt fields after recording known cost", async () => {
  const receipt = {
    ...actionReceipt({
      revision: 3,
      mutationCount: 2,
      costCents: 1,
    }),
    requestId: "must-not-be-recorded",
  };
  const fixture = s2Scripts({ providerReceipt: receipt });
  const { context, fakes } = makeContext("S2", { scripts: fixture.scripts });
  await expectCode(getScenarioDriver("S2").run(context), "receipt_invalid");
  assert.equal(fakes.adapters.ProviderLedger.totals().cost_cents, 1);
});

test("S2 fails closed when actual provider cost exceeds its reservation", async () => {
  const fixture = s2Scripts({
    providerReceipt: actionReceipt({
      revision: 3,
      mutationCount: 2,
      costCents: 99,
    }),
  });
  const { context, fakes } = makeContext("S2", { scripts: fixture.scripts });
  await expectCode(getScenarioDriver("S2").run(context), "provider_budget_refused");
  assert.equal(fakes.adapters.ProviderLedger.totals().cost_cents, 99);
});

test("S2 refuses malformed ledger totals before a provider call", async () => {
  const fixture = s2Scripts({
    ledger: {
      totals: { attempts: -1, cost_cents: 0, unknown_cost_count: 0 },
    },
  });
  const { context, fakes } = makeContext("S2", { scripts: fixture.scripts });
  await expectCode(getScenarioDriver("S2").run(context), "provider_ledger_invalid");
  assert.equal(
    fakes.calls.some(
      (call) => call.adapter === "PlayerClient" && call.method === "submit",
    ),
    false,
  );
});

test("S2 records reserved cost as unknown if provider dispatch throws", async () => {
  const fixture = s2Scripts();
  fixture.scripts.PlayerClient.submit = [
    { throwCode: "adapter_failed" },
  ];
  const { context, fakes } = makeContext("S2", { scripts: fixture.scripts });
  await expectCode(getScenarioDriver("S2").run(context), "adapter_failed");
  assert.deepEqual(fakes.adapters.ProviderLedger.totals(), {
    attempts: 1,
    cost_cents: 7,
    unknown_cost_count: 1,
  });
});

test("S3 runs distinct 1-PC and 4-PC sessions with concurrent client projections", async () => {
  const fixture = s3Scripts();
  const { context, fakes } = makeContext("S3", { scripts: fixture.scripts });
  const rows = await getScenarioDriver("S3").run(context);
  assert.deepEqual(rows.map((row) => row.party_shape), ["1pc", "4pc"]);
  assert.ok(rows.every((row) =>
    row.assertions.every((assertion) => assertion.verdict === "ok")
  ));
  assert.equal(fakes.calls.filter((call) => call.method === "start").length, 2);
  assert.equal(fakes.calls.filter((call) => call.method === "stopOwned").length, 2);
  assert.equal(fakes.calls.filter((call) => call.method === "requestLane").length, 6);
  assert.equal(fakes.calls.filter((call) => call.method === "disconnect").length, 6);
});

test("S3 reports roster and cross-client state mismatches as failed evidence", async () => {
  const fixture = s3Scripts({ rosterMismatch: true });
  const { context } = makeContext("S3", { scripts: fixture.scripts });
  const rows = await getScenarioDriver("S3").run(context);
  assert.equal(rows[0].assertions[0].verdict, "fail");
  assert.equal(rows[1].assertions[0].verdict, "ok");
  const mismatchFixture = s3Scripts({ clientMismatch: true });
  const mismatch = makeContext("S3", {
    scripts: mismatchFixture.scripts,
  });
  const mismatchRows = await getScenarioDriver("S3").run(mismatch.context);
  assert.equal(mismatchRows[0].assertions[1].verdict, "fail");
  assert.equal(mismatchRows[0].assertions[2].verdict, "fail");
});

test("S3 rejects a prepared fixture digest mismatch and stops the owned host", async () => {
  const { context, fakes } = makeContext("S3", {
    scripts: {
      HostController: {
        prepareIsolatedCopy: {
          fixtureId: "n4-capture-arena-seed-v1",
          seedSha256: "f".repeat(64),
        },
      },
    },
  });
  await expectCode(getScenarioDriver("S3").run(context), "adapter_contract_invalid");
  assert.equal(fakes.calls.some((call) => call.method === "stopOwned"), true);
});

test("S3 stops the host after client cleanup fails", async () => {
  const fixture = s3Scripts();
  const { context, fakes } = makeContext("S3", {
    scripts: fixture.scripts,
    failures: {
      PlayerClient: { disconnect: "adapter_failed" },
    },
  });
  await expectCode(getScenarioDriver("S3").run(context), "adapter_failed");
  assert.equal(fakes.calls.some((call) => call.method === "stopOwned"), true);
});

test("S4 proves racing PC selection, repeated-input deduplication, and busy refusal", async () => {
  const scripts = s4Scripts();
  const { context, fakes } = makeContext("S4", { scripts });
  const rows = await getScenarioDriver("S4").run(context);
  assert.deepEqual(rows.map((row) => row.party_shape), ["1pc", "4pc"]);
  assert.ok(rows.every((row) =>
    row.assertions.every((assertion) => assertion.verdict === "ok")
  ));
  assert.equal(fakes.calls.filter((call) => call.method === "selectPc").length, 2);
});

test("S4 detects duplicate application and unproven busy refusal", async () => {
  const duplicate = makeContext("S4", {
    scripts: s4Scripts({ repeatMutation: true }),
  });
  const duplicateRows = await getScenarioDriver("S4").run(duplicate.context);
  assert.equal(duplicateRows[0].assertions[0].verdict, "fail");
  assert.equal(duplicateRows[0].assertions[1].verdict, "fail");

  const busy = makeContext("S4", {
    scripts: s4Scripts({ busyState: false }),
  });
  const busyRows = await getScenarioDriver("S4").run(busy.context);
  assert.equal(busyRows[0].assertions[2].verdict, "fail");
});

test("S4 rejects a malformed non-provider action receipt", async () => {
  const scripts = s4Scripts();
  scripts.PlayerClient.submit = [
    actionReceipt({ revision: 3, mutationCount: 1 }),
    { accepted: true, applied: true },
  ];
  const { context } = makeContext("S4", { scripts });
  await expectCode(getScenarioDriver("S4").run(context), "receipt_invalid");
});

test("S4 repeats the exact same opaque request id without placing it in evidence", async () => {
  const scripts = s4Scripts();
  const { context, fakes } = makeContext("S4", { scripts });
  const rows = await getScenarioDriver("S4").run(context);
  const submissions = fakes.calls.filter(
    (call) => call.adapter === "PlayerClient" && call.method === "submit",
  );
  const firstRepeated = submissions[1].args[0].requestId;
  const secondRepeated = submissions[2].args[0].requestId;
  assert.equal(firstRepeated, secondRepeated);
  assert.equal(JSON.stringify(rows).includes(firstRepeated), false);
});

test("result rows are exact and validation binds shapes and fixture identity", async () => {
  const { context } = makeContext("S3");
  const fixture = s3Scripts();
  const { context: scripted } = makeContext("S3", { scripts: fixture.scripts });
  const rows = await getScenarioDriver("S3").run(scripted);
  assert.equal(isScenarioResult(rows[0]), true);
  assert.equal(isScenarioResult({
    ...rows[0],
    target_hostname: RESERVED_HOSTNAME,
  }), false);
  assert.equal(isScenarioResult({
    ...rows[0],
    assertions: [{
      ...rows[0].assertions[0],
      private_ip: "10.0.0.1",
    }],
  }), false);
  assert.equal(resultSetFor(scripted, "S3", ["1pc", "4pc"], rows), rows);
  assert.throws(
    () => resultSetFor(scripted, "S3", ["4pc"], rows),
    { code: "result_schema_invalid" },
  );
  assert.throws(
    () => resultSetFor(
      context,
      "S3",
      ["1pc", "4pc"],
      rows.map((row) => ({
        ...row,
        seed_identity: { ...row.seed_identity, sha256: "f".repeat(64) },
      })),
    ),
    { code: "result_schema_invalid" },
  );
});

test("runAndWrite sends only validated rows to the collector sink", async () => {
  const { context, fakes } = makeContext("S1");
  const sink = fakes.adapters.EvidenceSink;
  const writes = [];
  context.adapters = {
    ...context.adapters,
    EvidenceSink: {
      writePreflight: sink.writePreflight,
      writeResult: (identity, result) => {
        writes.push({ identity, result });
        return { written: true };
      },
      writeProviderLedger: sink.writeProviderLedger,
      writeRun: sink.writeRun,
      writeTeardown: sink.writeTeardown,
      seal: sink.seal,
    },
  };
  const rows = await runAndWrite(context);
  assert.equal(writes.length, 1);
  assert.equal(rows[0], writes[0].result);
  assert.equal(writes[0].identity.scenario, "S1");
  assert.equal(writes[0].identity.partyShape, "1pc");
  const withoutSink = makeContext("S1").context;
  withoutSink.adapters = {
    ...withoutSink.adapters,
    EvidenceSink: undefined,
  };
  await expectCode(runAndWrite(withoutSink), "adapter_contract_invalid");
});

test("non-provider receipts have exactly six fields and provider receipts require cost", () => {
  const base = actionReceipt();
  assert.equal(isSubmissionReceipt(base), true);
  assert.equal(isSubmissionReceipt({ ...base, cost_cents: 1 }), false);
  assert.equal(isProviderCallReceipt({ ...base, cost_cents: 1 }), true);
  assert.equal(isProviderCallReceipt(base), false);
  assert.equal(isProviderCallReceipt({ ...base, cost_cents: "unknown" }), true);
  assert.equal(isProviderCallReceipt({ ...base, cost_cents: -1 }), false);
  assert.equal(isProviderCallReceipt({ ...base, cost_cents: 1, host: "raw-host" }), false);
});

test("canonical snapshots reject unordered receipt cursors", () => {
  const snapshot = makeSnapshot({
    receipts: [eventReceipt(2), eventReceipt(1)],
  });
  assert.equal(isCanonicalSnapshot(snapshot), false);
});

test("canonical snapshot equality compares all agreed state fields", () => {
  const left = makeSnapshot();
  assert.equal(canonicalSnapshotEqual(left, clone(left)), true);
  assert.equal(canonicalSnapshotEqual(left, {
    ...left,
    roster_count: 4,
  }), false);
});

test("fake handoff creates distinct external client adapter handles", () => {
  const fakes = createFakes();
  const first = fakes.adapters.ExternalClientHandoff.requestLane({});
  const second = fakes.adapters.ExternalClientHandoff.requestLane({});
  assert.notEqual(first.client, second.client);
  assert.deepEqual(Object.keys(first).sort(), ["client", "url"]);
  assert.equal(first.url, `https://${RESERVED_HOSTNAME}`);
});

test("fake provider ledger counts unknown cost at its reservation ceiling", () => {
  const fakes = createFakes();
  const decision = fakes.adapters.ProviderLedger.reserve({
    host: "macos-arm64",
    scenario: "S2",
    task: "exploration",
    maxCostCents: 7,
  });
  assert.equal(decision.granted, true);
  const recorded = fakes.adapters.ProviderLedger.record(
    { reservationId: decision.reservationId, maxCostCents: 7 },
    { cost_cents: "unknown" },
  );
  assert.deepEqual(recorded, { recorded: true, chargedCostCents: 7 });
  assert.deepEqual(fakes.adapters.ProviderLedger.totals(), {
    attempts: 1,
    cost_cents: 7,
    unknown_cost_count: 1,
  });
});

test("fake provider ledger refuses the fifth scenario reservation", () => {
  const fakes = createFakes();
  for (let attempt = 0; attempt < 4; attempt += 1) {
    const decision = fakes.adapters.ProviderLedger.reserve({
      host: "macos-arm64",
      scenario: "S2",
      task: `attempt-${attempt}`,
      maxCostCents: 1,
    });
    assert.equal(decision.granted, true);
    fakes.adapters.ProviderLedger.record(
      { reservationId: decision.reservationId, maxCostCents: 1 },
      { cost_cents: 1 },
    );
  }
  assert.deepEqual(
    fakes.adapters.ProviderLedger.reserve({
      host: "macos-arm64",
      scenario: "S2",
      task: "attempt-five",
      maxCostCents: 1,
    }),
    { granted: false, reason: "cap_attempts" },
  );
});

test("S1-S4 and S7-S8 driver rows survive the real collector", async () => {
  const manifest = frozenManifest();
  const selectedCell = manifest.matrix.cells.find(
    (cell) =>
      cell.host === "macos-arm64" &&
      cell.client === "windows-chrome",
  );
  assert.ok(selectedCell);

  const actualRows = new Map();
  const hostOnlyOperations = readHostOnlyOperations();
  for (const scenario of ["S1", "S2", "S3", "S4", "S7", "S8"]) {
    const scripts = scenario === "S2"
      ? s2Scripts().scripts
      : scenario === "S3"
        ? s3Scripts().scripts
        : scenario === "S4"
          ? s4Scripts()
          : scenario === "S7"
            ? s7Scripts()
          : undefined;
    const { context } = makeContext(scenario, {
      manifest,
      cell: selectedCell,
      scripts,
      ...(scenario === "S8" ? { hostOnlyOperations } : {}),
    });
    const rows = await getScenarioDriver(scenario).run(context);
    for (const row of rows) {
      actualRows.set(
        `${selectedCell.host}/${selectedCell.client}/${scenario}/${row.party_shape}`,
        row,
      );
    }
  }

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
  sink.writeProviderLedger(Array.from({ length: 4 }, (_, index) => ({
    host: selectedCell.host,
    scenario: "S2",
    task: `synthetic-provider-call-${index + 1}`,
    attempt: index + 1,
    model: "synthetic-model",
    provider: "synthetic-provider",
    retry_or_fallback: false,
    cost_cents: 1,
  })));

  let rowCount = 0;
  for (const cell of manifest.matrix.cells) {
    for (const scenarioId of cell.scenarios) {
      const scenario = manifest.scenarios.find(
        (entry) => entry.id === scenarioId,
      );
      for (const partyShape of scenario.party_shapes) {
        const key =
          `${cell.host}/${cell.client}/${scenarioId}/${partyShape}`;
        const result = actualRows.get(key) ??
          syntheticResult(manifest, cell, scenarioId, partyShape);
        sink.writeResult(
          {
            host: cell.host,
            client: cell.client,
            scenario: scenarioId,
            partyShape,
          },
          result,
        );
        rowCount += 1;
      }
    }
  }
  assert.ok(rowCount > 0);
  sink.writeTeardown(teardownRecord());
  sink.seal();
  const result = invokeCollector(bundleRoot, manifestPath, digest);
  assert.equal(result.error, undefined, result.error?.message ?? "");
  assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`);
  assert.match(result.stdout, /^READY_FOR_PRIMARY_REVIEW\n/);
  assert.ok(actualRows.has(
    `${selectedCell.host}/${selectedCell.client}/S7/4pc`,
  ));
  assert.ok(actualRows.has(
    `${selectedCell.host}/${selectedCell.client}/S8/1pc`,
  ));
  assert.ok(actualRows.has(
    `${selectedCell.host}/${selectedCell.client}/S8/4pc`,
  ));
});
