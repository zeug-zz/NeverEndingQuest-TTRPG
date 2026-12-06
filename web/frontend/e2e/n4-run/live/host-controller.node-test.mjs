// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import { N4RunError } from "../contracts.mjs";
import { createFakePorts } from "./fake-ports.mjs";
import {
  assertN4SandboxPath,
  createHostController,
} from "./host-controller.mjs";

const ROOT = "/srv/n4-fake-root/project";
const FIXTURE = "n4-capture-arena-seed-v1";
const RUN = "n4-20261207T120000Z-test";

function setup(options = {}) {
  const fake = createFakePorts(options);
  return {
    fake,
    host: createHostController({ ports: fake.ports, repositoryRoot: ROOT }),
  };
}

test("sandbox path guard accepts only the project-local Capture_Arena path", () => {
  assert.equal(
    assertN4SandboxPath(ROOT),
    `${ROOT}/tmp/combat_capture`,
  );
  for (const candidate of [
    "/tmp/combat_capture",
    "tmp/../combat_capture",
    "../tmp/combat_capture",
    "tmp/combat_capture/../../campaign",
    "tmp/installed-campaign",
    "tmp\\combat_capture",
  ]) {
    assert.throws(
      () => assertN4SandboxPath(ROOT, candidate),
      (error) => error instanceof N4RunError &&
        error.code === "evidence_path_invalid",
    );
  }
  assert.throws(
    () => assertN4SandboxPath("/tmp/worktree"),
    { code: "evidence_path_invalid" },
  );
});

test("host preparation, startup, and shutdown pass only fixed safe locations and ports", async () => {
  const { fake, host } = setup();
  const prepared = await host.prepareIsolatedCopy({
    runId: RUN,
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: FIXTURE,
  });
  assert.deepEqual(prepared, {
    fixtureId: FIXTURE,
    seedSha256: "1".repeat(64),
  });
  const prepareCall = fake.calls.find((call) =>
    call.port === "HostPort" && call.method === "prepareIsolatedCopy"
  );
  assert.equal(prepareCall.args[0].sandboxRoot, `${ROOT}/tmp/combat_capture`);
  assert.equal(prepareCall.args[0].hostPort, 8360);
  assert.equal(prepareCall.args[0].playerPort, 8370);
  assert.equal(prepareCall.args[0].openBrowser, false);

  assert.deepEqual(await host.start({
    host: "linux-arm64",
    port: 8360,
    openBrowser: false,
  }), { instanceId: "fake-instance-1" });
  const startCall = fake.calls.find((call) =>
    call.port === "HostPort" && call.method === "spawn"
  );
  assert.equal(startCall.args[0].pythonPath, `${ROOT}/.venv/bin/python`);
  assert.deepEqual(startCall.args[0].env, { NEQ_OPEN_BROWSER: "0" });
  assert.deepEqual(await host.stopOwned(), {
    stopped: true,
    port_8360_free: true,
    port_8370_free: true,
    port_8357_touched: false,
  });
});

test("host refuses unsafe ports, browser launch, and symlink escapes before effects", async () => {
  const { fake, host } = setup({
    overrides: {
      HostPort: {
        inspectPath: ({ path }) => ({
          exists: true,
          isDirectory: true,
          isSymlink: path.endsWith("/tmp"),
          realPath: path.endsWith("/tmp") ? "/srv/n4-fake-root/escape" : path,
        }),
      },
    },
  });
  await assert.rejects(
    host.prepareIsolatedCopy({
      runId: RUN,
      host: "linux-arm64",
      partyShape: "1pc",
      fixtureId: FIXTURE,
    }),
    { code: "evidence_path_invalid" },
  );
  assert.equal(fake.calls.some((call) =>
    call.port === "HostPort" && call.method === "prepareIsolatedCopy"
  ), false);

  const safe = setup();
  await safe.host.prepareIsolatedCopy({
    runId: RUN,
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: FIXTURE,
  });
  for (const request of [
    { host: "linux-arm64", port: 8357, openBrowser: false },
    { host: "linux-arm64", port: 8360, openBrowser: true },
    { host: "other", port: 8360, openBrowser: false },
  ]) {
    await assert.rejects(
      safe.host.start(request),
      { code: "adapter_contract_invalid" },
    );
  }
  assert.equal(safe.fake.calls.some((call) =>
    call.port === "HostPort" && call.method === "spawn"
  ), false);
});

