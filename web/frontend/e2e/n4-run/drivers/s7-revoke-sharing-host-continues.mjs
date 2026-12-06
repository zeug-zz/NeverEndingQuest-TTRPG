// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash } from "node:crypto";
import {
  isCanonicalSnapshot,
  isCredentialHandle,
  isLoginResult,
  isSubmissionReceipt,
  N4RunError,
} from "../contracts.mjs";
import {
  assertHostAdapter,
  beginHostSession,
  cleanupClients,
  clientEvidence,
  closedRequestId,
  getScenarioContext,
  gameplayStateUnchanged,
  invokeAdapter,
  makeAssertions,
  requestLaneClient,
  resultRow,
  runWithResources,
  takeHostSnapshot,
} from "./common.mjs";

const ASSERTION_IDS = Object.freeze([
  "S7-remote-access-revoked",
  "S7-host-process-remains-live",
  "S7-host-play-continues",
]);
const HOST_ACTION = "host-continuation-after-revoke";

function identityHash(snapshot) {
  return createHash("sha256").update(snapshot.instance_id, "ascii").digest("hex");
}

function canonicalStateChanged(before, after) {
  const mapChanged = (left, right) =>
    Object.keys(left).sort().join("\0") !==
      Object.keys(right).sort().join("\0") ||
    Object.keys(left).some((key) => left[key] !== right[key]);
  return before.party_sha256 !== after.party_sha256 ||
    mapChanged(before.character_sha256s, after.character_sha256s) ||
    mapChanged(before.encounter_sha256s, after.encounter_sha256s);
}

function snapshotMutationVisible(before, after, receipt) {
  return isSubmissionReceipt(receipt) &&
    receipt.accepted === true &&
    receipt.applied === true &&
    receipt.duplicate === false &&
    receipt.busy === false &&
    receipt.revision_after ===
      before.revisions.active_character_revision + 1 &&
    receipt.mutation_count_after === before.mutation_count + 1 &&
    after.revisions.active_character_revision ===
      before.revisions.active_character_revision + 1 &&
    after.mutation_count === before.mutation_count + 1 &&
    after.receipts.length === before.receipts.length + 1 &&
    after.receipts.at(-1).receipt_sha256 !==
      before.receipts.at(-1)?.receipt_sha256 &&
    after.event_order_hash !== before.event_order_hash &&
    after.receipts.at(-1).event_cursor >
      (before.receipts.at(-1)?.event_cursor ?? -1) &&
    canonicalStateChanged(before, after);
}

async function revokedSnapshotOutcome(client) {
  try {
    const snapshot = await client.snapshot();
    if (!isCanonicalSnapshot(snapshot)) {
      throw new N4RunError("adapter_contract_invalid");
    }
    return "not_refused";
  } catch (error) {
    if (error instanceof N4RunError && error.code === "access_denied") {
      return "refused";
    }
    return "not_refused";
  }
}

async function revokedSubmitOutcome(client) {
  try {
    const receipt = await client.submit({
      action: "revoked-access-probe",
      requestId: closedRequestId(),
    });
    if (!isSubmissionReceipt(receipt)) return "not_refused";
    return receipt.accepted === false &&
      receipt.applied === false &&
      receipt.duplicate === false &&
      receipt.busy === false
      ? "refused"
      : "not_refused";
  } catch (error) {
    return error instanceof N4RunError && error.code === "access_denied"
      ? "refused"
      : "not_refused";
  }
}

async function authenticateClient(host, client, url, slot) {
  const handle = await invokeAdapter(host, "issuePlayerAccess", slot);
  if (!isCredentialHandle(handle)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const login = await invokeAdapter(client, "login", url, handle);
  if (!isLoginResult(login) || login.accepted !== true || login.status !== 200) {
    throw new N4RunError("adapter_failed");
  }
}

function refusalToken(refused, total) {
  return refused === total ? "all_refused" : `refused_${refused}_of_${total}`;
}

export async function run(context) {
  const scenario = "S7";
  const info = getScenarioContext(context, scenario);
  const host = assertHostAdapter(context);
  if (info.partyShapes.length !== 1 ||
      info.partyShapes[0] !== "4pc" ||
      info.assertionIds.join("\0") !== ASSERTION_IDS.join("\0")) {
    throw new N4RunError("scenario_registry_invalid");
  }

  return runWithResources(context, async (resources) => {
    await beginHostSession(context, host, "4pc", resources);
    const lanes = [];
    for (let slot = 1; slot <= 2; slot += 1) {
      const lane = await requestLaneClient(
        context,
        scenario,
        "4pc",
        resources,
      );
      await authenticateClient(host, lane.client, lane.url, slot);
      lanes.push(lane);
    }

    const evidence = await clientEvidence(lanes[0].client, scenario, "4pc");
    const beforeRevoke = await takeHostSnapshot(host);
    const originalIdentity = identityHash(beforeRevoke);
    let revoked;
    try {
      revoked = await invokeAdapter(host, "revokeSharing");
    } catch {
      throw new N4RunError("adapter_failed");
    }
    if (typeof revoked !== "boolean") {
      throw new N4RunError("adapter_contract_invalid");
    }
    if (!revoked) throw new N4RunError("revoke_unproven");

    const afterRevoke = await takeHostSnapshot(host);
    let refused = 0;
    let total = 0;
    for (const { client } of lanes) {
      if (await revokedSnapshotOutcome(client) === "refused") refused += 1;
      total += 1;
      if (await revokedSubmitOutcome(client) === "refused") refused += 1;
      total += 1;
    }

    const hostActionReceipt = await invokeAdapter(host, "submitHostAction", {
      action: HOST_ACTION,
      requestId: closedRequestId(),
    });
    const afterHostAction = await takeHostSnapshot(host);
    const hostPlayContinued = snapshotMutationVisible(
      afterRevoke,
      afterHostAction,
      hostActionReceipt,
    );
    const cleanupFailed = await cleanupClients(resources);
    if (cleanupFailed) throw new N4RunError("adapter_failed");
    const afterDisconnect = await takeHostSnapshot(host);
    const stableIdentity = [
      afterRevoke,
      afterHostAction,
      afterDisconnect,
    ].every((snapshot) => identityHash(snapshot) === originalIdentity);
    const disconnectPreservedGame =
      gameplayStateUnchanged(afterHostAction, afterDisconnect);

    return [
      resultRow(
        context,
        scenario,
        "4pc",
        evidence,
        makeAssertions(info.assertionIds, {
          "S7-remote-access-revoked": {
            expected: "all_refused",
            observed: refusalToken(refused, total),
          },
          "S7-host-process-remains-live": {
            expected: "same_instance_live_after_disconnect",
            observed: stableIdentity && disconnectPreservedGame
              ? "same_instance_live_after_disconnect"
              : "instance_changed_or_not_live",
          },
          "S7-host-play-continues": {
            expected: "applied_once_and_visible",
            observed: hostPlayContinued
              ? "applied_once_and_visible"
              : "not_applied_once_or_visible",
          },
        }),
      ),
    ];
  });
}
