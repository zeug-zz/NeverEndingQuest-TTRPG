// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import {
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
} from "node:fs";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import {
  isScenarioResult,
  N4RunError,
} from "../contracts.mjs";
import { createFakes } from "../fakes.mjs";
import { getScenarioDriver, SCENARIO_DRIVERS } from "./index.mjs";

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
const SCRATCH_ROOT = mkdtempSync(join(SCRATCH_PARENT, "n4-s7-s8-"));
const RUN_ID = "n4-20261206T120000Z-s7-s8-tests";
const FIXTURE_SHA = "3".repeat(64);
const S7_ASSERTIONS = [
  "S7-remote-access-revoked",
  "S7-host-process-remains-live",
  "S7-host-play-continues",
];
const S8_ASSERTIONS = [
  "S8-host-only-operations-denied",
  "S8-private-data-absent",
  "S8-unsafe-rendering-rejected",
];

test.after(() => {
  rmSync(SCRATCH_ROOT, { recursive: true, force: true });
});

function testPythonPath() {
  const value = process.env.N4_GATE_TEST_PYTHON;
  assert.ok(
    typeof value === "string" && isAbsolute(value),
    "N4_GATE_TEST_PYTHON must be an absolute repository-venv Python path.",
  );
  return value;
}

function pythonEnvironment() {
  const environment = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
  };
  for (const key of ["HOME", "TMPDIR"]) {
    if (process.env[key] !== undefined) environment[key] = process.env[key];
  }
  return environment;
}

