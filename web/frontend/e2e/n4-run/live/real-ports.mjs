// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";

/**
 * The repository has no approved N4 tunnel-control or external-operator client
 * implementation. Keep production dormant instead of inferring commands,
 * providers, or browser/network behavior from unrelated N2/N3 tools.
 *
 * This module is dynamically loaded only after prerequisite and booking-ID
 * authorization gates pass. It intentionally performs no I/O.
 *
 * @returns {never}
 */
export async function createRealPorts() {
  throw new N4RunError("live_adapters_unavailable");
}
