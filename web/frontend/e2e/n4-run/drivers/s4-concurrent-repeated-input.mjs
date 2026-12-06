// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { randomUUID } from "node:crypto";
import { N4RunError } from "../contracts.mjs";
import {
  assertHostAdapter,
  assertSubmissionReceipt,
  beginHostSession,
  clientEvidence,
  closedRequestId,
  cleanupClients,
  getScenarioContext,
  makeAssertions,
  partySize,
  requestLaneClient,
  resultRow,
  runWithResources,
  stopHostSession,
  submitAction,
  takeClientSnapshot,
  takeHostSnapshot,
  invokeAdapter,
} from "./common.mjs";

function revisionAdvancesOnce(before, after, first, duplicate) {
  const beforeRevision = before.revisions.active_character_revision;
  const afterRevision = after.revisions.active_character_revision;
  const beforeCursor = before.receipts.at(-1)?.event_cursor;
  const afterCursor = after.receipts.at(-1)?.event_cursor;
  const cursorAdvancedOnce = beforeCursor === undefined
    ? after.receipts.length === 1 && Number.isSafeInteger(afterCursor)
    : afterCursor === beforeCursor + 1;
  return first.accepted === true &&
    first.applied === true &&
    first.duplicate === false &&
    first.busy === false &&
    duplicate.accepted === true &&
    duplicate.applied === false &&
    duplicate.duplicate === true &&
    duplicate.busy === false &&
    first.revision_after === beforeRevision + 1 &&
    duplicate.revision_after === beforeRevision + 1 &&
    afterRevision === beforeRevision + 1 &&
    first.mutation_count_after === before.mutation_count + 1 &&
    duplicate.mutation_count_after === before.mutation_count + 1 &&
    after.mutation_count === before.mutation_count + 1 &&
    after.receipts.length === before.receipts.length + 1 &&
    cursorAdvancedOnce;
}

function selectionInputRaceCoherent(before, after, selection, inputReceipt) {
  if (!isRecordSelection(selection)) return false;
  const beforeRevision = before.revisions.active_character_revision;
  const afterRevision = after.revisions.active_character_revision;
  return selection.selected === true &&
    selection.revision >= beforeRevision &&
    selection.revision <= afterRevision &&
    afterRevision - selection.revision <= 1 &&
    inputReceipt.accepted === true &&
    inputReceipt.applied === true &&
    inputReceipt.duplicate === false &&
    inputReceipt.busy === false &&
    inputReceipt.revision_after >= beforeRevision &&
    inputReceipt.revision_after <= afterRevision &&
    inputReceipt.mutation_count_after === before.mutation_count + 1 &&
    after.mutation_count === before.mutation_count + 1;
}

function isRecordSelection(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const keys = Reflect.ownKeys(value);
  if (keys.length !== 2 ||
      keys.some((key) => typeof key !== "string") ||
      keys.sort().join("\0") !== "revision\0selected") {
    return false;
  }
  const selected = Object.getOwnPropertyDescriptor(value, "selected");
  const revision = Object.getOwnPropertyDescriptor(value, "revision");
  return selected !== undefined &&
    revision !== undefined &&
    Object.hasOwn(selected, "value") &&
    Object.hasOwn(revision, "value") &&
    selected.enumerable === true &&
    revision.enumerable === true &&
    selected.value === true &&
    Number.isSafeInteger(revision.value) &&
    revision.value >= 0;
}

