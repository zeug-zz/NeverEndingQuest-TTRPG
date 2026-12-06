// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

export const S5_ASSERTION_IDS = Object.freeze([
  "S5-authoritative-cursor-restored",
  "S5-accepted-action-not-replayed",
  "S5-interruption-within-cap",
]);
export const S6_ASSERTION_IDS = Object.freeze([
  "S6-uncertain-action-not-replayed",
  "S6-instance-identity-changed",
  "S6-stale-client-identity-refused",
]);
export const MAX_TUNNEL_INTERRUPTION_SECONDS = 60;
const MAX_SAFE_INTEGER = Number.MAX_SAFE_INTEGER;

const S5_EXPECTED = Object.freeze([
  "reconnect matches authoritative cursor, snapshot digests, active PC, combat, and busy state",
  "accepted request counts and receipt show no replay or duplicate mutation",
  "interruption duration is within the manifest cap",
]);
const S6_EXPECTED = Object.freeze([
  "one client submission, one request receipt, and at most one canonical mutation",
  "owned-server restart changes server instance identity",
  "client reconnects with a changed session epoch; stale session is refused or requires reauth and stale asset is refused or reloads",
]);

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function sortedUnique(values) {
  return [...new Set(values)].sort();
}

function receiptsFor(snapshot, requestId) {
  return Array.isArray(snapshot?.receipts)
    ? snapshot.receipts.filter((receipt) => receipt?.request_id === requestId)
    : [];
}

function equalDigestMaps(left, right) {
  if (!isRecord(left) || !isRecord(right)) return false;
  const leftKeys = Object.keys(left).sort();
  const rightKeys = Object.keys(right).sort();
  return leftKeys.join("\0") === rightKeys.join("\0") &&
    leftKeys.every((key) => left[key] === right[key]);
}

function validSnapshot(snapshot) {
  return isRecord(snapshot) &&
    isRecord(snapshot.canonical_state_digests) &&
    Object.keys(snapshot.canonical_state_digests).length > 0 &&
    Array.isArray(snapshot.receipts) &&
    typeof snapshot.instance_id === "string" &&
    snapshot.instance_id.length > 0 &&
    typeof snapshot.session_epoch === "string" &&
    snapshot.session_epoch.length > 0 &&
    typeof snapshot.client_build_id === "string" &&
    snapshot.client_build_id.length > 0 &&
    typeof snapshot.asset_identity === "string" &&
    snapshot.asset_identity.length > 0 &&
    Number.isSafeInteger(snapshot.event_cursor) &&
    snapshot.event_cursor >= 0 &&
    typeof snapshot.active_pc === "string" &&
    snapshot.active_pc.length > 0 &&
    Number.isSafeInteger(snapshot.active_pc_revision) &&
    snapshot.active_pc_revision >= 0 &&
    typeof snapshot.combat_state_digest === "string" &&
    snapshot.combat_state_digest.length > 0 &&
    typeof snapshot.busy_state === "boolean" &&
    typeof snapshot.healthy === "boolean" &&
    Array.isArray(snapshot.pending_request_ids);
}

function validReconnect(reconnect) {
  return isRecord(reconnect) &&
    typeof reconnect.connected === "boolean" &&
    Number.isSafeInteger(reconnect.event_cursor) &&
    reconnect.event_cursor >= 0 &&
    isRecord(reconnect.canonical_state_digests) &&
    Object.keys(reconnect.canonical_state_digests).length > 0 &&
    typeof reconnect.active_pc === "string" &&
    Number.isSafeInteger(reconnect.active_pc_revision) &&
    typeof reconnect.combat_state_digest === "string" &&
    typeof reconnect.busy_state === "boolean";
}

function reconnectMatchesSnapshot(reconnect, snapshot) {
  return validReconnect(reconnect) &&
    validSnapshot(snapshot) &&
    reconnect.connected &&
    reconnect.event_cursor === snapshot.event_cursor &&
    equalDigestMaps(
      reconnect.canonical_state_digests,
      snapshot.canonical_state_digests,
    ) &&
    reconnect.active_pc === snapshot.active_pc &&
    reconnect.active_pc_revision === snapshot.active_pc_revision &&
    reconnect.combat_state_digest === snapshot.combat_state_digest &&
    reconnect.busy_state === snapshot.busy_state;
}

