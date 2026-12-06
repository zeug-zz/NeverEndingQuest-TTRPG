// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  assertAdapter,
  isCanonicalSnapshot,
  N4RunError,
} from "../contracts.mjs";
import {
  assertHostAdapter,
  beginHostSession,
  clientEvidence,
  getScenarioContext,
  invokeAdapter,
  requestLaneClient,
  resultRow,
  runIdFor,
  runWithResources,
  takeHostSnapshot,
} from "./common.mjs";
import {
  evaluateS5,
  MAX_TUNNEL_INTERRUPTION_SECONDS,
  S5_ASSERTION_IDS,
  toFailureInjectionSnapshot,
  toReconnectObservation,
} from "./failure-injection-evaluators.mjs";

const VERIFIED_TARGET_RESULTS = new Set([
  "target_verified",
  "target_unproven",
  "target_ambiguous",
  "owned_host_unproven",
  "target_changed",
  "observation_unavailable",
  "observation_invalid",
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

function isDigest(value) {
  return typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
}

function interruptionCap(context) {
  const cap = context.manifest?.caps?.max_tunnel_interruption_seconds;
  if (!Number.isSafeInteger(cap) || cap <= 0) {
    throw new N4RunError("scenario_registry_invalid");
  }
  return Math.min(cap, MAX_TUNNEL_INTERRUPTION_SECONDS);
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

function acceptedWork(before) {
  const accepted = before.receipts.filter((receipt) =>
    receipt.request_count === 1 &&
    receipt.receipt_count === 1 &&
    receipt.applied_count === 1 &&
    receipt.mutation_count === 1 &&
    receipt.duplicate_count === 0
  );
  const pending = before.pending_request_ids.find((requestId) =>
    !accepted.some((receipt) => receipt.request_id === requestId)
  );
  if (accepted.length !== 1 || !pending) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return {
    acceptedRequestId: accepted[0].request_id,
    pendingRequestId: pending,
  };
}

function checkObservation(value, observation) {
  if (!exactKeys(value, [
    "ready",
    "matchingCandidates",
    "result",
    "identityHash",
  ]) ||
      typeof value.ready !== "boolean" ||
      !Number.isSafeInteger(value.matchingCandidates) ||
      value.matchingCandidates < 0 ||
      !VERIFIED_TARGET_RESULTS.has(value.result) ||
      (value.identityHash !== null && !isDigest(value.identityHash))) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return {
    observation,
    matching_candidates: value.matchingCandidates,
    result: value.result,
    identity_hash: value.identityHash,
  };
}

function positiveTarget(value, check) {
  return value.ready === true &&
    check.matching_candidates === 1 &&
    check.result === "target_verified" &&
    isDigest(check.identity_hash);
}

function finishTargetCheck(previous, check) {
  if (!positiveTarget(previous.value, previous.check) ||
      !positiveTarget(check.value, check.check) ||
      previous.check.identity_hash !== check.check.identity_hash) {
    if (check.check.matching_candidates === 1 &&
        check.check.result === "target_verified" &&
        previous.check.identity_hash !== check.check.identity_hash) {
      check.check.result = "target_changed";
    }
    return false;
  }
  return true;
}

async function monotonic(clock) {
  const value = await invokeAdapter(clock, "monotonic");
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) {
    throw new N4RunError("adapter_contract_invalid");
  }
  return value;
}

async function waitForRecovery(tunnel, clock, deadlineMonotonic) {
  const value = await invokeAdapter(tunnel, "waitRecovered", {
    deadlineMonotonic,
  });
  if (!exactKeys(value, ["recovered"]) ||
      typeof value.recovered !== "boolean") {
    throw new N4RunError("adapter_contract_invalid");
  }
  if (!value.recovered) {
    const now = await monotonic(clock);
    if (now < deadlineMonotonic) {
      await invokeAdapter(clock, "sleep", deadlineMonotonic - now);
    }
  }
  return value.recovered;
}

async function dropClient(client) {
  const value = await invokeAdapter(client, "disconnect");
  if (!exactKeys(value, ["disconnected"]) || value.disconnected !== true) {
    throw new N4RunError("adapter_contract_invalid");
  }
}

function resultAssertions(assertions) {
  return assertions.map((assertion) => ({
    ...assertion,
    verdict: assertion.verdict === "ok" ? "ok" : "fail",
  }));
}

function assertScenario(context, info) {
  if (info.partyShapes.length !== 1 ||
      info.partyShapes[0] !== "4pc" ||
      info.assertionIds.join("\0") !== S5_ASSERTION_IDS.join("\0")) {
    throw new N4RunError("scenario_registry_invalid");
  }
  interruptionCap(context);
}

export async function run(context) {
  const scenario = "S5";
  const info = getScenarioContext(context, scenario);
  assertScenario(context, info);
  const host = assertHostAdapter(context);
  const tunnel = assertAdapter("TunnelController", context.adapters?.TunnelController);
  const clock = assertAdapter("Clock", context.adapters?.Clock);
  const capSeconds = interruptionCap(context);

  return runWithResources(context, async (resources) => {
    let tunnelOwned = false;
    let recoveryRequired = false;
    let recoveryProven = true;
    let recoveryWaitAttempted = false;
    let recoveryWaitFailed = false;
    let cleanupFailed = false;
    let deadlineMonotonic = capSeconds;
    let clientDropped = false;
    let outcome;
    let failure;
    try {
      tunnelOwned = true;
      const tunnelStart = await invokeAdapter(tunnel, "start", {
        host: context.cell.host,
        runId: runIdFor(context),
      });
      if (!isRecord(tunnelStart) || tunnelStart.started !== true) {
        throw new N4RunError("adapter_contract_invalid");
      }

      await beginHostSession(context, host, "4pc", resources);
      const lane = await requestLaneClient(
        context,
        scenario,
        "4pc",
        resources,
      );
      const before = privateHostSnapshot(await takeHostSnapshot(host));
      if (!before.healthy) throw new N4RunError("adapter_failed");
      const { acceptedRequestId, pendingRequestId } = acceptedWork(before);
      const interruption = {
        start: null,
        end: null,
        seconds: null,
        effective_cap_seconds: capSeconds,
        pid_identity_hash: null,
        target_checks: [],
        signal_sent: false,
        accepted_request_id: acceptedRequestId,
        pending_request_id: pendingRequestId,
        reconnect: null,
      };

      let targetOkay = true;
      let firstTarget = null;
      for (let observation = 1; observation <= 3; observation += 1) {
        const value = await invokeAdapter(tunnel, "companionStatus");
        const check = checkObservation(value, observation);
        interruption.target_checks.push(check);
        const target = { value, check };
        if (!value.ready || !positiveTarget(value, check)) {
          targetOkay = false;
          break;
        }
        if (firstTarget === null) {
          firstTarget = target;
          interruption.pid_identity_hash = check.identity_hash;
        } else if (!finishTargetCheck(firstTarget, target)) {
          targetOkay = false;
          break;
        }
      }

      if (targetOkay && firstTarget !== null &&
          interruption.target_checks.length === 3) {
        await dropClient(lane.client);
        clientDropped = true;
        interruption.start = await monotonic(clock);
        deadlineMonotonic = interruption.start + capSeconds;
        if (!Number.isFinite(deadlineMonotonic)) {
          throw new N4RunError("adapter_contract_invalid");
        }
        recoveryRequired = true;
        recoveryProven = false;
        const sent = await invokeAdapter(
          tunnel,
          "interruptOwnedCompanion",
          {
            maxSeconds: capSeconds,
            expectedIdentityHash: firstTarget.check.identity_hash,
          },
        );
        if (!exactKeys(sent, ["signalSent"]) ||
            typeof sent.signalSent !== "boolean") {
          throw new N4RunError("adapter_contract_invalid");
        }
        interruption.signal_sent = sent.signalSent;
      }

      if (recoveryRequired) {
        recoveryWaitAttempted = true;
        let recovered;
        try {
          recovered = await waitForRecovery(
            tunnel,
            clock,
            deadlineMonotonic,
          );
        } catch (error) {
          recoveryWaitFailed = true;
          throw error;
        }
        recoveryProven = recovered;
        if (!recovered) throw new N4RunError("recovery_unproven");
        interruption.end = await monotonic(clock);
        interruption.seconds = interruption.end - interruption.start;
      }

      const afterRecovery = privateHostSnapshot(await takeHostSnapshot(host));
      if (!afterRecovery.healthy) throw new N4RunError("adapter_failed");
      let after = afterRecovery;
      if (clientDropped) {
        const reconnectValue = await invokeAdapter(lane.client, "reconnect");
        interruption.reconnect = toReconnectObservation(reconnectValue);
        if (interruption.reconnect === null) {
          throw new N4RunError("adapter_contract_invalid");
        }
        after = privateHostSnapshot(await takeHostSnapshot(host));
      }
      if (!after.healthy) throw new N4RunError("adapter_failed");
      const evaluation = evaluateS5(
        before,
        after,
        interruption,
        context.manifest.caps.max_tunnel_interruption_seconds,
      );
      const evidence = await clientEvidence(lane.client, scenario, "4pc");
      outcome = [
        resultRow(
          context,
          scenario,
          "4pc",
          evidence,
          resultAssertions(evaluation.assertions),
          evaluation.failure_injection,
        ),
      ];
    } catch (error) {
      failure = error instanceof N4RunError
        ? error
        : new N4RunError("adapter_failed");
    } finally {
      if (tunnelOwned) {
        if (recoveryRequired &&
            !recoveryProven &&
            (!recoveryWaitAttempted || recoveryWaitFailed)) {
          try {
            recoveryWaitAttempted = true;
            recoveryProven = await waitForRecovery(
              tunnel,
              clock,
              deadlineMonotonic,
            );
          } catch {
            recoveryProven = false;
            cleanupFailed = true;
          }
        }
        try {
          await invokeAdapter(tunnel, "stopOwned");
        } catch {
          cleanupFailed = true;
        }
      }
    }
    if (cleanupFailed) {
      throw new N4RunError(
        recoveryProven ? "adapter_failed" : "recovery_unproven",
      );
    }
    if (failure) throw failure;
    if (recoveryRequired && !recoveryProven) {
      throw new N4RunError("recovery_unproven");
    }
    return outcome;
  });
}
