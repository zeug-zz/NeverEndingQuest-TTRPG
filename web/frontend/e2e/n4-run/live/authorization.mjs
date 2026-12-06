// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

/**
 * Authorize production adapter construction only for the exact verified
 * booking. No trimming, case folding, or prefix matching is permitted.
 *
 * @param {{bookingId: unknown, authorization?: unknown}} input
 * @returns {boolean}
 */
export function authorizeLiveRun({
  bookingId,
  authorization = process.env.N4_LIVE_ADAPTERS_AUTHORIZED,
} = {}) {
  return typeof bookingId === "string" &&
    bookingId.length > 0 &&
    typeof authorization === "string" &&
    authorization === bookingId;
}