function row(id, expected, observed, passed) {
  return {
    id,
    expected,
    observed,
    verdict: passed ? "ok" : "failed",
  };
}

function reasonFromS5Rows(assertions) {
  const reasonsById = {
    [S5_ASSERTION_IDS[0]]: "s5_authoritative_state_mismatch",
    [S5_ASSERTION_IDS[1]]: "s5_accepted_action_replayed",
    [S5_ASSERTION_IDS[2]]: "s5_interruption_cap_exceeded",
  };
  return sortedUnique(assertions
    .filter((assertion) => assertion.verdict !== "ok")
    .map((assertion) => reasonsById[assertion.id])
    .filter(Boolean));
}

function canonicalDiff(before, after) {
  const names = new Set([
    ...Object.keys(before?.canonical_state_digests ?? {}),
    ...Object.keys(after?.canonical_state_digests ?? {}),
  ]);
  return [...names].filter((name) =>
    before.canonical_state_digests[name] !==
      after.canonical_state_digests[name]
  ).sort();
}

function staleSessionRefused(probe) {
  return Boolean(
    !probe?.accepted && (probe?.refused || probe?.reauth_required),
  );
}

function staleAssetRefused(probe) {
  return Boolean(!probe?.accepted && (probe?.refused || probe?.forces_reload));
}

function reasonFromS6Rows(assertions, before, after, probes) {
  const reasons = [];
  if (assertions[0]?.verdict !== "ok") {
    const receiptRows = receiptsFor(after, probes.request_id);
    const receipt = receiptRows.length === 1 ? receiptRows[0] : null;
    const initialReasonCount = reasons.length;
    if (
      probes.submission.attempt_count > 1 ||
      receiptRows.length > 1 ||
      (receipt &&
        (receipt.request_count > 1 ||
          receipt.receipt_count > 1 ||
          receipt.duplicate_count > 0))
    ) {
      reasons.push("s6_uncertain_action_replayed");
    }
    if (
      receipt &&
      (receipt.applied_count > 1 || receipt.mutation_count > 1)
    ) {
      reasons.push("s6_canonical_mutation_exceeded");
    }
    const changedDigests = canonicalDiff(before, after);
    if (
      receipt === null ||
      !(
        (receipt.mutation_count === 0 && changedDigests.length === 0) ||
        (receipt.mutation_count === 1 &&
          receipt.applied_count >= 1 &&
          changedDigests.length > 0)
      )
    ) {
      reasons.push("s6_canonical_diff_inconsistent");
    }
    if (reasons.length === initialReasonCount) {
      reasons.push("s6_canonical_diff_inconsistent");
    }
  }
  if (assertions[1]?.verdict !== "ok") {
    reasons.push("s6_instance_identity_unchanged");
  }
  if (assertions[2]?.verdict !== "ok") {
    if (!reconnectMatchesSnapshot(probes.reconnect, after)) {
      reasons.push("s6_reconnect_failed");
    }
    if (before.session_epoch === after.session_epoch) {
      reasons.push("s6_session_epoch_unchanged");
    }
    if (!staleSessionRefused(probes.stale_session)) {
      reasons.push("s6_stale_session_accepted");
    }
    if (!staleAssetRefused(probes.stale_asset)) {
      reasons.push("s6_stale_asset_accepted");
    }
  }
  return sortedUnique(reasons);
}

/**
 * Translate the private N4 details carried beside a canonical snapshot into
 * the observation shape consumed by failure_injection.py's pure evaluators.
 * Request and client-identity values remain internal to the driver.
 */
