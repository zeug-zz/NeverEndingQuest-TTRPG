// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";

import { N4RunError } from "../contracts.mjs";
import {
  N4_REAL_PORTS_FACTORY_TOKEN,
  assertRealPortsArmed,
  collectBoundedOutput,
  createOwnedPidRegistry,
  makeSafeEnvironment,
  verifyPinnedDigest,
  withRealPortTimeout,
} from "./real-ports-guards.mjs";

function fakeSys(overrides = {}) {
  const timers = {
    pending: null,
    setTimeout(callback, delay) {
      this.pending = { callback, delay };
      return this.pending;
    },
    clearTimeout(handle) {
      if (this.pending === handle) this.pending = null;
    },
  };
  return {
    env: {
      N4_LIVE_ADAPTERS_AUTHORIZED: "booking-guard-test",
      N4_REAL_PORTS_ARMED: "booking-guard-test",
    },
    runtime: { isTestEnvironment: () => false },
    timers,
    fs: {
      readFileBounded: async () => new TextEncoder().encode("pinned bytes"),
    },
    crypto: {
      sha256: async (bytes) => createHash("sha256").update(bytes).digest("hex"),
    },
    ...overrides,
  };
}

test("real-port arming requires factory token, both exact booking guards, and non-test runtime", () => {
  const sys = fakeSys();
  const input = { bookingId: "booking-guard-test" };
  assert.equal(assertRealPortsArmed({
    input,
    sys,
    factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
  }), input.bookingId);

  for (const mutate of [
    (candidate) => ({ ...candidate, factoryToken: Symbol("wrong") }),
    (candidate) => ({
      ...candidate,
      input: { bookingId: "booking-guard-test " },
    }),
    (candidate) => ({
      ...candidate,
      sys: { ...sys, env: { ...sys.env, N4_REAL_PORTS_ARMED: "other" } },
    }),
    (candidate) => ({
      ...candidate,
      sys: { ...sys, runtime: { isTestEnvironment: () => true } },
    }),
  ]) {
    assert.throws(
      () => assertRealPortsArmed(mutate({
        input,
        sys,
        factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
      })),
      { code: "live_adapters_unavailable" },
    );
  }
});

test("digest verification is bounded and all file reads cross the injected sys", async () => {
  const content = new TextEncoder().encode("pinned bytes");
  const digest = createHash("sha256").update(content).digest("hex");
  const calls = [];
  const sys = fakeSys({
    fs: {
      readFileBounded: async (path, limit) => {
        calls.push({ path, limit });
        return content;
      },
    },
  });
  assert.equal(await verifyPinnedDigest(sys, "booked-copy/opentunnel", digest), true);
  assert.deepEqual(calls, [{
    path: "booked-copy/opentunnel",
    limit: 16 * 1024 * 1024,
  }]);
  assert.equal(await verifyPinnedDigest(sys, "booked-copy/opentunnel", "f".repeat(64)), false);
  assert.equal(await verifyPinnedDigest(sys, "booked-copy/opentunnel", "bad"), false);
});

test("child environment is allowlisted and rejects unapproved additions", () => {
  const env = makeSafeEnvironment({
    PATH: "/usr/bin",
    HOME: "/isolated/home",
    OPENAI_API_KEY: "must-not-copy",
    NODE_OPTIONS: "--require=unexpected",
  }, {
    NEQ_OPEN_BROWSER: "0",
  }, ["PATH", "HOME", "NEQ_OPEN_BROWSER"]);
  assert.deepEqual({ ...env }, {
    PATH: "/usr/bin",
    HOME: "/isolated/home",
    NEQ_OPEN_BROWSER: "0",
  });
  assert.throws(
    () => makeSafeEnvironment({}, { NODE_OPTIONS: "bad" }, ["PATH"]),
    { code: "adapter_contract_invalid" },
  );
});

test("process output is capped without unbounded concatenation", () => {
  assert.deepEqual(collectBoundedOutput(["abc", "def"], 4), {
    text: "abcd",
    bytes: 4,
    truncated: true,
  });
  assert.deepEqual(collectBoundedOutput(["safe"], 8), {
    text: "safe",
    bytes: 4,
    truncated: false,
  });
  assert.throws(() => collectBoundedOutput(["x"], 64 * 1024 + 1), {
    code: "adapter_contract_invalid",
  });
});

test("timeout wrapper clears its timer on success and runs owned cleanup on timeout", async () => {
  const sys = fakeSys();
  assert.equal(await withRealPortTimeout(sys, async () => "ok", 50), "ok");
  assert.equal(sys.timers.pending, null);

  let cleaned = 0;
  const pending = withRealPortTimeout(
    sys,
    () => new Promise(() => {}),
    50,
    async () => { cleaned += 1; },
  );
  await Promise.resolve();
  await sys.timers.pending.callback();
  await assert.rejects(pending, { code: "live_adapters_unavailable" });
  assert.equal(cleaned, 1);
});

test("owned-pid registry never returns handles for another run or unregistered PID", () => {
  const registry = createOwnedPidRegistry();
  const handle = Object.freeze({ pid: 83601 });
  assert.equal(registry.register("booking-a:instance-a", 83601, handle), true);
  assert.equal(registry.get("booking-a:instance-a", 83601), handle);
  assert.equal(registry.get("booking-b:instance-a", 83601), undefined);
  assert.equal(registry.get("booking-a:instance-a", 99999), undefined);
  assert.deepEqual(registry.pids("booking-a:instance-a"), [83601]);
  assert.equal(registry.remove("booking-a:instance-a", 83601), true);
  assert.equal(registry.has("booking-a:instance-a", 83601), false);
  assert.throws(() => registry.register("booking-a", -1, handle), N4RunError);
});
