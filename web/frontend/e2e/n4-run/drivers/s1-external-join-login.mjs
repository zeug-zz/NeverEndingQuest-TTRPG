// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { N4RunError } from "../contracts.mjs";
import {
  assertCredentialHandle,
  assertHostAdapter,
  assertLoginResult,
  beginHostSession,
  canonicalSnapshotEqual,
  clientEvidence,
  gameplayStateUnchanged,
  getScenarioContext,
  makeAssertions,
  requestLaneClient,
  resultRow,
  runWithResources,
  takeClientSnapshot,
  takeHostSnapshot,
} from "./common.mjs";

export async function run(context) {
  const scenario = "S1";
  const info = getScenarioContext(context, scenario);
  const host = assertHostAdapter(context);
  if (info.partyShapes.length !== 1 || info.partyShapes[0] !== "1pc") {
    throw new N4RunError("scenario_registry_invalid");
  }

  return runWithResources(context, async (resources) => {
    const partyShape = info.partyShapes[0];
    await beginHostSession(context, host, partyShape, resources);
    const lane = await requestLaneClient(
      context,
      scenario,
      partyShape,
      resources,
    );
    const invalidHandle = assertCredentialHandle(
      await host.issueInvalidAccess(),
    );
    const validHandle = assertCredentialHandle(
      await host.issuePlayerAccess(1),
    );
    const beforeLogin = await takeHostSnapshot(host);
    const invalidLogin = assertLoginResult(
      await lane.client.login(lane.url, invalidHandle),
    );
    const validLogin = assertLoginResult(
      await lane.client.login(lane.url, validHandle),
    );
    const clientSnapshot = await takeClientSnapshot(lane.client);
    const afterLogin = await takeHostSnapshot(host);
    const evidence = await clientEvidence(lane.client, scenario, partyShape);

    const assertions = makeAssertions(info.assertionIds, {
      "S1-invalid-login-rejected": {
        expected: "rejected_401",
        observed: invalidLogin.accepted === false && invalidLogin.status === 401
          ? "rejected_401"
          : "not_rejected_401",
      },
      "S1-valid-login-accepted": {
        expected: "accepted_200",
        observed: validLogin.accepted === true && validLogin.status === 200
          ? "accepted_200"
          : "not_accepted_200",
      },
      "S1-session-epoch-current": {
        expected: "current",
        observed:
          clientSnapshot.session_epoch_hash === afterLogin.session_epoch_hash &&
            clientSnapshot.instance_id === afterLogin.instance_id
            ? "current"
            : "stale",
      },
      "S1-canonical-snapshot-matches": {
        expected: "match_without_mutation",
        observed:
          canonicalSnapshotEqual(clientSnapshot, afterLogin) &&
            gameplayStateUnchanged(beforeLogin, afterLogin)
            ? "match_without_mutation"
            : "mismatch_or_mutated",
      },
    });
    return [
      resultRow(context, scenario, partyShape, evidence, assertions),
    ];
  });
}