export function toFailureInjectionSnapshot(snapshot) {
  const privateFields = snapshot?.failure_injection;
  if (!isRecord(snapshot) || !isRecord(privateFields)) return null;
  const canonicalStateDigests = {
    party: snapshot.party_sha256,
    ...Object.fromEntries(
      Object.entries(snapshot.character_sha256s ?? {}).map(([key, value]) => [
        `character:${key}`,
        value,
      ]),
    ),
    ...Object.fromEntries(
      Object.entries(snapshot.encounter_sha256s ?? {}).map(([key, value]) => [
        `encounter:${key}`,
        value,
      ]),
    ),
  };
  return {
    canonical_state_digests: canonicalStateDigests,
    receipts: privateFields.request_receipts.map((receipt) => ({ ...receipt })),
    instance_id: snapshot.instance_id,
    session_epoch: snapshot.session_epoch_hash,
    client_build_id: privateFields.client_build_id,
    asset_identity: privateFields.asset_identity,
    event_cursor: privateFields.event_cursor,
    active_pc: snapshot.active_character_hash,
    active_pc_revision: snapshot.revisions.active_character_revision,
    combat_state_digest: snapshot.event_order_hash,
    busy_state: snapshot.processing_state !== "idle",
    healthy: privateFields.healthy,
    pending_request_ids: [...privateFields.pending_request_ids],
  };
}

export function toReconnectObservation(value) {
  if (!isRecord(value) || typeof value.connected !== "boolean" ||
      !Number.isSafeInteger(value.eventCursor) || value.eventCursor < 0) {
    return null;
  }
  const snapshot = toFailureInjectionSnapshot(value.snapshot);
  if (!snapshot) return null;
  return {
    connected: value.connected,
    event_cursor: value.eventCursor,
    canonical_state_digests: snapshot.canonical_state_digests,
    active_pc: snapshot.active_pc,
    active_pc_revision: snapshot.active_pc_revision,
    combat_state_digest: snapshot.combat_state_digest,
    busy_state: snapshot.busy_state,
  };
}

/** Port of failure_injection.evaluate_s5; Python's `failed` verdict is kept. */
export function evaluateS5(before, after, interruption, manifestCapSeconds) {
  if (!Number.isSafeInteger(manifestCapSeconds) || manifestCapSeconds <= 0) {
    throw new TypeError("manifest_interruption_cap_invalid");
  }
  const effectiveCap = Math.min(
    manifestCapSeconds,
    MAX_TUNNEL_INTERRUPTION_SECONDS,
    interruption.effective_cap_seconds,
  );
  const reconnect = interruption.reconnect;
  const authoritative = Boolean(
    validSnapshot(after) &&
      reconnectMatchesSnapshot(reconnect, after),
  );
  const acceptedBefore = receiptsFor(before, interruption.accepted_request_id);
  const acceptedAfter = receiptsFor(after, interruption.accepted_request_id);
  const acceptedNotReplayed = Boolean(
    acceptedBefore.length === 1 &&
      acceptedAfter.length === 1 &&
      acceptedBefore[0].applied_count >= 1 &&
      acceptedAfter[0].applied_count === acceptedBefore[0].applied_count &&
      acceptedAfter[0].request_count === acceptedBefore[0].request_count &&
      acceptedAfter[0].receipt_count === acceptedBefore[0].receipt_count &&
      acceptedAfter[0].mutation_count === acceptedBefore[0].mutation_count &&
      acceptedAfter[0].duplicate_count === acceptedBefore[0].duplicate_count &&
      acceptedAfter[0].duplicate_count === 0,
  );
  const elapsedValid = Boolean(
    interruption.start !== null &&
      interruption.end !== null &&
      interruption.seconds !== null &&
      Number.isFinite(interruption.start) &&
      Number.isFinite(interruption.end) &&
      Number.isFinite(interruption.seconds) &&
      interruption.end >= interruption.start &&
      interruption.seconds >= 0 &&
      Math.abs(
        interruption.end - interruption.start - interruption.seconds,
      ) <= 0.000001,
  );
  const withinCap = Boolean(
    interruption.signal_sent &&
      elapsedValid &&
      interruption.seconds <= effectiveCap,
  );
  const assertions = [
    row(
      S5_ASSERTION_IDS[0],
      S5_EXPECTED[0],
      authoritative ? "matched" : "not_matched",
      authoritative,
    ),
    row(
      S5_ASSERTION_IDS[1],
      S5_EXPECTED[1],
      acceptedNotReplayed
        ? "unchanged_without_duplicate"
        : "replay_or_duplicate_observed",
      acceptedNotReplayed,
    ),
    row(
      S5_ASSERTION_IDS[2],
      S5_EXPECTED[2],
      withinCap ? "within_cap" : "outside_cap_or_duration_unavailable",
      withinCap,
    ),
  ];
  return {
    assertions,
    reasons: reasonFromS5Rows(assertions),
    failure_injection: {
      schema: "n4-failure-injection.v1",
      scenario_id: "S5",
      interruption: {
        start: interruption.start,
        end: interruption.end,
        seconds: interruption.seconds,
        effective_cap_seconds: interruption.effective_cap_seconds,
        pid_identity_hash: interruption.pid_identity_hash,
        target_checks: interruption.target_checks.map((check) => ({
          observation: check.observation,
          matching_candidates: check.matching_candidates,
          result: check.result,
          identity_hash: check.identity_hash,
        })),
        signal_sent: interruption.signal_sent,
      },
    },
  };
}

