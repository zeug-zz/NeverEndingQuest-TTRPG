// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  randomUUID,
} from "node:crypto";
import {
  N4RunError,
} from "../contracts.mjs";
import {
  activeCharacterEqual,
  assertHostAdapter,
  assertSubmissionReceipt,
  beginHostSession,
  clientEvidence,
  encounterStateEqual,
  eventStateEqual,
  getScenarioContext,
  makeAssertions,
  requestLaneClient,
  reservationCaps,
  reserveAndSubmit,
  resultRow,
  runWithResources,
  takeClientSnapshot,
  takeHostSnapshot,
} from "./common.mjs";

async function snapshotGroup(host, clients) {
  const hostSnapshot = await takeHostSnapshot(host);
  const clientSnapshots = [];
  for (const client of clients) {
    clientSnapshots.push(await takeClientSnapshot(client));
  }
  return { hostSnapshot, clientSnapshots };
}

function snapshotsShareEvents(hostSnapshot, clientSnapshots) {
  return clientSnapshots.every(
    (snapshot) => eventStateEqual(hostSnapshot, snapshot),
  );
}

function actionReceiptsApplied(receipts, before, after) {
  if (receipts.length === 0 ||
      receipts.some((receipt) =>
        receipt.accepted !== true ||
        receipt.applied !== true ||
        receipt.duplicate !== false ||
        receipt.busy !== false
      )) {
    return false;
  }
  const mutationCounts = receipts.map((receipt) => receipt.mutation_count_after);
  return mutationCounts.every((count, index) =>
    count > before.mutation_count &&
    (index === 0 || count > mutationCounts[index - 1]) &&
    count <= after.mutation_count
  );
}

function phaseEventCoherent(before, after, clientSnapshots, receipts) {
  const oldCursor = before.receipts.at(-1)?.event_cursor ?? -1;
  const newCursor = after.receipts.at(-1)?.event_cursor ?? -1;
  const eventProgressed =
    newCursor > oldCursor &&
    after.event_order_hash !== before.event_order_hash &&
    after.receipts.length > before.receipts.length;
  return eventProgressed &&
    snapshotsShareEvents(after, clientSnapshots) &&
    actionReceiptsApplied(receipts, before, after);
}

export async function run(context) {
  const scenario = "S2";
  const info = getScenarioContext(context, scenario);
  const host = assertHostAdapter(context);
  const partyShape = info.partyShapes[0];
  if (info.partyShapes.length !== 1 || partyShape !== "4pc") {
    throw new N4RunError("scenario_registry_invalid");
  }
  const budget = reservationCaps(context);

  return runWithResources(context, async (resources) => {
    await beginHostSession(context, host, partyShape, resources);
    const clients = [];
    for (let index = 0; index < 4; index += 1) {
      const lane = await requestLaneClient(
        context,
        scenario,
        partyShape,
        resources,
      );
      clients.push(lane.client);
    }

    const budgetState = { scenarioAttempts: 0, scenarioCost: 0 };
    const beforeExploration = await takeHostSnapshot(host);
    const explorationReceipts = [];
    explorationReceipts.push(assertSubmissionReceipt(
      await host.submitHostAction({
        action: "facilitator-exploration",
        requestId: randomUUID(),
      }),
    ));
    explorationReceipts.push(await reserveAndSubmit(
      context,
      scenario,
      clients[0],
      "exploration-client-one",
      "provider-exploration-one",
      budget,
      budgetState,
    ));
    explorationReceipts.push(await reserveAndSubmit(
      context,
      scenario,
      clients[1],
      "exploration-client-two",
      "provider-exploration-two",
      budget,
      budgetState,
    ));
    const afterExploration = await snapshotGroup(host, clients);

    const combatReceipts = [];
    combatReceipts.push(assertSubmissionReceipt(
      await host.submitHostAction({
        action: "facilitator-ordinary-combat",
        requestId: randomUUID(),
      }),
    ));
    combatReceipts.push(await reserveAndSubmit(
      context,
      scenario,
      clients[2],
      "combat-client-one",
      "provider-ordinary-combat-one",
      budget,
      budgetState,
    ));
    combatReceipts.push(await reserveAndSubmit(
      context,
      scenario,
      clients[3],
      "combat-client-two",
      "provider-ordinary-combat-two",
      budget,
      budgetState,
    ));
    const afterCombat = await snapshotGroup(host, clients);

    const explorationCoherent = phaseEventCoherent(
      beforeExploration,
      afterExploration.hostSnapshot,
      afterExploration.clientSnapshots,
      explorationReceipts,
    );
    const combatEventCoherent = phaseEventCoherent(
      afterExploration.hostSnapshot,
      afterCombat.hostSnapshot,
      afterCombat.clientSnapshots,
      combatReceipts,
    );
    const activePartyCoherent = afterCombat.clientSnapshots.every(
      (snapshot) => activeCharacterEqual(afterCombat.hostSnapshot, snapshot),
    );
    const combatCoherent = afterCombat.clientSnapshots.every(
      (snapshot) => encounterStateEqual(afterCombat.hostSnapshot, snapshot),
    );
    const processingCoherent = afterCombat.clientSnapshots.every(
      (snapshot) =>
        snapshot.processing_state === "idle" &&
        snapshot.processing_state === afterCombat.hostSnapshot.processing_state,
    ) && afterCombat.hostSnapshot.processing_state === "idle";
    const evidence = await clientEvidence(clients[0], scenario, partyShape);
    const assertions = makeAssertions(info.assertionIds, {
      "S2-event-order-coherent": {
        expected: "ordered_and_coherent",
        observed:
          explorationCoherent && combatEventCoherent
            ? "ordered_and_coherent"
            : "not_ordered_or_coherent",
      },
      "S2-active-party-member-coherent": {
        expected: "equal",
        observed: activePartyCoherent ? "equal" : "differs",
      },
      "S2-combat-state-coherent": {
        expected: "equal",
        observed: combatCoherent ? "equal" : "differs",
      },
      "S2-processing-state-coherent": {
        expected: "equal_idle",
        observed: processingCoherent ? "equal_idle" : "not_equal_idle",
      },
    });
    return [
      resultRow(context, scenario, partyShape, evidence, assertions),
    ];
  });
}
