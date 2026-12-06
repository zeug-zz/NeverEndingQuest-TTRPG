// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  isCanonicalSnapshot,
  isSubmissionReceipt,
  N4RunError,
} from "../contracts.mjs";
import {
  assertHostAdapter,
  beginHostSession,
  clientEvidence,
  closedRequestId,
  getScenarioContext,
  invokeAdapter,
  requestLaneClient,
  resultRow,
  runWithResources,
  takeHostSnapshot,
} from "./common.mjs";
import {
  evaluateS6,
  S6_ASSERTION_IDS,
  toFailureInjectionSnapshot,
  toReconnectObservation,
} from "./failure-injection-evaluators.mjs";

const RECEIPT_FIELDS = Object.freeze([
  "accepted",
  "applied",
  "duplicate",
  "busy",
  "revision_after",
  "mutation_count_after",
]);
const SUBMISSION_FIELDS = Object.freeze([
  "attempt_count",
  "admitted",
  "committed",
  "acknowledgement_lost",
]);

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  if (!isRecord(value)) return false;
  const actual = Reflect.ownKeys(value);
  return actual.length === keys.length &&
    actual.every((key) => typeof key === "string") &&
    actual.sort().join("\0") === [...keys].sort().join("\0");
}

function privateHostSnapshot(snapshot) {
  if (!isCanonicalSnapshot(snapshot)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const value = toFailureInjectionSnapshot(snapshot);
  if (!value) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return value;
}

function submissionObservation(value, requestId) {
  if (!exactKeys(value, [...RECEIPT_FIELDS, "failure_injection_submission"])) {
    throw new N4RunError("receipt_invalid");
  }
  const receipt = Object.fromEntries(
    RECEIPT_FIELDS.map((field) => [field, value[field]]),
  );
  const observation = value.failure_injection_submission;
  if (!isSubmissionReceipt(receipt) ||
      !exactKeys(observation, SUBMISSION_FIELDS) ||
      !Number.isSafeInteger(observation.attempt_count) ||
      observation.attempt_count < 1 ||
      typeof observation.admitted !== "boolean" ||
      typeof observation.committed !== "boolean" ||
      typeof observation.acknowledgement_lost !== "boolean") {
    throw new N4RunError("receipt_invalid");
  }
  if (!observation.admitted ||
      !observation.committed ||
      !observation.acknowledgement_lost) {
    throw new N4RunError("adapter_failed");
  }
  return {
    request_id: requestId,
    attempt_count: observation.attempt_count,
    admitted: observation.admitted,
    committed: observation.committed,
    acknowledgement_lost: observation.acknowledgement_lost,
  };
}

function staleProbe(value) {
  if (!exactKeys(value, [
    "accepted",
    "refused",
    "reauth_required",
    "forces_reload",
  ]) ||
      ["accepted", "refused", "reauth_required", "forces_reload"].some(
        (key) => typeof value[key] !== "boolean",
      )) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return value;
}

function resultAssertions(assertions) {
  return assertions.map((assertion) => ({
    ...assertion,
    verdict: assertion.verdict === "ok" ? "ok" : "fail",
  }));
}

export async function run(context) {
  const scenario = "S6";
  const info = getScenarioContext(context, scenario);
  if (info.partyShapes.length !== 1 ||
      info.partyShapes[0] !== "4pc" ||
      info.assertionIds.join("\0") !== S6_ASSERTION_IDS.join("\0")) {
    throw new N4RunError("scenario_registry_invalid");
  }
  const host = assertHostAdapter(context);

  return runWithResources(context, async (resources) => {
    await beginHostSession(context, host, "4pc", resources);
    const lane = await requestLaneClient(
      context,
      scenario,
      "4pc",
      resources,
    );
    const before = privateHostSnapshot(await takeHostSnapshot(host));
    if (!before.healthy) throw new N4RunError("adapter_failed");
    const requestId = closedRequestId();
    if (before.receipts.some((receipt) => receipt.request_id === requestId)) {
      throw new N4RunError("adapter_contract_invalid");
    }

    const cut = await invokeAdapter(host, "cutAckNextSubmission");
    if (!exactKeys(cut, ["cut"]) || cut.cut !== true) {
      throw new N4RunError("adapter_contract_invalid");
    }
    const submission = submissionObservation(
      await invokeAdapter(lane.client, "submit", {
        action: "uncertain-restart-action",
        requestId,
      }),
      requestId,
    );
    const restarted = await invokeAdapter(host, "restartOwnedServer");
    if (!exactKeys(restarted, ["instanceId"]) ||
        typeof restarted.instanceId !== "string" ||
        restarted.instanceId.length === 0) {
      throw new N4RunError("adapter_contract_invalid");
    }
    const reconnectValue = await invokeAdapter(lane.client, "reconnect");
    const reconnect = toReconnectObservation(reconnectValue);
    if (reconnect === null) {
      throw new N4RunError("adapter_contract_invalid");
    }
    const priorIdentity = {
      session_epoch: before.session_epoch,
      client_build_id: before.client_build_id,
      asset_identity: before.asset_identity,
    };
    const staleSession = staleProbe(await invokeAdapter(
      lane.client,
      "attemptStaleSession",
      { priorIdentity },
    ));
    const staleAsset = staleProbe(await invokeAdapter(
      lane.client,
      "attemptStaleAsset",
      { priorIdentity },
    ));
    const after = privateHostSnapshot(await takeHostSnapshot(host));
    if (!after.healthy) throw new N4RunError("adapter_failed");
    if (restarted.instanceId !== after.instance_id) {
      throw new N4RunError("adapter_contract_invalid");
    }
    const evaluation = evaluateS6(before, after, {
      request_id: requestId,
      submission,
      reconnect,
      stale_session: staleSession,
      stale_asset: staleAsset,
      owned_restart_attempts: 1,
    });
    const evidence = await clientEvidence(lane.client, scenario, "4pc");
    return [
      resultRow(
        context,
        scenario,
        "4pc",
        evidence,
        resultAssertions(evaluation.assertions),
        evaluation.failure_injection,
      ),
    ];
  });
}
