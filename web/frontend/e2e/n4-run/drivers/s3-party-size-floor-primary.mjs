// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";
import {
  assertHostAdapter,
  beginHostSession,
  canonicalSnapshotEqual,
  cleanupClients,
  clientEvidence,
  getScenarioContext,
  makeAssertions,
  partySize,
  requestLaneClient,
  resultRow,
  runWithResources,
  stopHostSession,
  takeClientSnapshot,
  takeHostSnapshot,
} from "./common.mjs";

function sameStateDigests(host, client) {
  const sameMap = (left, right) =>
    Object.keys(left).sort().join("\0") ===
      Object.keys(right).sort().join("\0") &&
    Object.keys(left).every((key) => left[key] === right[key]);
  return host.party_sha256 === client.party_sha256 &&
    sameMap(host.character_sha256s, client.character_sha256s) &&
    sameMap(host.encounter_sha256s, client.encounter_sha256s);
}

export async function run(context) {
  const scenario = "S3";
  const info = getScenarioContext(context, scenario);
  const host = assertHostAdapter(context);
  if (info.partyShapes.length !== 2 ||
      info.partyShapes[0] !== "1pc" ||
      info.partyShapes[1] !== "4pc") {
    throw new N4RunError("scenario_registry_invalid");
  }

  return runWithResources(context, async (resources) => {
    const rows = [];
    for (const partyShape of info.partyShapes) {
      await beginHostSession(context, host, partyShape, resources);
      const hostSnapshot = await takeHostSnapshot(host);
      const clients = [];
      const clientCount = Math.max(2, partySize(partyShape));
      for (let index = 0; index < clientCount; index += 1) {
        const lane = await requestLaneClient(
          context,
          scenario,
          partyShape,
          resources,
        );
        clients.push(lane.client);
      }
      const clientSnapshots = [];
      for (const client of clients) {
        clientSnapshots.push(await takeClientSnapshot(client));
      }

      const expectedRosterCount = partySize(partyShape);
      const rosterMatches =
        hostSnapshot.roster_count === expectedRosterCount &&
        clientSnapshots.every(
          (snapshot) => snapshot.roster_count === expectedRosterCount,
        );
      const sharedAuthority = clientSnapshots.every(
        (snapshot) => sameStateDigests(hostSnapshot, snapshot),
      );
      const snapshotMatches = clientSnapshots.every(
        (snapshot) => canonicalSnapshotEqual(hostSnapshot, snapshot),
      );
      const evidence = await clientEvidence(
        clients[0],
        scenario,
        partyShape,
      );
      const assertions = makeAssertions(info.assertionIds, {
        "S3-roster-matches-party": {
          expected: `roster_${expectedRosterCount}`,
          observed: rosterMatches
            ? `roster_${expectedRosterCount}`
            : "roster_mismatch",
        },
        "S3-shared-state-authority": {
          expected: "all_equal_host",
          observed: sharedAuthority ? "all_equal_host" : "not_equal_host",
        },
        "S3-party-snapshot-coherent": {
          expected: "equal",
          observed: snapshotMatches ? "equal" : "differs",
        },
      });
      rows.push(resultRow(
        context,
        scenario,
        partyShape,
        evidence,
        assertions,
      ));

      if (await cleanupClients(resources)) {
        throw new N4RunError("adapter_failed");
      }
      await stopHostSession(resources);
    }
    return rows;
  });
}
