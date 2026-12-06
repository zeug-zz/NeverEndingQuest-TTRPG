// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  ADAPTER_CONTRACTS,
  assertAdapter,
  N4RunError,
} from "../contracts.mjs";
import { authorizeLiveRun } from "./authorization.mjs";
import { createExternalClientHandoff } from "./external-handoff.mjs";
import {
  assertN4SandboxPath,
  createHostController,
} from "./host-controller.mjs";
import { createProviderLedger } from "./provider-ledger.mjs";
import { assertLivePorts } from "./ports.contract.mjs";
import { isPublicDnsHostname } from "./public-host.mjs";
import { N4_REAL_PORTS_FACTORY_TOKEN } from "./real-ports-guards.mjs";
import { createTunnelController } from "./tunnel-controller.mjs";

const DIGEST_PATTERN = /^[a-f0-9]{64}$/;
const SAFE_TEXT = /^[\x20-\x7e]+$/;
const HOST_LANES = new Set(["linux-arm64", "macos-arm64"]);
const CLIENT_LANES = new Set([
  "linux-chrome",
  "linux-firefox",
  "macos-chrome",
  "macos-safari",
  "windows-chrome",
  "windows-edge",
]);
const UTC_SECONDS =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;

function safeText(value, max = 512) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= max &&
    SAFE_TEXT.test(value);
}

function providerRoute(manifest) {
  const route = manifest?.model_provider_route;
  if (!safeText(route)) throw new N4RunError("live_adapters_unavailable");
  return route;
}

function manifestFixtureId(manifest) {
  const fixtureId = manifest?.seed_identity?.fixture_id;
  if (!safeText(fixtureId, 128)) {
    throw new N4RunError("live_adapters_unavailable");
  }
  return fixtureId;
}

function publicHttpsTarget(value) {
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

function validateFactoryInput(input, fixtureId, route) {
  if (input === null ||
      typeof input !== "object" ||
      !publicHttpsTarget(input.targetUrl) ||
      !DIGEST_PATTERN.test(input.manifestDigest ?? "") ||
      !DIGEST_PATTERN.test(input.bookingDigest ?? "") ||
      !DIGEST_PATTERN.test(input.preflightDigest ?? "") ||
      !HOST_LANES.has(input.cell?.host) ||
      !CLIENT_LANES.has(input.cell?.client) ||
      !safeText(input.runId, 128) ||
      !safeText(input.repositoryRoot, 2048) ||
      !safeText(route, 512) ||
      !safeText(fixtureId, 128)) {
    throw new N4RunError("live_adapters_unavailable");
  }
  assertN4SandboxPath(input.repositoryRoot);
}

function makeClockAdapter(port) {
  const nowUtc = async () => {
    const value = await port.nowUtc();
    if (typeof value !== "string" ||
        !UTC_SECONDS.test(value) ||
        !Number.isFinite(Date.parse(value)) ||
        new Date(Date.parse(value)).toISOString().replace(".000Z", "Z") !== value) {
      throw new N4RunError("adapter_contract_invalid");
    }
    return value;
  };
  const monotonic = async () => {
    const value = await port.monotonic();
    if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
      throw new N4RunError("adapter_contract_invalid");
    }
    return value;
  };
  const sleep = async (seconds) => {
    if (typeof seconds !== "number" ||
        !Number.isFinite(seconds) ||
        seconds < 0 ||
        seconds > 60) {
      throw new N4RunError("adapter_contract_invalid");
    }
    return port.sleep(seconds);
  };
  return Object.freeze({ nowUtc, monotonic, sleep });
}

function createUnboundPlayerClient() {
  const methods = {};
  for (const method of ADAPTER_CONTRACTS.PlayerClient.methods) {
    methods[method] = async () => {
      throw new N4RunError("external_lane_unavailable");
    };
  }
  return Object.freeze(methods);
}

async function loadDefaultPorts(input) {
  const module = await import("./real-ports.mjs");
  return module.createRealPorts(input, {
    factoryToken: N4_REAL_PORTS_FACTORY_TOKEN,
  });
}

/**
 * Build the N4 adapter bundle only after the verified booking authorization
 * matches exactly. Tests inject fake ports; production ports load lazily and
 * enforce their own exact booking-arm, factory-capability, and non-test guards.
 * Player and handoff integrations remain fail-closed.
 *
 * @param {object} input
 * @param {{authorization?: string, ports?: object, loadRealPorts?: function}} dependencies
 * @returns {Promise<object>}
 */
export async function createLiveAdapterBundle(input, dependencies = {}) {
  if (!authorizeLiveRun({
    bookingId: input?.bookingId,
    authorization: dependencies.authorization,
  })) {
    throw new N4RunError("live_adapters_unavailable");
  }

  const manifest = input?.manifest;
  const fixtureId = manifestFixtureId(manifest);
  const route = providerRoute(manifest);
  validateFactoryInput(input, fixtureId, route);
  const providerLedger = createProviderLedger({
    caps: {
      provider_attempts: manifest.caps?.provider_attempts,
      provider_cost_usd_cents: manifest.caps?.provider_cost_usd_cents,
    },
  });

  const ports = assertLivePorts(
    dependencies.ports ??
      await (dependencies.loadRealPorts ?? loadDefaultPorts)(input),
  );
  const fixture = await ports.HostPort.fixtureIdentity({
    fixtureId,
    host: input.cell?.host,
  });
  if (fixture === null ||
      typeof fixture !== "object" ||
      Reflect.ownKeys(fixture).length !== 2 ||
      !Reflect.ownKeys(fixture).every((key) =>
        key === "fixtureId" || key === "seedSha256"
      ) ||
      fixture.fixtureId !== fixtureId ||
      !DIGEST_PATTERN.test(fixture.seedSha256 ?? "")) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const providerIdentity = await ports.ProviderPort.identity({
    approvedRoute: route,
  });
  if (providerIdentity === null ||
      typeof providerIdentity !== "object" ||
      !safeText(providerIdentity.model, 128) ||
      !safeText(providerIdentity.provider, 128)) {
    throw new N4RunError("adapter_contract_invalid");
  }

  const adapters = {
    HostController: createHostController({
      ports,
      repositoryRoot: input.repositoryRoot,
    }),
    TunnelController: createTunnelController({
      ports,
      targetUrl: input.targetUrl,
    }),
    PlayerClient: createUnboundPlayerClient(),
    ProviderLedger: providerLedger,
    ExternalClientHandoff: createExternalClientHandoff({
      ports,
      targetUrl: input.targetUrl,
    }),
    Clock: makeClockAdapter(ports.ClockPort),
  };
  for (const [name, adapter] of Object.entries(adapters)) {
    adapters[name] = assertAdapter(name, adapter);
  }
  return Object.freeze({
    adapters: Object.freeze(adapters),
    fixture: Object.freeze({
      fixture_id: fixtureId,
      sha256: fixture.seedSha256,
    }),
    providerIdentity: Object.freeze({
      model: providerIdentity.model,
      provider: providerIdentity.provider,
    }),
    sensitiveValues: Object.freeze([]),
  });
}
