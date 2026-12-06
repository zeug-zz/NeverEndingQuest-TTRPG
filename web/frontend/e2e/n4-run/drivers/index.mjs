// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";
import { run as runS1 } from "./s1-external-join-login.mjs";
import { run as runS2 } from "./s2-shared-exploration-combat.mjs";
import { run as runS3 } from "./s3-party-size-floor-primary.mjs";
import { run as runS4 } from "./s4-concurrent-repeated-input.mjs";
import { run as runS5 } from "./s5-reconnect-tunnel-interruption.mjs";
import { run as runS6 } from "./s6-uncertain-restart-stale-identity.mjs";
import { run as runS7 } from "./s7-revoke-sharing-host-continues.mjs";
import { run as runS8 } from "./s8-host-surface-denial-leak-check.mjs";

export const SCENARIO_DRIVERS = Object.freeze({
  S1: Object.freeze({ run: runS1 }),
  S2: Object.freeze({ run: runS2 }),
  S3: Object.freeze({ run: runS3 }),
  S4: Object.freeze({ run: runS4 }),
  S5: Object.freeze({ run: runS5 }),
  S6: Object.freeze({ run: runS6 }),
  S7: Object.freeze({ run: runS7 }),
  S8: Object.freeze({ run: runS8 }),
});

export function getScenarioDriver(scenario) {
  const id = typeof scenario === "string" ? scenario : scenario?.id;
  if (!Object.hasOwn(SCENARIO_DRIVERS, id)) {
    throw new N4RunError("scenario_driver_missing");
  }
  return SCENARIO_DRIVERS[id];
}

export default SCENARIO_DRIVERS;
