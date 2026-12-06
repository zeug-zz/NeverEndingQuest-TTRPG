// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  isAbsolute,
  join,
  relative,
  resolve,
  sep,
} from "node:path";
import {
  isCanaryHandle,
  isCanonicalSnapshot,
  isCredentialHandle,
  isSubmissionReceipt,
  N4RunError,
} from "../contracts.mjs";
import { assertLivePorts } from "./ports.contract.mjs";

const N4_HOST_PORT = 8360;
const N4_PLAYER_PORT = 8370;
const SANDBOX_RELATIVE_PATH = "tmp/combat_capture";
const HOST_LANES = new Set(["linux-arm64", "macos-arm64"]);
const RUN_ID_PATTERN =
  /^n4-20\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])T(?:[01]\d|2[0-3])[0-5]\d[0-5]\dZ-[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/;
const DIGEST_PATTERN = /^[a-f0-9]{64}$/;

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function exactKeys(value, keys) {
  return isRecord(value) &&
    Reflect.ownKeys(value).length === keys.length &&
    Reflect.ownKeys(value).every((key) => typeof key === "string") &&
    [...Reflect.ownKeys(value)].sort().join("\0") === [...keys].sort().join("\0");
}

function safePrintable(value, max = 256) {
  return typeof value === "string" &&
    value.length > 0 &&
    value.length <= max &&
    /^[\x20-\x7e]+$/.test(value);
}

function isUnderAbsoluteTmp(path) {
  const normalized = resolve(path);
  return normalized === "/tmp" || normalized.startsWith(`/tmp${sep}`);
}

function assertRepositoryRoot(repositoryRoot) {
  if (typeof repositoryRoot !== "string" ||
      !isAbsolute(repositoryRoot) ||
      isUnderAbsoluteTmp(repositoryRoot) ||
      resolve(repositoryRoot) !== repositoryRoot ||
      repositoryRoot.split(sep).includes("..")) {
    throw new N4RunError("evidence_path_invalid");
  }
  return repositoryRoot;
}

/**
 * Lexical guard for the only allowed N4 runtime tree. Real-path/symlink checks
 * are performed through HostPort.inspectPath before preparation and startup.
 *
 * @param {string} repositoryRoot
 * @param {string} candidate
 * @returns {string}
 */
export function assertN4SandboxPath(repositoryRoot, candidate = SANDBOX_RELATIVE_PATH) {
  const root = assertRepositoryRoot(repositoryRoot);
  if (candidate !== SANDBOX_RELATIVE_PATH ||
      candidate.startsWith("/") ||
      candidate.split(/[\\/]/).some((part) =>
        part === "." || part === ".." || part === ""
      )) {
    throw new N4RunError("evidence_path_invalid");
  }
  const expected = resolve(root, SANDBOX_RELATIVE_PATH);
  const rel = relative(root, expected);
  if (rel !== SANDBOX_RELATIVE_PATH ||
      rel === "" ||
      rel === ".." ||
      rel.startsWith(`..${sep}`) ||
      isAbsolute(rel) ||
      isUnderAbsoluteTmp(expected)) {
    throw new N4RunError("evidence_path_invalid");
  }
  return expected;
}

function validPathInfo(value, expectedPath, { mustExist = false, directory = false } = {}) {
  if (!exactKeys(value, ["exists", "isDirectory", "isSymlink", "realPath"]) ||
      typeof value.exists !== "boolean" ||
      typeof value.isDirectory !== "boolean" ||
      typeof value.isSymlink !== "boolean" ||
      (value.realPath !== null && typeof value.realPath !== "string") ||
      value.isSymlink ||
      (mustExist && !value.exists) ||
      (directory && value.exists && !value.isDirectory) ||
      (value.exists && value.realPath !== expectedPath) ||
      (!value.exists && value.realPath !== null)) {
    return false;
  }
  return true;
}

function validFixture(result, fixtureId) {
  return exactKeys(result, ["fixtureId", "seedSha256", "sandboxRoot"]) &&
    result.fixtureId === fixtureId &&
    DIGEST_PATTERN.test(result.seedSha256) &&
    result.sandboxRoot === SANDBOX_RELATIVE_PATH;
}

function validPidList(pids, { allowEmpty = false } = {}) {
  return Array.isArray(pids) &&
    pids.length <= 16 &&
    (allowEmpty || pids.length > 0) &&
    pids.every((pid) => Number.isSafeInteger(pid) && pid > 0) &&
    new Set(pids).size === pids.length;
}

function samePidSet(left, right) {
  return left.length === right.length &&
    left.every((pid) => right.includes(pid));
}

function validTeardownInspection(result) {
  return exactKeys(result, [
    "port_8360_free",
    "port_8370_free",
    "port_8357_touched",
  ]) &&
    typeof result.port_8360_free === "boolean" &&
    typeof result.port_8370_free === "boolean" &&
    typeof result.port_8357_touched === "boolean";
}

function assertHostLane(host) {
  if (!HOST_LANES.has(host)) throw new N4RunError("adapter_contract_invalid");
}

function assertCredential(value) {
  if (!isCredentialHandle(value)) throw new N4RunError("adapter_contract_invalid");
  return value;
}

function assertCanary(value) {
  if (!isCanaryHandle(value)) throw new N4RunError("adapter_contract_invalid");
  return value;
}

/**
 * Adapt the injected host port while enforcing the fixed project-local
 * Capture_Arena path, venv interpreter, browser policy, and N4 listener ports.
 *
 * @param {{ports: object, repositoryRoot: string}} options
 * @returns {object}
 */
export function createHostController({ ports, repositoryRoot } = {}) {
  const checkedPorts = assertLivePorts(ports);
  const root = assertRepositoryRoot(repositoryRoot);
  const sandboxRoot = assertN4SandboxPath(root);
  const pythonPath = resolve(root, ".venv", "bin", "python");
  const hostPort = checkedPorts.HostPort;
  let prepared = false;
  let started = false;
  let sharingStarted = false;
  let ownedInstanceId = null;
  let ownedPids = new Set();
  let provenStop = null;
  let teardownUnproven = false;
  let currentHost = null;

  const assertSandboxPath = async () => {
    const tmpRoot = join(root, "tmp");
    const paths = [
      { path: root, mustExist: true, directory: true },
      { path: tmpRoot, mustExist: true, directory: true },
      { path: sandboxRoot, mustExist: false, directory: true },
    ];
    for (const item of paths) {
      const inspected = await hostPort.inspectPath({ path: item.path });
      if (!validPathInfo(inspected, item.path, {
        mustExist: item.mustExist,
        directory: item.directory,
      })) {
        throw new N4RunError("evidence_path_invalid");
      }
    }
  };

  const requireStarted = () => {
    if (!prepared || !started || !safePrintable(ownedInstanceId) ||
        !HOST_LANES.has(currentHost)) {
      throw new N4RunError("adapter_contract_invalid");
    }
  };

  return Object.freeze({
    async prepareIsolatedCopy(request) {
      if (!exactKeys(request, ["runId", "host", "partyShape", "fixtureId"]) ||
          typeof request.runId !== "string" ||
          !RUN_ID_PATTERN.test(request.runId) ||
          !["1pc", "4pc"].includes(request.partyShape) ||
          !safePrintable(request.fixtureId)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      assertHostLane(request.host);
      if (started || ownedPids.size > 0 || teardownUnproven) {
        throw new N4RunError("adapter_contract_invalid");
      }
      await assertSandboxPath();
      prepared = false;
      started = false;
      sharingStarted = false;
      ownedPids = new Set();
      provenStop = null;
      teardownUnproven = false;
      currentHost = request.host;
      const result = await hostPort.prepareIsolatedCopy({
        ...request,
        repositoryRoot: root,
        sandboxRoot,
        sandboxRelativePath: SANDBOX_RELATIVE_PATH,
        pythonPath,
        hostPort: N4_HOST_PORT,
        playerPort: N4_PLAYER_PORT,
        openBrowser: false,
      });
      if (!validFixture(result, request.fixtureId)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const verified = await hostPort.inspectPath({ path: sandboxRoot });
      if (!validPathInfo(verified, sandboxRoot, {
        mustExist: true,
        directory: true,
      })) {
        throw new N4RunError("evidence_path_invalid");
      }
      prepared = true;
      return Object.freeze({
        fixtureId: result.fixtureId,
        seedSha256: result.seedSha256,
      });
    },

    async start(request) {
      if (!exactKeys(request, ["host", "port", "openBrowser"]) ||
          request.port !== N4_HOST_PORT ||
          request.openBrowser !== false ||
          !prepared ||
          started ||
          ownedPids.size > 0 ||
          teardownUnproven) {
        throw new N4RunError("adapter_contract_invalid");
      }
      assertHostLane(request.host);
      if (request.host !== currentHost) {
        throw new N4RunError("adapter_contract_invalid");
      }
      await assertSandboxPath();
      const result = await hostPort.spawn({
        host: request.host,
        sandboxRoot,
        sandboxRelativePath: SANDBOX_RELATIVE_PATH,
        pythonPath,
        hostPort: N4_HOST_PORT,
        playerPort: N4_PLAYER_PORT,
        openBrowser: false,
        env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
      });
      if (!exactKeys(result, ["instanceId", "pids"]) ||
          !safePrintable(result.instanceId) ||
          !validPidList(result.pids)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      ownedInstanceId = result.instanceId;
      ownedPids = new Set(result.pids);
      provenStop = null;
      started = true;
      return Object.freeze({ instanceId: result.instanceId });
    },

    async startSharing(request) {
      if (!exactKeys(request, ["host"]) || request.host !== currentHost) {
        throw new N4RunError("adapter_contract_invalid");
      }
      requireStarted();
      const result = await hostPort.startSharing({
        host: request.host,
        sandboxRoot,
        instanceId: ownedInstanceId,
      });
      if (!exactKeys(result, ["laneId"]) || !safePrintable(result.laneId)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      sharingStarted = true;
      return Object.freeze({ laneId: result.laneId });
    },

    async issuePlayerAccess(slot) {
      requireStarted();
      if (!Number.isSafeInteger(slot) || slot < 1 || slot > 8) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return assertCredential(await hostPort.issuePlayerAccess({
        slot,
        host: currentHost,
        sandboxRoot,
        instanceId: ownedInstanceId,
      }));
    },

    async issueInvalidAccess() {
      requireStarted();
      return assertCredential(await hostPort.issueInvalidAccess({
        host: currentHost,
        sandboxRoot,
        instanceId: ownedInstanceId,
      }));
    },

    async seedCanaries(request) {
      requireStarted();
      if (!exactKeys(request, ["partyShape"]) ||
          !["1pc", "4pc"].includes(request.partyShape)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return assertCanary(await hostPort.seedCanaries({
        ...request,
        host: currentHost,
        sandboxRoot,
        instanceId: ownedInstanceId,
      }));
    },

    async snapshot() {
      requireStarted();
      const result = await hostPort.snapshot({
        host: currentHost,
        sandboxRoot,
        instanceId: ownedInstanceId,
      });
      if (!isCanonicalSnapshot(result)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return result;
    },

    async submitHostAction(request) {
      requireStarted();
      if (!exactKeys(request, ["action", "requestId"]) ||
          !safePrintable(request.action, 4096) ||
          !safePrintable(request.requestId, 128)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = await hostPort.submitHostAction({
        ...request,
        host: currentHost,
        sandboxRoot,
        instanceId: ownedInstanceId,
      });
      if (!isSubmissionReceipt(result)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      return result;
    },

    async revokeSharing() {
      if (!sharingStarted) return true;
      const revoked = await hostPort.revokeSharing({
        host: currentHost,
        sandboxRoot,
        instanceId: ownedInstanceId,
      });
      if (typeof revoked !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      if (revoked) sharingStarted = false;
      return revoked;
    },

    async restartOwnedServer() {
      requireStarted();
      const priorPids = [...ownedPids];
      const result = await hostPort.restartOwnedServer({
        host: currentHost,
        sandboxRoot,
        pythonPath,
        hostPort: N4_HOST_PORT,
        playerPort: N4_PLAYER_PORT,
        openBrowser: false,
        env: Object.freeze({ NEQ_OPEN_BROWSER: "0" }),
        instanceId: ownedInstanceId,
        ownedPids: priorPids,
      });
      if (!exactKeys(result, ["instanceId", "pids", "stoppedPids"]) ||
          !safePrintable(result.instanceId) ||
          result.instanceId === ownedInstanceId ||
          !validPidList(result.pids) ||
          !validPidList(result.stoppedPids, { allowEmpty: true }) ||
          !samePidSet(result.stoppedPids, priorPids) ||
          result.pids.some((pid) => priorPids.includes(pid))) {
        throw new N4RunError("adapter_contract_invalid");
      }
      ownedInstanceId = result.instanceId;
      ownedPids = new Set(result.pids);
      provenStop = null;
      return Object.freeze({ instanceId: ownedInstanceId });
    },

    async cutAckNextSubmission() {
      requireStarted();
      const result = await hostPort.cutAckNextSubmission({
        host: currentHost,
        sandboxRoot,
        instanceId: ownedInstanceId,
      });
      if (!exactKeys(result, ["cut"]) || typeof result.cut !== "boolean") {
        throw new N4RunError("adapter_contract_invalid");
      }
      return result;
    },

    async stopOwned() {
      if (provenStop !== null) {
        return Object.freeze({ ...provenStop });
      }

      let allStopsProven = true;
      for (const pid of [...ownedPids]) {
        let result;
        try {
          result = await hostPort.kill({
            host: currentHost,
            sandboxRoot,
            instanceId: ownedInstanceId,
            pid,
          });
        } catch {
          allStopsProven = false;
          continue;
        }
        if (!exactKeys(result, ["stopped"]) ||
            typeof result.stopped !== "boolean") {
          allStopsProven = false;
          continue;
        }
        if (result.stopped) {
          ownedPids.delete(pid);
        } else {
          allStopsProven = false;
        }
      }

      const inspection = await hostPort.inspectTeardown({
        host: currentHost,
        sandboxRoot,
        instanceId: ownedInstanceId,
        ports: [N4_HOST_PORT, N4_PLAYER_PORT],
        forbiddenPorts: [8357],
      });
      if (!validTeardownInspection(inspection)) {
        throw new N4RunError("adapter_contract_invalid");
      }
      if (inspection.port_8357_touched) {
        throw new N4RunError("adapter_contract_invalid");
      }
      const result = {
        stopped: allStopsProven && ownedPids.size === 0,
        port_8360_free: inspection.port_8360_free,
        port_8370_free: inspection.port_8370_free,
        port_8357_touched: inspection.port_8357_touched,
      };
      if (result.stopped) {
        started = false;
        sharingStarted = false;
        ownedInstanceId = null;
      } else {
        teardownUnproven = true;
      }
      if (result.stopped &&
          result.port_8360_free &&
          result.port_8370_free &&
          result.port_8357_touched === false) {
        provenStop = result;
        prepared = false;
        teardownUnproven = false;
      } else {
        teardownUnproven = true;
      }
      return Object.freeze({ ...result });
    },
  });
}
