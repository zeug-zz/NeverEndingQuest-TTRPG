// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "./contracts.mjs";

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function explicitBoolean(value, key, fallback) {
  if (Object.hasOwn(value, key) && typeof value[key] !== "boolean") {
    throw new N4RunError("scenario_registry_invalid");
  }
  return Object.hasOwn(value, key) ? value[key] : fallback;
}

function scenarioById(manifest) {
  if (!isRecord(manifest) || !Array.isArray(manifest.scenarios)) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const scenarios = new Map();
  for (const scenario of manifest.scenarios) {
    if (!isRecord(scenario) || typeof scenario.id !== "string" ||
        !/^S[1-8]$/.test(scenario.id) || scenarios.has(scenario.id) ||
        !Array.isArray(scenario.party_shapes) ||
        scenario.party_shapes.length === 0 ||
        scenario.party_shapes.some((shape) =>
          shape !== "1pc" && shape !== "4pc"
        ) ||
        new Set(scenario.party_shapes).size !== scenario.party_shapes.length) {
      throw new N4RunError("scenario_registry_invalid");
    }
    scenarios.set(scenario.id, scenario);
  }
  if (scenarios.size !== 8 ||
      Array.from({ length: 8 }, (_, index) => `S${index + 1}`)
        .some((id) => !scenarios.has(id))) {
    throw new N4RunError("scenario_registry_invalid");
  }
  return scenarios;
}

/**
 * Build driver metadata from the manifest's scenario definitions. Party shapes
 * are always copied from the manifest. Current N4 semantics mark S5/S6 as
 * fault-injection scenarios; explicit per-scenario declarations can override
 * the default. Provider use is opt-in via a scenario flag or manifest list so
 * an approved route alone never implies an unnecessary provider call.
 */
export function buildScenarioRegistry(manifest) {
  const scenarios = scenarioById(manifest);
  const providerScenarios = manifest.provider_scenarios ?? [];
  const faultScenarios = manifest.failure_injection_scenarios ?? [];
  if (!Array.isArray(providerScenarios) ||
      providerScenarios.some((id) => typeof id !== "string") ||
      !Array.isArray(faultScenarios) ||
      faultScenarios.some((id) => typeof id !== "string") ||
      new Set(providerScenarios).size !== providerScenarios.length ||
      new Set(faultScenarios).size !== faultScenarios.length ||
      [...providerScenarios, ...faultScenarios].some((id) => !scenarios.has(id))) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const requiresExternalDefault =
    manifest.target_policy?.kind === "public_https" &&
    manifest.target_policy?.allow_local_targets === false &&
    manifest.target_policy?.allow_direct_lan === false;
  const registry = {};
  for (const [id, scenario] of scenarios) {
    const fallbackFault = faultScenarios.length > 0
      ? faultScenarios.includes(id)
      : id === "S5" || id === "S6";
    registry[id] = Object.freeze({
      partyShapes: Object.freeze([...scenario.party_shapes]),
      requiresExternalClient: explicitBoolean(
        scenario,
        "requires_external_client",
        requiresExternalDefault,
      ),
      requiresFaultInjection: explicitBoolean(
        scenario,
        "requires_fault_injection",
        fallbackFault,
      ),
      usesProvider: explicitBoolean(
        scenario,
        "uses_provider",
        providerScenarios.includes(id),
      ),
    });
  }
  return Object.freeze(registry);
}

/**
 * Return the collector-required rows for one manifest cell. Unapproved cells
 * contribute no rows, matching collector._expected_result_rows semantics.
 *
 * @param {object} manifest
 * @param {{host: string, client: string}|object} cell
 * @returns {Array<{scenario: string, partyShape: string}>}
 */
export function assertScenarioCoverage(manifest, cell) {
  if (!isRecord(cell) || typeof cell.host !== "string" ||
      typeof cell.client !== "string") {
    throw new N4RunError("scenario_registry_invalid");
  }
  const cells = manifest?.matrix?.cells;
  if (!Array.isArray(cells)) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const matches = cells.filter((candidate) =>
    isRecord(candidate) &&
    candidate.host === cell.host &&
    candidate.client === cell.client
  );
  if (matches.length > 1) throw new N4RunError("scenario_registry_invalid");
  const matching = matches[0];
  if (!matching || matching.owner_approved !== true) return [];
  if (!Array.isArray(matching.scenarios)) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const registry = buildScenarioRegistry(manifest);
  const rows = [];
  for (const scenario of matching.scenarios) {
    const metadata = registry[scenario];
    if (!metadata) throw new N4RunError("scenario_registry_invalid");
    for (const partyShape of metadata.partyShapes) {
      rows.push(Object.freeze({ scenario, partyShape }));
    }
  }
  return rows;
}