function busyActionNotApplied(
  before,
  processingHost,
  processingClient,
  after,
  source,
  contender,
  settled,
) {
  const processing =
    (processingHost.processing_state === "processing" ||
      processingHost.processing_state === "busy") &&
    (processingClient.processing_state === "processing" ||
      processingClient.processing_state === "busy");
  return processing &&
    processingHost.active_character_hash ===
      processingClient.active_character_hash &&
    after.revisions.active_character_revision ===
      before.revisions.active_character_revision &&
    contender.accepted === true &&
    contender.applied === false &&
    contender.duplicate === false &&
    contender.busy === true &&
    contender.revision_after === before.revisions.active_character_revision &&
    contender.mutation_count_after === before.mutation_count &&
    after.mutation_count === before.mutation_count &&
    after.revisions.active_character_revision ===
      before.revisions.active_character_revision &&
    source.accepted === true &&
    source.applied === true &&
    source.duplicate === false &&
    source.revision_after ===
      settled.revisions.active_character_revision &&
    source.mutation_count_after === before.mutation_count + 1 &&
    settled.mutation_count === before.mutation_count + 1 &&
    settled.processing_state === "idle" &&
    settled.revisions.active_character_revision ===
      before.revisions.active_character_revision + 1;
}

export async function run(context) {
  const scenario = "S4";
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
      const clients = [];
      for (let index = 0; index < Math.max(2, partySize(partyShape)); index += 1) {
        const lane = await requestLaneClient(
          context,
          scenario,
          partyShape,
          resources,
        );
        clients.push(lane.client);
      }

      const beforeRace = await takeHostSnapshot(host);
      const characterKeys = Object.keys(beforeRace.character_sha256s);
      if (characterKeys.length < partySize(partyShape)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const raceRequestId = closedRequestId();
      const [selection, raceReceipt] = await Promise.all([
        invokeAdapter(clients[0], "selectPc", {
          characterKey: characterKeys[0],
        }),
        submitAction(clients[1], "selection-race-input", raceRequestId),
      ]);
      const afterRace = await takeHostSnapshot(host);
      const raceCoherent = selectionInputRaceCoherent(
        beforeRace,
        afterRace,
        selection,
        raceReceipt,
      );

      const beforeRepeated = await takeHostSnapshot(host);
      const repeatedRequestId = randomUUID();
      const firstReceipt = await submitAction(
        clients[0],
        "repeated-input",
        repeatedRequestId,
      );
      const duplicateReceipt = await submitAction(
        clients[0],
        "repeated-input",
        repeatedRequestId,
      );
      const afterRepeated = await takeHostSnapshot(host);
      const advancesOnce = revisionAdvancesOnce(
        beforeRepeated,
        afterRepeated,
        firstReceipt,
        duplicateReceipt,
      );

      const beforeBusy = await takeHostSnapshot(host);
      let sourceReceipt;
      let contenderReceipt;
      let processingHost;
      let processingClient;
      let afterBusy;
      let settled;
      let sourcePromise;
      let busyError;
      try {
        sourcePromise = invokeAdapter(clients[0], "submit", {
          action: "busy-source",
          requestId: closedRequestId(),
        }).then(assertSubmissionReceipt);
        processingHost = await takeHostSnapshot(host);
        processingClient = await takeClientSnapshot(clients[1]);
        contenderReceipt = await submitAction(
          clients[1],
          "busy-contender",
          closedRequestId(),
        );
        afterBusy = await takeHostSnapshot(host);
      } catch (error) {
        busyError = error;
      } finally {
        if (sourcePromise) {
          try {
            sourceReceipt = await sourcePromise;
          } catch (error) {
            busyError ??= error;
          }
        }
      }
      if (busyError) throw busyError;
      settled = await takeHostSnapshot(host);
      const busyNotApplied = busyActionNotApplied(
        beforeBusy,
        processingHost,
        processingClient,
        afterBusy,
        sourceReceipt,
        contenderReceipt,
        settled,
      );

      const evidence = await clientEvidence(
        clients[0],
        scenario,
        partyShape,
      );
      const assertions = makeAssertions(info.assertionIds, {
        "S4-revision-advances-once": {
          expected: "once",
          observed: raceCoherent && advancesOnce ? "once" : "not_once",
        },
        "S4-request-id-deduplicated": {
          expected: "deduplicated",
          observed: advancesOnce ? "deduplicated" : "not_deduplicated",
        },
        "S4-busy-input-not-duplicated": {
          expected: "not_applied_while_busy",
          observed: busyNotApplied
            ? "not_applied_while_busy"
            : "applied_or_busy_state_unproven",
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