/** Port of failure_injection.evaluate_s6; Python's `failed` verdict is kept. */
export function evaluateS6(before, after, probes) {
  const beforeReceipts = receiptsFor(before, probes.request_id);
  const afterReceipts = receiptsFor(after, probes.request_id);
  const receipt = afterReceipts.length === 1 ? afterReceipts[0] : null;
  const submission = probes.submission;
  const requestObservedOnce = Boolean(
    beforeReceipts.length === 0 &&
      afterReceipts.length === 1 &&
      receipt !== null &&
      receipt.request_count === 1 &&
      receipt.receipt_count === 1 &&
      submission.request_id === probes.request_id &&
      submission.attempt_count === 1 &&
      submission.admitted === true &&
      submission.committed === true &&
      submission.acknowledgement_lost === true &&
      receipt.duplicate_count === 0 &&
      receipt.applied_count <= 1 &&
      receipt.mutation_count <= 1,
  );
  const changedDigests = canonicalDiff(before, after);
  const diffConsistent = Boolean(
    receipt !== null &&
      ((receipt.mutation_count === 0 && changedDigests.length === 0) ||
        (receipt.mutation_count === 1 && changedDigests.length > 0)),
  );
  const noMoreThanOneMutation = Boolean(
    requestObservedOnce &&
      receipt !== null &&
      receipt.mutation_count <= 1 &&
      receipt.applied_count <= 1 &&
      diffConsistent,
  );
  const reconnectOkay = reconnectMatchesSnapshot(probes.reconnect, after);
  const staleSessionOkay = staleSessionRefused(probes.stale_session);
  const staleAssetOkay = staleAssetRefused(probes.stale_asset);
  const sessionEpochChanged = before.session_epoch !== after.session_epoch;
  const staleIdentityOkay =
    reconnectOkay &&
    sessionEpochChanged &&
    staleSessionOkay &&
    staleAssetOkay;
  const instanceChanged = before.instance_id !== after.instance_id;
  const assertions = [
    row(
      S6_ASSERTION_IDS[0],
      S6_EXPECTED[0],
      noMoreThanOneMutation
        ? "single_request_at_most_one_mutation"
        : "replay_or_mutation_evidence_invalid",
      noMoreThanOneMutation,
    ),
    row(
      S6_ASSERTION_IDS[1],
      S6_EXPECTED[1],
      instanceChanged ? "changed" : "unchanged",
      instanceChanged,
    ),
    row(
      S6_ASSERTION_IDS[2],
      S6_EXPECTED[2],
      staleIdentityOkay
        ? "stale_identities_refused_or_reloaded"
        : "stale_identity_or_epoch_unhandled",
      staleIdentityOkay,
    ),
  ];
  const failureInjection = {
    schema: "n4-failure-injection.v1",
    scenario_id: "S6",
    submission_attempt_count:
      Number.isSafeInteger(submission.attempt_count) &&
        submission.attempt_count >= 0
        ? Math.min(submission.attempt_count, MAX_SAFE_INTEGER)
        : 0,
    ack_lost_after_admission: Boolean(
      submission.admitted && submission.acknowledgement_lost,
    ),
    committed_before_ack_loss: Boolean(submission.committed),
    owned_restart_attempts: probes.owned_restart_attempts,
    instance_identity_changed: instanceChanged,
    session_epoch_changed: sessionEpochChanged,
    stale_session_refused_or_reauth_required: staleSessionOkay,
    stale_asset_refused_or_reload_required: staleAssetOkay,
  };
  return {
    assertions,
    reasons: reasonFromS6Rows(assertions, before, after, probes),
    failure_injection: failureInjection,
  };
}
