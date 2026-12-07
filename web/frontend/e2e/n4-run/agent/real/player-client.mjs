// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash } from "node:crypto";
import { canonicalize, parseJsonStrict } from "../canonical-json.mjs";
import {
  isCanaryHandle,
  isCredentialHandle,
} from "../../contracts.mjs";
import { PLAYER_PROTOCOL_VERSION } from "./protocol-version.mjs";
import {
  SocketIoPlayerSession,
} from "./ws-client.mjs";
import { validateBookedTargetUrl } from "./pinned-origin.mjs";

const IDENTITY = /^[A-Za-z0-9_-]{32,128}$/;
const BUILD_ID = /^[a-f0-9]{32}$/;
const CSRF_TOKEN = /^[A-Za-z0-9_-]{32,128}$/;
const REQUEST_ID = /^[\x20-\x7e]{1,128}$/;
const RECEIPT_STATUSES = new Set([
  "accepted",
  "busy",
  "stale",
  "rejected",
  "uncertain",
  "duplicate",
]);
const MEDIA_PROBE_ID = "0".repeat(64);

function clientError(code) {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

function exactKeys(value, required, optional = []) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const keys = Reflect.ownKeys(value);
  return keys.every((key) => typeof key === "string") &&
    required.every((key) => Object.hasOwn(value, key)) &&
    keys.every((key) => required.includes(key) || optional.includes(key));
}

function digestBytes(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

function digestJson(value) {
  return digestBytes(Buffer.from(canonicalize(value), "utf8"));
}

function parseJson(bytes, code) {
  try {
    return parseJsonStrict(bytes);
  } catch {
    throw clientError(code);
  }
}

function attributes(tagText) {
  const attributeText = tagText.replace(/^<\w+\b/i, "").replace(/\/?>\s*$/, "");
  const result = Object.create(null);
  const pattern = /([A-Za-z][A-Za-z0-9:_-]*)\s*=\s*("([^"]*)"|'([^']*)'|([^\s>]+))/g;
  let consumed = "";
  let match;
  while ((match = pattern.exec(attributeText)) !== null) {
    const gap = attributeText.slice(consumed.length, match.index);
    if (!/^[\s/]*$/.test(gap)) return null;
    const name = match[1].toLowerCase();
    if (Object.hasOwn(result, name)) return null;
    result[name] = match[3] ?? match[4] ?? match[5] ?? "";
    consumed = pattern.lastIndex;
  }
  if (!/^[\s/]*$/.test(attributeText.slice(consumed))) return null;
  return result;
}

function parseLoginChallenge(body) {
  if (!Buffer.isBuffer(body) || body.length > 256 * 1024) {
    throw clientError("agent_login_challenge_invalid");
  }
  let html;
  try {
    html = new TextDecoder("utf-8", { fatal: true }).decode(body);
  } catch {
    throw clientError("agent_login_challenge_invalid");
  }
  const csrf = [];
  const build = [];
  const protocol = [];
  const tags = /<(input|meta)\b[^>]*>/gi;
  let match;
  while ((match = tags.exec(html)) !== null) {
    const tag = match[1].toLowerCase();
    const values = attributes(match[0]);
    if (values === null) continue;
    if (tag === "input" && values.name === "csrf_token" &&
        typeof values.value === "string") {
      csrf.push(values.value);
    }
    if (tag === "meta" && typeof values.name === "string" &&
        typeof values.content === "string") {
      if (values.name === "neq-client-build") build.push(values.content);
      if (values.name === "neq-protocol-version") {
        protocol.push(values.content);
      }
    }
  }
  if (csrf.length !== 1 ||
      build.length !== 1 ||
      protocol.length !== 1 ||
      !CSRF_TOKEN.test(csrf[0]) ||
      !BUILD_ID.test(build[0]) ||
      !/^(0|[1-9][0-9]{0,8})$/.test(protocol[0]) ||
      Number(protocol[0]) !== PLAYER_PROTOCOL_VERSION) {
    throw clientError("agent_login_challenge_invalid");
  }
  return Object.freeze({
    csrfNonce: csrf[0],
    clientBuildId: build[0],
    protocolVersion: Number(protocol[0]),
  });
}