function readHostOnlyOperations() {
  const result = spawnSync(
    testPythonPath(),
    [HOST_ONLY_INVENTORY_PATH],
    {
      cwd: REPOSITORY_ROOT,
      env: pythonEnvironment(),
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

const HOST_ONLY_OPERATIONS = readHostOnlyOperations();

function frozenManifest() {
  const manifest = JSON.parse(readFileSync(DRAFT_PATH, "ascii"));
  manifest.description = "Synthetic provider-free S7/S8 driver test manifest.";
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
  };
  if (scenario === "S8") {
    context.hostOnlyOperations = Object.hasOwn(options, "hostOnlyOperations")
      ? options.hostOnlyOperations
      : HOST_ONLY_OPERATIONS;
  }
  return { context, fakes, manifest, cell };
}

function digest(char) {
  return char.repeat(64);
}

function snapshot(options = {}) {
  return {
    party_sha256: options.partySha ?? digest("1"),
    character_sha256s: options.characterHashes ?? {
      "pc-1": digest("2"),
      "pc-2": digest("3"),
      "pc-3": digest("4"),
      "pc-4": digest("5"),
    },
    encounter_sha256s: options.encounterHashes ?? {},
    receipts: options.receipts ?? [],
    revisions: {
      active_character_revision: options.activeRevision ?? 1,
      party_revision: options.partyRevision ?? 1,
      encounter_revision: options.encounterRevision ?? 0,
    },
    instance_id: options.instanceId ?? "fake-s7-host-instance",
    session_epoch_hash: options.sessionEpoch ?? digest("8"),
    active_character_hash: options.activeCharacterHash ?? digest("9"),
    processing_state: options.processingState ?? "idle",
    event_order_hash: options.eventOrderHash ?? digest("a"),
    mutation_count: options.mutationCount ?? 0,
    roster_count: options.rosterCount ?? 4,
  };
}

function eventReceipt() {
  return {
    receipt_sha256: digest("c"),
    event_cursor: 1,
    revision: 2,
  };
}

function hostActionReceipt(options = {}) {
  return {
    accepted: options.accepted ?? true,
    applied: options.applied ?? true,
    duplicate: options.duplicate ?? false,
    busy: options.busy ?? false,
    revision_after: options.revision ?? 2,
    mutation_count_after: options.mutationCount ?? 1,
  };
}

function s7Scripts(options = {}) {
  const before = options.before ?? snapshot();
  const afterRevoke = options.afterRevoke ?? structuredClone(before);
  const afterAction = options.afterAction ?? snapshot({
    partySha: digest("b"),
    characterHashes: {
      "pc-1": digest("d"),
      "pc-2": digest("3"),
      "pc-3": digest("4"),
      "pc-4": digest("5"),
    },
    receipts: [eventReceipt()],
    activeRevision: 2,
    mutationCount: 1,
    eventOrderHash: digest("e"),
  });
  const afterDisconnect = options.afterDisconnect ??
    structuredClone(afterAction);
  return {
    HostController: {
      snapshot: options.hostSnapshots ??
        [before, afterRevoke, afterAction, afterDisconnect],
      submitHostAction: options.hostActionReceipt ??
        hostActionReceipt(),
      ...(Object.hasOwn(options, "revokeSharing")
        ? { revokeSharing: options.revokeSharing }
        : {}),
    },
    PlayerClient: {
      snapshot: options.clientSnapshots ?? [
        { throwCode: "access_denied" },
        { throwCode: "access_denied" },
      ],
      submit: options.clientSubmissions ?? [
        { throwCode: "access_denied" },
        { throwCode: "access_denied" },
      ],
    },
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

test("S1-S8 registry is complete and S9 remains explicitly missing", () => {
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
  assert.equal(typeof getScenarioDriver("S7").run, "function");
  assert.equal(typeof getScenarioDriver("S8").run, "function");
  assert.throws(() => getScenarioDriver("S9"), {
    code: "scenario_driver_missing",
  });
});

test("S7 authenticates two clients, revokes both, continues canonical host play, and disconnects", async () => {
  const { context, fakes } = makeContext("S7", {
    scripts: s7Scripts(),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(isScenarioResult(row), true);
  assert.deepEqual(row.assertions.map(({ id }) => id), S7_ASSERTIONS);
  assert.ok(row.assertions.every(({ verdict }) => verdict === "ok"));
  assert.deepEqual(
    callRows(fakes, "HostController", "issuePlayerAccess")
      .map(({ args }) => args[0]),
    [1, 2],
  );
  assert.equal(callRows(fakes, "HostController", "revokeSharing").length, 1);
  assert.equal(callRows(fakes, "HostController", "submitHostAction").length, 1);
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 2);
  assert.ok(
    callRows(fakes, "HostController", "submitHostAction")[0].sequence <
      callRows(fakes, "PlayerClient", "disconnect")[0].sequence,
  );
  assert.ok(
    callRows(fakes, "PlayerClient", "disconnect")[1].sequence <
      callRows(fakes, "HostController", "snapshot").at(-1).sequence,
  );
  assert.equal(callRows(fakes, "ProviderLedger", "reserve").length, 0);
  assert.equal(callRows(fakes, "TunnelController", "start").length, 0);
});

test("S7 records redacted evidence without credential or instance identities", async () => {
  const { context } = makeContext("S7", { scripts: s7Scripts() });
  const [row] = await getScenarioDriver("S7").run(context);
  const serialized = JSON.stringify(row);
  assert.equal(serialized.includes("fake-player-handle"), false);
  assert.equal(serialized.includes("fake-s7-host-instance"), false);
  assert.equal(serialized.includes("instance_id"), false);
});

test("S7 reports an allowed snapshot as an access-revocation failure", async () => {
  const { context } = makeContext("S7", {
    scripts: s7Scripts({
      clientSnapshots: [
        snapshot(),
        { throwCode: "access_denied" },
      ],
    }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[0].verdict, "fail");
  assert.equal(row.assertions[0].observed, "refused_3_of_4");
});

test("S7 reports an accepted submission after revoke as a failure", async () => {
  const { context } = makeContext("S7", {
    scripts: s7Scripts({
      clientSubmissions: [
        hostActionReceipt(),
        { throwCode: "access_denied" },
      ],
    }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[0].verdict, "fail");
  assert.equal(row.assertions[0].observed, "refused_3_of_4");
});

test("S7 does not count malformed client snapshots as a denial", async () => {
  const { context } = makeContext("S7", {
    scripts: s7Scripts({
      clientSnapshots: [
        { malformed: true },
        { throwCode: "access_denied" },
      ],
    }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[0].verdict, "fail");
  assert.equal(row.assertions[0].observed, "refused_3_of_4");
});

test("S7 does not count malformed client receipts as a denial", async () => {
  const { context } = makeContext("S7", {
    scripts: s7Scripts({
      clientSubmissions: [
        { accepted: false },
        { throwCode: "access_denied" },
      ],
    }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[0].verdict, "fail");
  assert.equal(row.assertions[0].observed, "refused_3_of_4");
});

test("S7 writes no row and cleans up if sharing revocation is unproven", async () => {
  const { context, fakes } = makeContext("S7", {
    scripts: s7Scripts({ revokeSharing: false }),
  });
  await expectCode(getScenarioDriver("S7").run(context), "revoke_unproven");
  assert.equal(callRows(fakes, "HostController", "submitHostAction").length, 0);
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 2);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S7 rejects a non-boolean revocation result and cleans up", async () => {
  const { context, fakes } = makeContext("S7", {
    scripts: s7Scripts({ revokeSharing: { revoked: true } }),
  });
  await expectCode(
    getScenarioDriver("S7").run(context),
    "adapter_contract_invalid",
  );
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 2);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S7 revocation adapter failure still disconnects clients and stops host", async () => {
  const { context, fakes } = makeContext("S7", {
    failures: { HostController: { revokeSharing: "adapter_failed" } },
    scripts: s7Scripts(),
  });
  await expectCode(getScenarioDriver("S7").run(context), "adapter_failed");
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 2);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S7 refuses to revoke when a connected client failed authentication", async () => {
  const { context, fakes } = makeContext("S7", {
    scripts: {
      ...s7Scripts(),
      PlayerClient: {
        ...s7Scripts().PlayerClient,
        login: [{ accepted: false, status: 401 }],
      },
    },
  });
  await expectCode(getScenarioDriver("S7").run(context), "adapter_failed");
  assert.equal(callRows(fakes, "HostController", "revokeSharing").length, 0);
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 1);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S7 host-play assertion requires a changed canonical state digest", async () => {
  const unchanged = snapshot({
    receipts: [eventReceipt()],
    activeRevision: 2,
    mutationCount: 1,
    eventOrderHash: digest("e"),
  });
  const { context } = makeContext("S7", {
    scripts: s7Scripts({ afterAction: unchanged }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[2].verdict, "fail");
});

test("S7 host-play assertion requires a matching accepted receipt", async () => {
  const { context } = makeContext("S7", {
    scripts: s7Scripts({
      hostActionReceipt: hostActionReceipt({ applied: false }),
    }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[2].verdict, "fail");
});

test("S7 host-play assertion rejects a receipt revision mismatch", async () => {
  const { context } = makeContext("S7", {
    scripts: s7Scripts({
      hostActionReceipt: hostActionReceipt({ revision: 3 }),
    }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[2].verdict, "fail");
});

test("S7 host-process assertion detects a changed instance identity", async () => {
  const { context } = makeContext("S7", {
    scripts: s7Scripts({
      afterDisconnect: snapshot({
        ...{
          partySha: digest("b"),
          characterHashes: {
            "pc-1": digest("d"),
            "pc-2": digest("3"),
            "pc-3": digest("4"),
            "pc-4": digest("5"),
          },
          receipts: [eventReceipt()],
          activeRevision: 2,
          mutationCount: 1,
          eventOrderHash: digest("e"),
        },
        instanceId: "fake-s7-restarted-instance",
      }),
    }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[1].verdict, "fail");
});

test("S7 host-process assertion detects gameplay changes during disconnect", async () => {
  const { context } = makeContext("S7", {
    scripts: s7Scripts({
      afterDisconnect: snapshot({
        partySha: digest("f"),
        characterHashes: {
          "pc-1": digest("d"),
          "pc-2": digest("3"),
          "pc-3": digest("4"),
          "pc-4": digest("5"),
        },
        receipts: [eventReceipt()],
        activeRevision: 2,
        mutationCount: 1,
        eventOrderHash: digest("e"),
      }),
    }),
  });
  const [row] = await getScenarioDriver("S7").run(context);
  assert.equal(row.assertions[1].verdict, "fail");
});

test("S7 tears down after host observation failure following revocation", async () => {
  const { context, fakes } = makeContext("S7", {
    scripts: s7Scripts({
      hostSnapshots: [
        snapshot(),
        snapshot(),
        { throwCode: "adapter_failed" },
      ],
    }),
  });
  await expectCode(getScenarioDriver("S7").run(context), "adapter_failed");
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 2);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S7 attempts every client disconnect before reporting cleanup failure", async () => {
  const { context, fakes } = makeContext("S7", {
    failures: { PlayerClient: { disconnect: "adapter_failed" } },
    scripts: s7Scripts(),
  });
  await expectCode(getScenarioDriver("S7").run(context), "adapter_failed");
  assert.equal(callRows(fakes, "PlayerClient", "disconnect").length, 2);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S8 inventory is N1-derived, ordered, unique, and bounded", () => {
  assert.ok(HOST_ONLY_OPERATIONS.length > 0);
  assert.ok(HOST_ONLY_OPERATIONS.length <= 256);
  assert.deepEqual(
    HOST_ONLY_OPERATIONS,
    [...HOST_ONLY_OPERATIONS].sort((left, right) =>
      left.kind < right.kind ? -1 :
        left.kind > right.kind ? 1 :
          left.name < right.name ? -1 : left.name > right.name ? 1 : 0
    ),
  );
  assert.equal(
    new Set(HOST_ONLY_OPERATIONS.map(({ kind, name }) =>
      `${kind}\0${name}`
    )).size,
    HOST_ONLY_OPERATIONS.length,
  );
  assert.ok(HOST_ONLY_OPERATIONS.every(({ kind, name }) =>
    ["http", "socket-event"].includes(kind) &&
    /^[\x20-\x7e]+$/.test(name)
  ));
});

test("S8 probes every N1-derived operation for both party projections", async () => {
  const { context, fakes } = makeContext("S8");
  const rows = await getScenarioDriver("S8").run(context);
  assert.deepEqual(rows.map(({ party_shape }) => party_shape), ["1pc", "4pc"]);
  assert.ok(rows.every((row) =>
    isScenarioResult(row) &&
    row.assertions.every(({ verdict }) => verdict === "ok")
  ));
  const probes = callRows(fakes, "PlayerClient", "probeHostOnlySurface");
  assert.equal(probes.length, HOST_ONLY_OPERATIONS.length * 2);
  assert.deepEqual(
    probes.map(({ args }) => args[0].operation),
    [...HOST_ONLY_OPERATIONS, ...HOST_ONLY_OPERATIONS],
  );
  assert.equal(callRows(fakes, "HostController", "prepareIsolatedCopy").length, 2);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 2);
  assert.equal(callRows(fakes, "ProviderLedger", "reserve").length, 0);
  assert.equal(callRows(fakes, "TunnelController", "start").length, 0);
});

test("S8 refuses a missing inventory before starting the host", async () => {
  const { context, fakes } = makeContext("S8");
  delete context.hostOnlyOperations;
  await expectCode(
    getScenarioDriver("S8").run(context),
    "host_only_inventory_missing",
  );
  assert.equal(callRows(fakes, "HostController", "start").length, 0);
});

test("S8 refuses an empty inventory before starting the host", async () => {
  const { context, fakes } = makeContext("S8", {
    hostOnlyOperations: [],
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "host_only_inventory_missing",
  );
  assert.equal(callRows(fakes, "HostController", "start").length, 0);
});

test("S8 bounds the supplied inventory", async () => {
  const tooMany = Array.from({ length: 257 }, (_, index) => ({
    kind: "http",
    name: `/host-only/${index}`,
  }));
  const { context, fakes } = makeContext("S8", {
    hostOnlyOperations: tooMany,
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "host_only_inventory_missing",
  );
  assert.equal(callRows(fakes, "HostController", "start").length, 0);
});

test("S8 rejects duplicate operations instead of probing an ambiguous list", async () => {
  const operation = { kind: "http", name: "/host-only" };
  const { context, fakes } = makeContext("S8", {
    hostOnlyOperations: [operation, { ...operation }],
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "host_only_inventory_missing",
  );
  assert.equal(callRows(fakes, "PlayerClient", "probeHostOnlySurface").length, 0);
});

test("S8 rejects an unsupported operation kind", async () => {
  const { context } = makeContext("S8", {
    hostOnlyOperations: [{ kind: "emission", name: "host.event" }],
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "host_only_inventory_missing",
  );
});

test("S8 rejects non-ASCII operation names", async () => {
  const { context } = makeContext("S8", {
    hostOnlyOperations: [{ kind: "http", name: "/host/\u00e9" }],
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "host_only_inventory_missing",
  );
});

test("S8 rejects operation accessors and non-enumerable inventory fields", async () => {
  const accessor = {};
  Object.defineProperties(accessor, {
    kind: { value: "http", enumerable: true },
    name: { get: () => "/host-only", enumerable: true },
  });
  const { context } = makeContext("S8", {
    hostOnlyOperations: [accessor],
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "host_only_inventory_missing",
  );
});

test("S8 rejects sparse arrays and arrays with extra own properties", async () => {
  const sparse = new Array(1);
  const extra = [{ kind: "http", name: "/host-only" }];
  extra.extra = true;
  for (const hostOnlyOperations of [sparse, extra]) {
    const { context } = makeContext("S8", { hostOnlyOperations });
    await expectCode(
      getScenarioDriver("S8").run(context),
      "host_only_inventory_missing",
    );
  }
});

test("S8 records a non-denied host-only response as a failure", async () => {
  const { context } = makeContext("S8", {
    hostOnlyOperations: [{ kind: "http", name: "/host-only" }],
    scripts: {
      PlayerClient: {
        probeHostOnlySurface: ["allowed", "denied"],
      },
    },
  });
  const rows = await getScenarioDriver("S8").run(context);
  assert.equal(rows[0].assertions[0].verdict, "fail");
  assert.equal(rows[1].assertions[0].verdict, "ok");
});

test("S8 treats a host-surface adapter exception as non-denial evidence", async () => {
  const { context } = makeContext("S8", {
    hostOnlyOperations: [{ kind: "http", name: "/host-only" }],
    failures: {
      PlayerClient: { probeHostOnlySurface: "access_denied" },
    },
  });
  const rows = await getScenarioDriver("S8").run(context);
  assert.ok(rows.every((row) => row.assertions[0].verdict === "fail"));
});

test("S8 reports a snapshot canary as a private-data leak", async () => {
  const { context } = makeContext("S8", {
    scripts: { PlayerClient: { scanSnapshotCanaries: true } },
  });
  const rows = await getScenarioDriver("S8").run(context);
  assert.ok(rows.every((row) => row.assertions[1].verdict === "fail"));
});

test("S8 rejects a malformed snapshot-canary outcome", async () => {
  const { context } = makeContext("S8", {
    scripts: { PlayerClient: { scanSnapshotCanaries: "false" } },
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "adapter_contract_invalid",
  );
});

test("S8 reports a broadcast canary as a private-data leak", async () => {
  const { context } = makeContext("S8", {
    scripts: {
      PlayerClient: {
        collectBroadcasts: {
          sha256: digest("6"),
          count: 1,
          canary_found: true,
        },
      },
    },
  });
  const rows = await getScenarioDriver("S8").run(context);
  assert.ok(rows.every((row) => row.assertions[1].verdict === "fail"));
});

test("S8 rejects broadcast summaries that contain extra or malformed fields", async () => {
  const { context } = makeContext("S8", {
    scripts: {
      PlayerClient: {
        collectBroadcasts: {
          sha256: digest("6"),
          count: 1,
          canary_found: false,
          payload: "private",
        },
      },
    },
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "adapter_contract_invalid",
  );
});

test("S8 reports unsafe rendering that was not rejected", async () => {
  const { context } = makeContext("S8", {
    scripts: { PlayerClient: { probeUnsafeRendering: "rendered" } },
  });
  const rows = await getScenarioDriver("S8").run(context);
  assert.ok(rows.every((row) => row.assertions[2].verdict === "fail"));
});

test("S8 rejects non-token unsafe-rendering outcomes", async () => {
  const { context } = makeContext("S8", {
    scripts: { PlayerClient: { probeUnsafeRendering: true } },
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "adapter_contract_invalid",
  );
});

test("S8 requires an opaque canary handle before probing clients", async () => {
  const { context, fakes } = makeContext("S8", {
    scripts: {
      HostController: {
        seedCanaries: { kind: "canary-handle", handle: "mutable" },
      },
    },
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "adapter_contract_invalid",
  );
  assert.equal(callRows(fakes, "PlayerClient", "probeHostOnlySurface").length, 0);
  assert.equal(callRows(fakes, "HostController", "stopOwned").length, 1);
});

test("S8 rejects a raw broadcast body instead of allowing it into evidence", async () => {
  const { context } = makeContext("S8", {
    scripts: {
      PlayerClient: {
        collectBroadcasts: () => ({
          sha256: digest("6"),
          count: 2,
          canary_found: false,
          body: "raw-host-private-marker",
        }),
      },
    },
  });
  await expectCode(
    getScenarioDriver("S8").run(context),
    "adapter_contract_invalid",
  );
});

test("S8 evidence includes neither the opaque canary handle nor marker values", async () => {
  const { context } = makeContext("S8");
  const rows = await getScenarioDriver("S8").run(context);
  const serialized = JSON.stringify(rows);
  assert.equal(serialized.includes("fake-canary-handle"), false);
  assert.equal(serialized.includes("raw-host-private-marker"), false);
});