test("host lifecycle calls require ownership and validate port results", async () => {
  const { fake, host } = setup();
  await assert.rejects(host.snapshot(), { code: "adapter_contract_invalid" });
  await host.prepareIsolatedCopy({
    runId: RUN,
    host: "macos-arm64",
    partyShape: "4pc",
    fixtureId: FIXTURE,
  });
  await host.start({ host: "macos-arm64", port: 8360, openBrowser: false });
  const lane = await host.startSharing({ host: "macos-arm64" });
  assert.deepEqual(lane, { laneId: "fake-lane-1" });
  assert.equal(await host.revokeSharing(), true);
  assert.ok(fake.calls.some((call) =>
    call.port === "HostPort" && call.method === "revokeSharing"
  ));

  const unsafe = setup({
    overrides: {
      HostPort: {
        inspectTeardown: () => ({
          port_8360_free: true,
          port_8370_free: true,
          port_8357_touched: true,
        }),
      },
    },
  });
  await assert.rejects(
    unsafe.host.stopOwned(),
    { code: "adapter_contract_invalid" },
  );
});

test("stopOwned kills only spawned PIDs and is idempotent", async () => {
  const killed = [];
  const ownedPids = [83611, 83612];
  const { fake, host } = setup({
    overrides: {
      HostPort: {
        spawn: () => ({ instanceId: "owned-instance", pids: ownedPids }),
        kill: ({ pid }) => {
          killed.push(pid);
          return { stopped: true };
        },
      },
    },
  });
  await host.prepareIsolatedCopy({
    runId: RUN,
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: FIXTURE,
  });
  await host.start({ host: "linux-arm64", port: 8360, openBrowser: false });

  const first = await host.stopOwned({ pids: [99999] });
  assert.deepEqual(killed, ownedPids);
  assert.deepEqual(
    fake.calls
      .filter((call) => call.port === "HostPort" && call.method === "kill")
      .map((call) => call.args[0].pid),
    ownedPids,
  );
  assert.equal(killed.includes(99999), false);

  const callsAfterFirstStop = fake.calls.length;
  const second = await host.stopOwned();
  assert.deepEqual(second, first);
  assert.deepEqual(killed, ownedPids);
  assert.equal(fake.calls.length, callsAfterFirstStop);
});

test("stopOwned never signals a PID not returned by the host spawn port", async () => {
  const killed = [];
  const { host } = setup({
    overrides: {
      HostPort: {
        spawn: () => ({ instanceId: "one-owned-instance", pids: [83621] }),
        kill: ({ pid }) => {
          killed.push(pid);
          return { stopped: true };
        },
      },
    },
  });
  await host.prepareIsolatedCopy({
    runId: RUN,
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: FIXTURE,
  });
  await host.start({ host: "linux-arm64", port: 8360, openBrowser: false });
  await host.stopOwned({ pid: 99999 });
  assert.deepEqual(killed, [83621]);
  assert.equal(killed.includes(99999), false);
});

test("startup cannot overwrite owned PIDs and requires a fresh preparation after stop", async () => {
  const { fake, host } = setup();
  const prepare = () => host.prepareIsolatedCopy({
    runId: RUN,
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: FIXTURE,
  });
  const start = () => host.start({
    host: "linux-arm64",
    port: 8360,
    openBrowser: false,
  });

  await prepare();
  await start();
  await assert.rejects(start(), { code: "adapter_contract_invalid" });
  await assert.rejects(prepare(), { code: "adapter_contract_invalid" });
  assert.equal(fake.calls.filter((call) =>
    call.port === "HostPort" && call.method === "spawn"
  ).length, 1);

  assert.equal((await host.stopOwned()).stopped, true);
  await assert.rejects(start(), { code: "adapter_contract_invalid" });
  await prepare();
  await start();
  assert.equal(fake.calls.filter((call) =>
    call.port === "HostPort" && call.method === "spawn"
  ).length, 2);
});

test("unproven ports block a new host preparation even after owned PID exit", async () => {
  const { host } = setup({
    overrides: {
      HostPort: {
        inspectTeardown: () => ({
          port_8360_free: false,
          port_8370_free: true,
          port_8357_touched: false,
        }),
      },
    },
  });
  await host.prepareIsolatedCopy({
    runId: RUN,
    host: "linux-arm64",
    partyShape: "1pc",
    fixtureId: FIXTURE,
  });
  await host.start({ host: "linux-arm64", port: 8360, openBrowser: false });
  const stopped = await host.stopOwned();
  assert.equal(stopped.stopped, true);
  assert.equal(stopped.port_8360_free, false);
  await assert.rejects(
    host.prepareIsolatedCopy({
      runId: RUN,
      host: "linux-arm64",
      partyShape: "4pc",
      fixtureId: FIXTURE,
    }),
    { code: "adapter_contract_invalid" },
  );
});