function validateSnapshot(value) {
  if (!exactKeys(value, [
    "schema_version",
    "instance_id",
    "session_epoch",
    "revision",
    "event_cursor",
    "projection",
  ]) ||
      value.schema_version !== PLAYER_PROTOCOL_VERSION ||
      typeof value.instance_id !== "string" ||
      !IDENTITY.test(value.instance_id) ||
      typeof value.session_epoch !== "string" ||
      !IDENTITY.test(value.session_epoch) ||
      !Number.isSafeInteger(value.revision) ||
      value.revision < 0 ||
      !Number.isSafeInteger(value.event_cursor) ||
      value.event_cursor < 0 ||
      !exactKeys(value.projection, ["party"], [
        "transcript",
        "combat",
        "busy",
      ])) {
    throw clientError("agent_player_snapshot_invalid");
  }
  const party = value.projection.party;
  if (!exactKeys(party, [
    "members",
    "active_character",
    "active_character_revision",
    "world",
  ]) ||
      !Array.isArray(party.members) ||
      party.members.length < 1 ||
      party.members.length > 256 ||
      !(typeof party.active_character === "string" ||
        party.active_character === null) ||
      !Number.isSafeInteger(party.active_character_revision) ||
      party.active_character_revision < 0 ||
      value.projection.busy !== undefined &&
        typeof value.projection.busy !== "boolean") {
    throw clientError("agent_player_snapshot_invalid");
  }
  return value;
}

function processingState(snapshot) {
  return snapshot.projection.busy === true ? "busy" : "idle";
}

function snapshotOutput(snapshot) {
  return Object.freeze({
    snapshot_sha256: digestJson(snapshot),
    event_cursor: snapshot.event_cursor,
    revision: snapshot.projection.party.active_character_revision,
    processing_state: processingState(snapshot),
    roster_count: snapshot.projection.party.members.length,
  });
}

function responseStatus(response) {
  if (!Number.isInteger(response?.status) ||
      response.status < 100 ||
      response.status > 599 ||
      !Buffer.isBuffer(response.body)) {
    throw clientError("agent_player_response_invalid");
  }
  return response.status;
}

function receiptStatus(event, requestId, expectedIdentity) {
  const payload = event?.payload;
  if (event?.name !== "player.input.receipt" ||
      !exactKeys(payload, [
        "schema_version",
        "instance_id",
        "session_epoch",
        "request_id",
        "status",
      ], ["code"]) ||
      payload.schema_version !== PLAYER_PROTOCOL_VERSION ||
      !IDENTITY.test(payload.instance_id) ||
      !IDENTITY.test(payload.session_epoch) ||
      payload.instance_id !== expectedIdentity.instanceId ||
      payload.session_epoch !== expectedIdentity.sessionEpoch ||
      payload.request_id !== requestId ||
      !REQUEST_ID.test(payload.request_id) ||
      !RECEIPT_STATUSES.has(payload.status) ||
      (payload.code !== undefined &&
       !/^[a-z][a-z0-9_]{0,63}$/.test(payload.code))) {
    return null;
  }
  return payload.status;
}

/**
 * The only real player client. It has no caller-supplied URL or HTTP path.
 * Host-control routes are intentionally absent from its allowlist.
 *
 * @param {object} options
 * @returns {object}
 */
