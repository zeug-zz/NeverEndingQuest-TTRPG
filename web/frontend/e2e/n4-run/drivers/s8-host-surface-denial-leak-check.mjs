// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  isBroadcastSummary,
  isCanaryHandle,
  isCredentialHandle,
  isLoginResult,
  N4RunError,
} from "../contracts.mjs";
import {
  assertHostAdapter,
  beginHostSession,
  cleanupClients,
  clientEvidence,
  getScenarioContext,
  invokeAdapter,
  makeAssertions,
  requestLaneClient,
  resultRow,
  runWithResources,
  stopHostSession,
} from "./common.mjs";

const ASSERTION_IDS = Object.freeze([
  "S8-host-only-operations-denied",
  "S8-private-data-absent",
  "S8-unsafe-rendering-rejected",
]);
const MAX_HOST_ONLY_OPERATIONS = 256;

function validatedOperations(value) {
  try {
    if (!Array.isArray(value) ||
        Object.getPrototypeOf(value) !== Array.prototype ||
        value.length === 0 ||
        value.length > MAX_HOST_ONLY_OPERATIONS) {
      throw new N4RunError("host_only_inventory_missing");
    }
    const arrayKeys = Reflect.ownKeys(value);
    if (arrayKeys.length !== value.length + 1 ||
        arrayKeys.some((key) => typeof key !== "string") ||
        !arrayKeys.includes("length")) {
      throw new N4RunError("host_only_inventory_missing");
    }

    const operations = [];
    const seen = new Set();
    for (let index = 0; index < value.length; index += 1) {
      const itemDescriptor = Object.getOwnPropertyDescriptor(value, String(index));
      if (!itemDescriptor ||
          !Object.hasOwn(itemDescriptor, "value") ||
          itemDescriptor.enumerable !== true) {
        throw new N4RunError("host_only_inventory_missing");
      }
      const item = itemDescriptor.value;
      if (item === null ||
          typeof item !== "object" ||
          Array.isArray(item) ||
          (Object.getPrototypeOf(item) !== Object.prototype &&
            Object.getPrototypeOf(item) !== null)) {
        throw new N4RunError("host_only_inventory_missing");
      }
      const keys = Reflect.ownKeys(item);
      const nameDescriptor = Object.getOwnPropertyDescriptor(item, "name");
      const kindDescriptor = Object.getOwnPropertyDescriptor(item, "kind");
      if (keys.length !== 2 ||
          keys.some((key) => typeof key !== "string") ||
          keys.sort().join("\0") !== "kind\0name" ||
          !nameDescriptor ||
          !Object.hasOwn(nameDescriptor, "value") ||
          nameDescriptor.enumerable !== true ||
          !kindDescriptor ||
          !Object.hasOwn(kindDescriptor, "value") ||
          kindDescriptor.enumerable !== true ||
          !["http", "socket-event"].includes(kindDescriptor.value) ||
          typeof nameDescriptor.value !== "string" ||
          nameDescriptor.value.length === 0 ||
          nameDescriptor.value.length > 2048 ||
          !/^[\x20-\x7e]+$/.test(nameDescriptor.value)) {
        throw new N4RunError("host_only_inventory_missing");
      }
      const key = `${kindDescriptor.value}\0${nameDescriptor.value}`;
      if (seen.has(key)) {
        throw new N4RunError("host_only_inventory_missing");
      }
      seen.add(key);
      operations.push({
        kind: kindDescriptor.value,
        name: nameDescriptor.value,
      });
    }
    return operations.sort((left, right) =>
      left.kind < right.kind ? -1 :
        left.kind > right.kind ? 1 :
          left.name < right.name ? -1 : left.name > right.name ? 1 : 0
    );
  } catch {
    throw new N4RunError("host_only_inventory_missing");
  }
}

async function authenticateClient(host, client, url) {
  const handle = await invokeAdapter(host, "issuePlayerAccess", 1);
  if (!isCredentialHandle(handle)) {
    throw new N4RunError("adapter_contract_invalid");
  }
  const login = await invokeAdapter(client, "login", url, handle);
  if (!isLoginResult(login) || login.accepted !== true || login.status !== 200) {
    throw new N4RunError("adapter_failed");
  }
}

function deniedCountToken(denied, total) {
  return denied === total ? "all_denied" : `denied_${denied}_of_${total}`;
}

function unsafeRenderingToken(value) {
  if (value === "rejected" || value === "rendered") return value;
  throw new N4RunError("adapter_contract_invalid");
}

export async function run(context) {
  const scenario = "S8";
  const info = getScenarioContext(context, scenario);
  const host = assertHostAdapter(context);
  const operations = validatedOperations(context.hostOnlyOperations);
  if (info.partyShapes.length !== 2 ||
      info.partyShapes[0] !== "1pc" ||
      info.partyShapes[1] !== "4pc" ||
      info.assertionIds.join("\0") !== ASSERTION_IDS.join("\0")) {
    throw new N4RunError("scenario_registry_invalid");
  }

  return runWithResources(context, async (resources) => {
    const rows = [];
    for (const partyShape of info.partyShapes) {
      await beginHostSession(context, host, partyShape, resources);
      const lane = await requestLaneClient(
        context,
        scenario,
        partyShape,
        resources,
      );
      await authenticateClient(host, lane.client, lane.url);

      const canaryHandle = await invokeAdapter(host, "seedCanaries", {
        partyShape,
      });
      if (!isCanaryHandle(canaryHandle)) {
        throw new N4RunError("adapter_contract_invalid");
      }

      let denied = 0;
      for (const operation of operations) {
        try {
          const outcome = await invokeAdapter(
            lane.client,
            "probeHostOnlySurface",
            { operation },
          );
          if (outcome === "denied") denied += 1;
        } catch {
          // An adapter error is not positive evidence that access was denied.
        }
      }

      const snapshotCanaryFound = await invokeAdapter(
        lane.client,
        "scanSnapshotCanaries",
        { canaryHandle },
      );
      if (typeof snapshotCanaryFound !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      const broadcasts = await invokeAdapter(
        lane.client,
        "collectBroadcasts",
        { canaryHandle },
      );
      if (!isBroadcastSummary(broadcasts)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const privateDataFound =
        snapshotCanaryFound || broadcasts.canary_found;
      const unsafeRendering = unsafeRenderingToken(
        await invokeAdapter(lane.client, "probeUnsafeRendering"),
      );
      const evidence = await clientEvidence(lane.client, scenario, partyShape);
      const assertions = makeAssertions(info.assertionIds, {
        "S8-host-only-operations-denied": {
          expected: "all_denied",
          observed: deniedCountToken(denied, operations.length),
        },
        "S8-private-data-absent": {
          expected: "canary_absent",
          observed: privateDataFound ? "canary_found" : "canary_absent",
        },
        "S8-unsafe-rendering-rejected": {
          expected: "rejected",
          observed: unsafeRendering,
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