export function createPinnedPlayerClient({
  transport,
  hostname,
  targetUrl = `https://${hostname}/`,
  socketFactory = SocketIoPlayerSession.connect,
  now = Date.now,
  timerApi = globalThis,
} = {}) {
  if (transport === null ||
      typeof transport?.request !== "function" ||
      typeof transport?.openWebSocket !== "function" ||
      typeof transport?.hasCookie !== "function" ||
      typeof hostname !== "string" ||
      typeof socketFactory !== "function" ||
      typeof now !== "function") {
    throw clientError("agent_player_client_configuration_invalid");
  }
  validateBookedTargetUrl(targetUrl, hostname);
  let session = null;
  let auth = null;
  let currentSnapshot = null;
  let currentSnapshotOutput = null;
  const receipts = new Map();

  const requireTarget = (candidate) => {
    validateBookedTargetUrl(candidate, hostname);
  };
  const clearLocalState = () => {
    try {
      session?.close();
    } catch {
      // Local socket disposal must not retain credentials on an error path.
    }
    session = null;
    auth = null;
    currentSnapshot = null;
    currentSnapshotOutput = null;
    receipts.clear();
    try {
      transport.forgetCookies?.();
    } catch {
      // Cookie-store cleanup has no alternate persistence path.
    }
  };
  const requestSnapshot = async (timeoutMs) => {
    const response = await transport.request({
      endpoint: "snapshot",
      headers: {
        Origin: `https://${hostname}`,
        "X-NEQ-Client-Build": auth?.clientBuildId ?? "",
        "X-NEQ-Protocol-Version": String(auth?.protocolVersion ?? ""),
      },
      timeout_ms: timeoutMs,
    });
    const status = responseStatus(response);
    if (status !== 200) return { status, snapshot: null };
    const snapshot = validateSnapshot(
      parseJson(response.body, "agent_player_snapshot_invalid"),
    );
    return { status, snapshot };
  };
  const installSocket = async (snapshot, timeoutMs) => {
    if (!auth || !transport.hasCookie("neq_player_session")) {
      throw clientError("agent_player_session_unavailable");
    }
    const next = await socketFactory({
      transport,
      auth: {
        client_build_id: auth.clientBuildId,
        protocol_version: auth.protocolVersion,
      },
      timeoutMs: Math.min(30_000, timeoutMs),
      timerApi,
    });
    try {
      await next.emit("player.snapshot.request", {
        schema_version: PLAYER_PROTOCOL_VERSION,
        instance_id: snapshot.instance_id,
        session_epoch: snapshot.session_epoch,
      });
      const result = await next.waitForEvent(
        ["player.snapshot", "player.error"],
        Math.min(30_000, timeoutMs),
      );
      if (result.name !== "player.snapshot") {
        throw clientError("agent_player_socket_snapshot_refused");
      }
      const socketSnapshot = validateSnapshot(result.payload);
      if (socketSnapshot.instance_id !== snapshot.instance_id ||
          socketSnapshot.session_epoch !== snapshot.session_epoch) {
        throw clientError("agent_player_socket_identity_mismatch");
      }
    } catch (error) {
      try {
        next.close();
      } catch {
        // Preserve the bounded handshake failure.
      }
      throw error;
    }
    return next;
  };
  const readCurrentSnapshot = async (timeoutMs) => {
    const result = await requestSnapshot(timeoutMs);
    if (result.status !== 200 || result.snapshot === null) {
      return result;
    }
    currentSnapshot = result.snapshot;
    currentSnapshotOutput = snapshotOutput(result.snapshot);
    return result;
  };
  const routeForCall = (target, timeoutMs) => {
    requireTarget(target);
    if (!Number.isSafeInteger(timeoutMs) ||
        timeoutMs < 1 ||
        timeoutMs > 30_000) {
      throw clientError("agent_request_timeout_invalid");
    }
    return timeoutMs;
  };

  return Object.freeze({
    async login({
      targetUrl: candidate,
      timeout_ms: timeoutMs,
      credentialHandle,
      credential_ref: credentialRef,
    } = {}) {
      const timeout = routeForCall(candidate, timeoutMs);
      if (!isCredentialHandle(credentialHandle) ||
          typeof credentialHandle.handle !== "string" ||
          credentialHandle.handle.length < 1 ||
          credentialHandle.handle.length > 256 ||
          !["valid", "invalid"].includes(credentialRef)) {
        throw clientError("agent_credential_unavailable");
      }
      clearLocalState();
      let loginBody;
      try {
        const shell = await transport.request({
          endpoint: "shell",
          timeout_ms: timeout,
        });
        if (responseStatus(shell) !== 200) {
          clearLocalState();
          return Object.freeze({ accepted: false, status: shell.status });
        }
        const challenge = parseLoginChallenge(shell.body);
        loginBody = Buffer.from(canonicalize({
          csrf_token: challenge.csrfNonce,
          password: credentialHandle.handle,
        }), "utf8");
        const login = await transport.request({
          endpoint: "login",
          headers: {
            "Content-Type": "application/json",
            Origin: `https://${hostname}`,
          },
          body: loginBody,
          timeout_ms: timeout,
        });
        const status = responseStatus(login);
        if (status !== 200) {
          clearLocalState();
          return Object.freeze({ accepted: false, status });
        }
        const payload = parseJson(
          login.body,
          "agent_player_login_response_invalid",
        );
        if (!exactKeys(payload, ["csrf_token", "expires_at"]) ||
            typeof payload.csrf_token !== "string" ||
            !CSRF_TOKEN.test(payload.csrf_token) ||
            !Number.isSafeInteger(payload.expires_at) ||
            payload.expires_at <= 0 ||
            !transport.hasCookie("neq_player_session")) {
          throw clientError("agent_player_login_response_invalid");
        }
        auth = Object.freeze({
          ...challenge,
          csrfToken: payload.csrf_token,
          expiresAt: payload.expires_at,
        });
        const snapshot = await readCurrentSnapshot(timeout);
        if (snapshot.status !== 200 || snapshot.snapshot === null) {
          throw clientError("agent_player_initial_snapshot_unavailable");
        }
        session = await installSocket(snapshot.snapshot, timeout);
        return Object.freeze({ accepted: true, status });
      } catch (error) {
        clearLocalState();
        throw error;
      } finally {
        loginBody?.fill(0);
      }
    },

    async snapshot({
      targetUrl: candidate,
      timeout_ms: timeoutMs,
      after_event_cursor: afterEventCursor,
    } = {}) {
      const timeout = routeForCall(candidate, timeoutMs);
      const result = await readCurrentSnapshot(timeout);
      if (result.status !== 200 || result.snapshot === null) {
        throw clientError("agent_player_snapshot_unavailable");
      }
      if (afterEventCursor !== undefined &&
          (!Number.isSafeInteger(afterEventCursor) ||
           afterEventCursor < 0 ||
           currentSnapshotOutput.event_cursor < afterEventCursor)) {
        throw clientError("agent_player_snapshot_cursor_unavailable");
      }
      return currentSnapshotOutput;
    },

    async selectPc({
      targetUrl: candidate,
      timeout_ms: timeoutMs,
      character_key: characterName,
    } = {}) {
      const timeout = routeForCall(candidate, timeoutMs);
      if (!session ||
          !currentSnapshot ||
          typeof characterName !== "string" ||
          !/^[\x20-\x7e]{1,64}$/.test(characterName) ||
          characterName.length < 1 ||
          characterName.length > 64 ||
          !currentSnapshot.projection.party.members.some((member) =>
            member !== null &&
            typeof member === "object" &&
            member.name === characterName
          )) {
        throw clientError("agent_player_socket_unavailable");
      }
      await session.emit("player.active_pc.select", {
        schema_version: PLAYER_PROTOCOL_VERSION,
        instance_id: currentSnapshot.instance_id,
        session_epoch: currentSnapshot.session_epoch,
        character_name: characterName,
        expected_revision:
          currentSnapshot.projection.party.active_character_revision,
      });
      const event = await session.waitForEvent(
        ["player.snapshot", "player.error"],
        Math.min(30_000, timeout),
      );
      if (event.name !== "player.snapshot") {
        throw clientError("agent_player_selection_refused");
      }
      const updated = validateSnapshot(event.payload);
      if (updated.instance_id !== currentSnapshot.instance_id ||
          updated.session_epoch !== currentSnapshot.session_epoch) {
        throw clientError("agent_player_socket_identity_mismatch");
      }
      currentSnapshot = updated;
      currentSnapshotOutput = snapshotOutput(updated);
      const activeName = updated.projection.party.active_character;
      if (typeof activeName !== "string") {
        throw clientError("agent_player_selection_invalid");
      }
      return Object.freeze({
        active_character_hash: digestJson(activeName),
        revision: updated.projection.party.active_character_revision,
      });
    },

    async submit({
      targetUrl: candidate,
      timeout_ms: timeoutMs,
      action,
      request_id: requestId,
    } = {}) {
      const timeout = routeForCall(candidate, timeoutMs);
      if (!session ||
          !currentSnapshot ||
          typeof action !== "string" ||
          action.length < 1 ||
          action.length > 4096 ||
          !/^[\x20-\x7e]+$/.test(action) ||
          typeof requestId !== "string" ||
          !REQUEST_ID.test(requestId)) {
        throw clientError("agent_player_submit_invalid");
      }
      const party = currentSnapshot.projection.party;
      if (typeof party.active_character !== "string") {
        throw clientError("agent_player_active_character_unavailable");
      }
      await session.emit("player.input.submit", {
        schema_version: PLAYER_PROTOCOL_VERSION,
        instance_id: currentSnapshot.instance_id,
        session_epoch: currentSnapshot.session_epoch,
        request_id: requestId,
        character_name: party.active_character,
        active_character_revision: party.active_character_revision,
        text: action,
      });
      const event = await session.waitForEvent(
        ["player.input.receipt", "player.error"],
        Math.min(30_000, timeout),
      );
      const status = receiptStatus(event, requestId, {
        instanceId: currentSnapshot.instance_id,
        sessionEpoch: currentSnapshot.session_epoch,
      });
      if (status === null) {
        if (event.name === "player.error") {
          return Object.freeze({
            request_id: requestId,
            status: "rejected",
            accepted: false,
            mutation_count: 0,
          });
        }
        throw clientError("agent_player_receipt_invalid");
      }
      receipts.set(requestId, status);
      while (receipts.size > 128) {
        receipts.delete(receipts.keys().next().value);
      }
      return Object.freeze({
        request_id: requestId,
        status,
        accepted: status === "accepted" || status === "duplicate",
        mutation_count: status === "accepted" ? 1 : 0,
      });
    },

    async observeCondition({
      targetUrl: candidate,
      condition,
      params,
      previous_steps: previousSteps,
      timeout_ms: timeoutMs,
    } = {}) {
      const timeout = routeForCall(candidate, timeoutMs);
      if (typeof condition !== "string" ||
          params === null ||
          typeof params !== "object" ||
          previousSteps === null ||
          typeof previousSteps !== "object") {
        throw clientError("agent_condition_invalid");
      }
      let observed = false;
      let evidence;
      if (condition === "public_ready") {
        const result = await transport.request({
          endpoint: "shell",
          timeout_ms: timeout,
        });
        observed = responseStatus(result) === 200;
        evidence = { status: result.status, endpoint: "player_shell" };
      } else if (condition === "player_connected") {
        observed = session !== null && session.closed !== true;
        evidence = {
          connected: observed,
          instance_id: currentSnapshot?.instance_id ?? null,
        };
      } else if (condition === "access_denied") {
        const result = await requestSnapshot(timeout);
        observed = result.status === 401 ||
          result.status === 403 ||
          result.status === 404;
        evidence = { status: result.status, denied: observed };
      } else if (condition === "request_receipt") {
        const status = receipts.get(params.request_id);
        observed = typeof status === "string";
        evidence = {
          request_id: params.request_id,
          receipt_status: status ?? null,
        };
      } else if (condition === "event_cursor_at_least" ||
          condition === "processing_state" ||
          condition === "snapshot_changed" ||
          condition === "snapshot_resynchronized") {
        const result = await readCurrentSnapshot(timeout);
        if (result.status !== 200 || result.snapshot === null) {
          evidence = { status: result.status, available: false };
        } else {
          const output = currentSnapshotOutput;
          if (condition === "event_cursor_at_least") {
            observed = output.event_cursor >= params.event_cursor;
          } else if (condition === "processing_state") {
            observed = output.processing_state === params.state;
          } else if (condition === "snapshot_changed") {
            observed = output.snapshot_sha256 !== params.prior_sha256;
          } else {
            const previous = previousSteps[params.prior_snapshot_step_id];
            observed = session !== null &&
              session.closed !== true &&
              previous !== undefined &&
              output.event_cursor >= previous.event_cursor;
          }
          evidence = {
            snapshot_sha256: output.snapshot_sha256,
            event_cursor: output.event_cursor,
            observed,
          };
        }
      } else {
        throw clientError("agent_condition_unsupported");
      }
      return Object.freeze({
        observed,
        evidence_sha256: digestJson(evidence),
      });
    },

    async reconnect({
      targetUrl: candidate,
      timeout_ms: timeoutMs,
    } = {}) {
      const timeout = routeForCall(candidate, timeoutMs);
      session?.close();
      session = null;
      try {
        const result = await readCurrentSnapshot(timeout);
        if (result.status !== 200 || result.snapshot === null) {
          return Object.freeze({
            outcome: "unavailable",
            event_cursor: currentSnapshotOutput?.event_cursor ?? 0,
            snapshot_sha256:
              currentSnapshotOutput?.snapshot_sha256 ?? "0".repeat(64),
          });
        }
        session = await installSocket(result.snapshot, timeout);
        return Object.freeze({
          outcome: "connected",
          event_cursor: currentSnapshotOutput.event_cursor,
          snapshot_sha256: currentSnapshotOutput.snapshot_sha256,
        });
      } catch {
        session = null;
        return Object.freeze({
          outcome: "unavailable",
          event_cursor: currentSnapshotOutput?.event_cursor ?? 0,
          snapshot_sha256:
            currentSnapshotOutput?.snapshot_sha256 ?? "0".repeat(64),
        });
      }
    },

    async staleSessionProbe({
      targetUrl: candidate,
      timeout_ms: timeoutMs,
      prior_identity_ref: priorIdentityRef,
    } = {}) {
      const timeout = routeForCall(candidate, timeoutMs);
      if (priorIdentityRef !== "captured-session" ||
          !auth ||
          !currentSnapshot) {
        return Object.freeze({ outcome: "refused", status: 404 });
      }
      const result = await requestSnapshot(timeout);
      return Object.freeze({
        outcome: result.status === 401 ||
          result.status === 403 ||
          result.status === 404
          ? "reauth_required"
          : result.status >= 200 && result.status < 300
            ? "stale_accepted"
            : "refused",
        status: result.status,
      });
    },

    async staleAssetProbe({
      targetUrl: candidate,
      timeout_ms: timeoutMs,
      prior_identity_ref: priorIdentityRef,
    } = {}) {
      const timeout = routeForCall(candidate, timeoutMs);
      if (priorIdentityRef !== "captured-assets" ||
          !auth ||
          !currentSnapshot ||
          !transport.hasCookie("neq_player_session")) {
        return Object.freeze({ outcome: "refused", status: 404 });
      }
      const staleBuildId = `${auth.clientBuildId[0] === "0" ? "1" : "0"}${
        auth.clientBuildId.slice(1)
      }`;
      const response = await transport.request({
        endpoint: "snapshot",
        headers: {
          Origin: `https://${hostname}`,
          "X-NEQ-Client-Build": staleBuildId,
          "X-NEQ-Protocol-Version": String(auth.protocolVersion),
        },
        timeout_ms: timeout,
      });
      const status = responseStatus(response);
      return Object.freeze({
        outcome: status === 409
          ? "reload_required"
          : status === 401 || status === 403 || status === 409
            ? "refused"
          : status >= 200 && status < 300
            ? "stale_accepted"
            : "refused",
        status,
      });
    },

    async probeHostSurface({ targetUrl: candidate } = {}) {
      requireTarget(candidate);
      throw clientError("agent_host_surface_probe_refused");
    },

    async scanCanary({
      targetUrl: candidate,
      canaryHandle,
      scope,
    } = {}) {
      requireTarget(candidate);
      if (!isCanaryHandle(canaryHandle) ||
          !["snapshot", "broadcast"].includes(scope)) {
        throw clientError("agent_canary_handle_invalid");
      }
      throw clientError("agent_canary_scan_unavailable");
    },

    async disconnect({
      targetUrl: candidate,
      timeout_ms: timeoutMs,
    } = {}) {
      requireTarget(candidate);
      if (auth && currentSnapshot && transport.hasCookie("neq_player_session")) {
        routeForCall(candidate, timeoutMs);
      }
      let disconnected = true;
      if (auth &&
          currentSnapshot &&
          transport.hasCookie("neq_player_session")) {
        try {
          const response = await transport.request({
            endpoint: "logout",
            headers: {
              "Content-Type": "application/json",
              Origin: `https://${hostname}`,
            },
            body: Buffer.from(canonicalize({
              csrf_token: auth.csrfToken,
            }), "utf8"),
            timeout_ms: timeoutMs,
          });
          disconnected = responseStatus(response) === 204;
        } catch {
          disconnected = false;
        }
      }
      clearLocalState();
      return Object.freeze({ disconnected });
    },

    dispose() {
      clearLocalState();
    },
  });
}

export const PLAYER_CLIENT_POLICY = Object.freeze({
  namespace: "/player",
  protocolVersion: PLAYER_PROTOCOL_VERSION,
  httpEndpoints: Object.freeze([
    Object.freeze({ method: "GET", path: "/" }),
    Object.freeze({ method: "POST", path: "/api/player/login" }),
    Object.freeze({ method: "GET", path: "/api/player/snapshot" }),
    Object.freeze({ method: "POST", path: "/api/player/logout" }),
    Object.freeze({
      method: "GET",
      path: `/api/player/media/${MEDIA_PROBE_ID}`,
    }),
  ]),
  socketEvents: Object.freeze([
    "player.snapshot.request",
    "player.active_pc.select",
    "player.input.submit",
  ]),
});
