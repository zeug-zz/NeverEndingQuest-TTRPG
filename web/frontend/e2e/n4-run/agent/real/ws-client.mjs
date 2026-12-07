// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  createHash,
  randomBytes as nativeRandomBytes,
} from "node:crypto";
import { parseJsonStrict } from "../canonical-json.mjs";
import { PLAYER_PROTOCOL_VERSION } from "./protocol-version.mjs";

const MAX_FRAME_BYTES = 1024 * 1024;
const MAX_MESSAGE_BYTES = 1024 * 1024;
const MAX_QUEUED_MESSAGES = 64;
const MAX_QUEUED_EVENTS = 128;
const MAX_PENDING_WAITERS = 128;
const MAX_EVENT_HISTORY_BYTES = 4 * 1024 * 1024;
const PLAYER_NAMESPACE = "/player";
const CLIENT_EVENTS = new Set([
  "player.snapshot.request",
  "player.active_pc.select",
  "player.input.submit",
]);
const SERVER_EVENTS = new Set([
  "player.snapshot",
  "player.event",
  "player.input.receipt",
  "player.error",
]);
const ENGINE_IO_OPEN_PACKET = "0";
const ENGINE_IO_MESSAGE_PACKET = "4";
const SESSION_ID = /^[A-Za-z0-9_-]{32,128}$/;
const ENGINE_IO_SESSION_ID = /^[A-Za-z0-9_-]{1,256}$/;
const REQUEST_ID = /^[\x20-\x7e]{1,128}$/;

function protocolError(code = "agent_websocket_protocol_error") {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

function encodeFrame(opcode, payload, {
  fin = true,
  randomBytes = nativeRandomBytes,
} = {}) {
  const bytes = Buffer.isBuffer(payload) ? payload : Buffer.from(payload);
  if (bytes.length > MAX_FRAME_BYTES ||
      !Number.isInteger(opcode) ||
      opcode < 0 ||
      opcode > 15) {
    throw protocolError("agent_websocket_frame_invalid");
  }
  const extended = bytes.length < 126 ? 0 : bytes.length <= 0xffff ? 2 : 8;
  const headerLength = 2 + extended + 4;
  const header = Buffer.alloc(headerLength);
  header[0] = (fin ? 0x80 : 0) | opcode;
  if (extended === 0) {
    header[1] = 0x80 | bytes.length;
  } else if (extended === 2) {
    header[1] = 0x80 | 126;
    header.writeUInt16BE(bytes.length, 2);
  } else {
    header[1] = 0x80 | 127;
    header.writeBigUInt64BE(BigInt(bytes.length), 2);
  }
  const maskOffset = 2 + extended;
  const mask = Buffer.from(randomBytes(4));
  if (mask.length !== 4) {
    throw protocolError("agent_websocket_mask_unavailable");
  }
  mask.copy(header, maskOffset);
  const masked = Buffer.alloc(bytes.length);
  for (let index = 0; index < bytes.length; index += 1) {
    masked[index] = bytes[index] ^ mask[index & 3];
  }
  return Buffer.concat([header, masked]);
}

function validCloseCode(code) {
  return Number.isInteger(code) &&
    code >= 1000 &&
    code <= 4999 &&
    ![1004, 1005, 1006, 1015].includes(code) &&
    (code < 1016 || code >= 3000);
}

function decodeUtf8(payload, code) {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(payload);
  } catch {
    throw protocolError(code);
  }
}

function exactDataRecord(value, keys) {
  if (value === null ||
      typeof value !== "object" ||
      Array.isArray(value)) {
    return null;
  }
  let ownKeys;
  let prototype;
  try {
    prototype = Object.getPrototypeOf(value);
    ownKeys = Reflect.ownKeys(value);
  } catch {
    return null;
  }
  if ((prototype !== Object.prototype && prototype !== null) ||
      ownKeys.length !== keys.length ||
      ownKeys.some((key) => typeof key !== "string") ||
      [...ownKeys].sort().join("\0") !== [...keys].sort().join("\0")) {
    return null;
  }
  const copied = Object.create(null);
  for (const key of keys) {
    let descriptor;
    try {
      descriptor = Object.getOwnPropertyDescriptor(value, key);
    } catch {
      return null;
    }
    if (descriptor?.enumerable !== true ||
        !Object.hasOwn(descriptor, "value")) {
      return null;
    }
    copied[key] = descriptor.value;
  }
  return copied;
}

function clientEventPayload(event, payload) {
  const shapes = {
    "player.snapshot.request": [
      "schema_version",
      "instance_id",
      "session_epoch",
    ],
    "player.active_pc.select": [
      "schema_version",
      "instance_id",
      "session_epoch",
      "character_name",
      "expected_revision",
    ],
    "player.input.submit": [
      "schema_version",
      "instance_id",
      "session_epoch",
      "request_id",
      "character_name",
      "active_character_revision",
      "text",
    ],
  };
  const keys = shapes[event];
  if (keys === undefined) return null;
  const record = exactDataRecord(payload, keys);
  if (record === null ||
      record.schema_version !== PLAYER_PROTOCOL_VERSION ||
      typeof record.instance_id !== "string" ||
      !SESSION_ID.test(record.instance_id) ||
      typeof record.session_epoch !== "string" ||
      !SESSION_ID.test(record.session_epoch)) {
    return null;
  }
  if (event === "player.active_pc.select" &&
      (typeof record.character_name !== "string" ||
       !/^[\x20-\x7e]{1,64}$/.test(record.character_name) ||
       !Number.isSafeInteger(record.expected_revision) ||
       record.expected_revision < 0)) {
    return null;
  }
  if (event === "player.input.submit" &&
      (typeof record.request_id !== "string" ||
       !REQUEST_ID.test(record.request_id) ||
       typeof record.character_name !== "string" ||
       !/^[\x20-\x7e]{1,64}$/.test(record.character_name) ||
       !Number.isSafeInteger(record.active_character_revision) ||
       record.active_character_revision < 0 ||
       typeof record.text !== "string" ||
       !/^[\x20-\x7e]{1,4096}$/.test(record.text))) {
    return null;
  }
  return record;
}

export class WebSocketConnection {
  constructor(socket, {
    head = Buffer.alloc(0),
    randomBytes = nativeRandomBytes,
    timerApi = globalThis,
    maxFrameBytes = MAX_FRAME_BYTES,
    maxMessageBytes = MAX_MESSAGE_BYTES,
  } = {}) {
    if (!socket ||
        typeof socket.on !== "function" ||
        typeof socket.write !== "function" ||
        typeof socket.destroy !== "function" ||
        typeof randomBytes !== "function" ||
        typeof timerApi?.setTimeout !== "function" ||
        typeof timerApi?.clearTimeout !== "function" ||
        !Number.isSafeInteger(maxFrameBytes) ||
        maxFrameBytes < 1 ||
        maxFrameBytes > MAX_FRAME_BYTES ||
        !Number.isSafeInteger(maxMessageBytes) ||
        maxMessageBytes < 1 ||
        maxMessageBytes > MAX_MESSAGE_BYTES) {
      throw protocolError("agent_websocket_stream_invalid");
    }
    this.socket = socket;
    this.randomBytes = randomBytes;
    this.timerApi = timerApi;
    this.maxFrameBytes = maxFrameBytes;
    this.maxMessageBytes = maxMessageBytes;
    this.buffer = Buffer.alloc(0);
    this.fragments = [];
    this.fragmentBytes = 0;
    this.fragmentOpcode = null;
    this.messages = [];
    this.waiters = [];
    this.closed = false;
    this.failure = null;
    socket.on("data", (chunk) => this._feed(chunk));
    socket.once("error", () => this._terminate(
      protocolError("agent_websocket_transport_error"),
    ));
    socket.once("end", () => this._terminate(
      protocolError("agent_websocket_closed"),
    ));
    socket.once("close", () => this._terminate(
      protocolError("agent_websocket_closed"),
    ));
    if (head && head.length > 0) this._feed(head);
  }

  sendText(text) {
    if (this.closed || typeof text !== "string") {
      throw protocolError("agent_websocket_closed");
    }
    const payload = Buffer.from(text, "utf8");
    if (payload.length > this.maxMessageBytes) {
      throw protocolError("agent_websocket_message_too_large");
    }
    this._writeFrame(1, payload);
  }

  async receiveText(timeoutMs = 30_000) {
    if (this.messages.length > 0) return this.messages.shift();
    if (this.failure) throw this.failure;
    if (this.closed) throw protocolError("agent_websocket_closed");
    if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > 300_000) {
      throw protocolError("agent_websocket_timeout_invalid");
    }
    if (this.waiters.length >= MAX_PENDING_WAITERS) {
      throw protocolError("agent_websocket_waiter_limit");
    }
    return new Promise((resolve, reject) => {
      let settled = false;
      const waiter = {
        resolve: (text) => finish(null, text),
        reject: (error) => finish(error),
      };
      const timer = this.timerApi.setTimeout(() => {
        finish(protocolError("agent_websocket_timeout"));
      }, timeoutMs);
      const finish = (error, text) => {
        if (settled) return;
        settled = true;
        this.timerApi.clearTimeout(timer);
        const index = this.waiters.indexOf(waiter);
        if (index >= 0) this.waiters.splice(index, 1);
        if (error) reject(error);
        else resolve(text);
      };
      this.waiters.push(waiter);
    });
  }

  close(code = 1000, reason = "") {
    if (this.closed) return;
    if (!validCloseCode(code) ||
        typeof reason !== "string" ||
        Buffer.byteLength(reason, "utf8") > 123) {
      throw protocolError("agent_websocket_close_invalid");
    }
    const payload = Buffer.alloc(2 + Buffer.byteLength(reason, "utf8"));
    payload.writeUInt16BE(code, 0);
    payload.write(reason, 2, "utf8");
    try {
      this._writeFrame(8, payload);
    } finally {
      this._terminate(protocolError("agent_websocket_closed"));
      this.socket.end?.();
    }
  }

  _writeFrame(opcode, payload) {
    const frame = encodeFrame(opcode, payload, {
      fin: true,
      randomBytes: this.randomBytes,
    });
    this.socket.write(frame);
  }

  _feed(chunk) {
    if (this.closed) return;
    let incoming;
    try {
      incoming = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    } catch {
      this._terminate(protocolError("agent_websocket_frame_invalid"));
      return;
    }
    if (this.buffer.length + incoming.length >
        this.maxMessageBytes + 14) {
      this._terminate(protocolError("agent_websocket_message_too_large"));
      this.socket.destroy();
      return;
    }
    this.buffer = Buffer.concat([this.buffer, incoming]);
    try {
      this._parseFrames();
    } catch (error) {
      this._terminate(error?.code
        ? protocolError(error.code)
        : protocolError());
      this.socket.destroy();
    }
  }

  _parseFrames() {
    while (this.buffer.length >= 2) {
      const first = this.buffer[0];
      const second = this.buffer[1];
      const fin = (first & 0x80) !== 0;
      const reserved = first & 0x70;
      const opcode = first & 0x0f;
      const masked = (second & 0x80) !== 0;
      const shortLength = second & 0x7f;
      if (reserved !== 0 || masked ||
          ![0, 1, 2, 8, 9, 10].includes(opcode)) {
        throw protocolError("agent_websocket_frame_invalid");
      }
      let length = shortLength;
      let offset = 2;
      if (shortLength === 126) {
        if (this.buffer.length < 4) return;
        length = this.buffer.readUInt16BE(2);
        if (length < 126) {
          throw protocolError("agent_websocket_frame_invalid");
        }
        offset = 4;
      } else if (shortLength === 127) {
        if (this.buffer.length < 10) return;
        const longLength = this.buffer.readBigUInt64BE(2);
        if ((longLength >> 63n) !== 0n ||
            longLength <= 0xffffn ||
            longLength > BigInt(this.maxFrameBytes)) {
          throw protocolError("agent_websocket_frame_too_large");
        }
        length = Number(longLength);
        offset = 10;
      }
      const control = opcode >= 8;
      if (length > this.maxFrameBytes ||
          (control && (!fin || length > 125))) {
        throw protocolError("agent_websocket_frame_too_large");
      }
      if (this.buffer.length < offset + length) return;
      const payload = this.buffer.subarray(offset, offset + length);
      this.buffer = this.buffer.subarray(offset + length);
      this._handleFrame(opcode, fin, payload);
      if (this.closed) return;
    }
  }

  _handleFrame(opcode, fin, payload) {
    if (opcode === 8) {
      if (payload.length === 1) {
        throw protocolError("agent_websocket_close_invalid");
      }
      if (payload.length >= 2) {
        const code = payload.readUInt16BE(0);
        if (!validCloseCode(code)) {
          throw protocolError("agent_websocket_close_invalid");
        }
        decodeUtf8(payload.subarray(2), "agent_websocket_close_invalid");
      }
      if (!this.closed) {
        this._writeFrame(8, payload);
      }
      this._terminate(protocolError("agent_websocket_closed"));
      this.socket.end?.();
      return;
    }
    if (opcode === 9) {
      this._writeFrame(10, payload);
      return;
    }
    if (opcode === 10) return;
    if (opcode === 1 || opcode === 2) {
      if (this.fragmentOpcode !== null) {
        throw protocolError("agent_websocket_fragment_invalid");
      }
      if (opcode === 2) {
        throw protocolError("agent_websocket_binary_refused");
      }
      if (fin) {
        this._deliver(decodeUtf8(payload, "agent_websocket_utf8_invalid"));
        return;
      }
      this.fragmentOpcode = opcode;
      this.fragments = [Buffer.from(payload)];
      this.fragmentBytes = payload.length;
      return;
    }
    if (opcode === 0) {
      if (this.fragmentOpcode === null) {
        throw protocolError("agent_websocket_fragment_invalid");
      }
      this.fragmentBytes += payload.length;
      if (this.fragmentBytes > this.maxMessageBytes) {
        throw protocolError("agent_websocket_message_too_large");
      }
      this.fragments.push(Buffer.from(payload));
      if (fin) {
        const complete = Buffer.concat(this.fragments, this.fragmentBytes);
        this.fragmentOpcode = null;
        this.fragments = [];
        this.fragmentBytes = 0;
        this._deliver(decodeUtf8(complete, "agent_websocket_utf8_invalid"));
      }
      return;
    }
    throw protocolError("agent_websocket_frame_invalid");
  }

  _deliver(text) {
    if (this.waiters.length > 0) {
      this.waiters.shift().resolve(text);
      return;
    }
    if (this.messages.length >= MAX_QUEUED_MESSAGES) {
      throw protocolError("agent_websocket_queue_full");
    }
    this.messages.push(text);
  }

  _terminate(error) {
    if (this.closed) return;
    this.closed = true;
    this.failure = error;
    this.buffer.fill(0);
    for (const fragment of this.fragments) fragment.fill(0);
    this.fragments = [];
    this.fragmentBytes = 0;
    this.fragmentOpcode = null;
    this.messages.length = 0;
    for (const waiter of this.waiters.splice(0)) waiter.reject(error);
  }
}

function parseSocketPacket(text) {
  if (typeof text !== "string" ||
      text[0] !== ENGINE_IO_MESSAGE_PACKET ||
      text.length < 3) {
    throw protocolError("agent_socketio_packet_invalid");
  }
  const packet = text.slice(1);
  const type = Number(packet[0]);
  if (!Number.isInteger(type) || type < 0 || type > 6) {
    throw protocolError("agent_socketio_packet_invalid");
  }
  const tail = packet.slice(1);
  if (tail === "" && type === 1) {
    return { type, namespace: PLAYER_NAMESPACE, data: null };
  }
  const comma = tail.indexOf(",");
  const namespace = comma < 0 ? tail : tail.slice(0, comma);
  if (namespace !== PLAYER_NAMESPACE) {
    throw protocolError("agent_socketio_namespace_refused");
  }
  let payloadText = comma < 0 ? "" : tail.slice(comma + 1);
  let ackId = null;
  const ackMatch = /^([0-9]+)(.*)$/.exec(payloadText);
  if (ackMatch && [3].includes(type)) {
    ackId = ackMatch[1];
    payloadText = ackMatch[2];
  }
  let data = null;
  if (payloadText !== "") {
    try {
      data = parseJsonStrict(payloadText);
    } catch {
      throw protocolError("agent_socketio_payload_invalid");
    }
  }
  return { type, namespace, ackId, data };
}

export class SocketIoPlayerSession {
  constructor(connection, {
    timeoutMs = 30_000,
    timerApi = globalThis,
    heartbeatTimeoutMs = 30_000,
  } = {}) {
    if (!Number.isSafeInteger(timeoutMs) ||
        timeoutMs < 1 ||
        timeoutMs > 30_000 ||
        !Number.isSafeInteger(heartbeatTimeoutMs) ||
        heartbeatTimeoutMs < 1_000 ||
        heartbeatTimeoutMs > 240_000 ||
        typeof timerApi?.setTimeout !== "function" ||
        typeof timerApi?.clearTimeout !== "function") {
      throw protocolError("agent_socketio_configuration_invalid");
    }
    this.connection = connection;
    this.timeoutMs = timeoutMs;
    this.timerApi = timerApi;
    this.heartbeatTimeoutMs = heartbeatTimeoutMs;
    this.events = [];
    this.eventQueueBytes = 0;
    this.eventHistory = [];
    this.eventHistoryBytes = 0;
    this.eventWaiters = [];
    this.ackWaiters = new Map();
    this.nextAckId = 1;
    this.closed = false;
    this.failure = null;
    this.pump = null;
    this.connectWaiter = null;
  }

  static async connect({
    transport,
    auth,
    timeoutMs = 30_000,
    randomBytes = nativeRandomBytes,
    timerApi = globalThis,
  } = {}) {
    const safeAuth = exactDataRecord(auth, [
      "client_build_id",
      "protocol_version",
    ]);
    if (transport === null ||
        typeof transport?.openWebSocket !== "function" ||
        safeAuth === null ||
        !/^[a-f0-9]{32}$/.test(safeAuth.client_build_id) ||
        !Number.isSafeInteger(safeAuth.protocol_version) ||
        safeAuth.protocol_version < 0 ||
        safeAuth.protocol_version > 999_999_999 ||
        !Number.isSafeInteger(timeoutMs) ||
        timeoutMs < 1 ||
        timeoutMs > 30_000) {
      throw protocolError("agent_socketio_configuration_invalid");
    }
    const opened = await transport.openWebSocket({ timeout_ms: timeoutMs });
    if (opened === null ||
        typeof opened !== "object" ||
        Array.isArray(opened) ||
        !Object.hasOwn(opened, "socket") ||
        !Object.hasOwn(opened, "head") ||
        !Buffer.isBuffer(opened.head)) {
      try {
        opened?.socket?.destroy?.();
      } catch {
        // Invalid injected transport result remains a refusal.
      }
      throw protocolError("agent_websocket_upgrade_invalid");
    }
    let connection;
    try {
      connection = new WebSocketConnection(opened.socket, {
        head: opened.head,
        randomBytes,
        timerApi,
      });
    } catch {
      try {
        opened.socket.destroy?.();
      } catch {
        // Preserve the bounded stream validation error.
      }
      throw protocolError("agent_websocket_stream_invalid");
    }
    try {
      const initial = await connection.receiveText(timeoutMs);
      if (initial[0] !== ENGINE_IO_OPEN_PACKET) {
        throw protocolError("agent_engineio_open_invalid");
      }
      let engineOpen;
      try {
        engineOpen = parseJsonStrict(initial.slice(1));
      } catch {
        throw protocolError("agent_engineio_open_invalid");
      }
      const allowedOpenKeys = new Set([
        "sid",
        "upgrades",
        "pingInterval",
        "pingTimeout",
        "maxPayload",
      ]);
      const openKeys = Reflect.ownKeys(engineOpen ?? {});
      if (engineOpen === null ||
          typeof engineOpen !== "object" ||
          Array.isArray(engineOpen) ||
          openKeys.some((key) =>
            typeof key !== "string" || !allowedOpenKeys.has(key)
          ) ||
          !ENGINE_IO_SESSION_ID.test(engineOpen.sid) ||
          !Array.isArray(engineOpen.upgrades) ||
          engineOpen.upgrades.length > 1 ||
          engineOpen.upgrades.some((value) => value !== "websocket") ||
          !Number.isSafeInteger(engineOpen.pingInterval) ||
          engineOpen.pingInterval < 1000 ||
          engineOpen.pingInterval > 120_000 ||
          !Number.isSafeInteger(engineOpen.pingTimeout) ||
          engineOpen.pingTimeout < 1000 ||
          engineOpen.pingTimeout > 120_000 ||
          engineOpen.maxPayload !== undefined &&
            (!Number.isSafeInteger(engineOpen.maxPayload) ||
             engineOpen.maxPayload < 1 ||
             engineOpen.maxPayload > MAX_MESSAGE_BYTES)) {
        throw protocolError("agent_engineio_open_invalid");
      }
      const session = new SocketIoPlayerSession(connection, {
        timeoutMs,
        timerApi,
        heartbeatTimeoutMs:
          engineOpen.pingInterval + engineOpen.pingTimeout,
      });
      session.pump = session._pump();
      const connected = session._waitForConnect(timeoutMs);
      connection.sendText(
        `40${PLAYER_NAMESPACE},${JSON.stringify({
          client_build_id: safeAuth.client_build_id,
          protocol_version: safeAuth.protocol_version,
        })}`,
      );
      await connected;
      return session;
    } catch (error) {
      try {
        connection.close(1002, "engine handshake failed");
      } catch {
        opened.socket.destroy?.();
      }
      throw error;
    }
  }

  async emit(event, payload) {
    const safePayload = clientEventPayload(event, payload);
    if (this.closed ||
        !CLIENT_EVENTS.has(event) ||
        safePayload === null) {
      throw protocolError("agent_socketio_event_refused");
    }
    this.connection.sendText(
      `42${PLAYER_NAMESPACE},${JSON.stringify([event, safePayload])}`,
    );
    return true;
  }

  async emitWithAck(event, payload, timeoutMs = this.timeoutMs) {
    const safePayload = clientEventPayload(event, payload);
    if (this.closed ||
        !CLIENT_EVENTS.has(event) ||
        safePayload === null ||
        this.ackWaiters.size >= MAX_PENDING_WAITERS ||
        !Number.isSafeInteger(timeoutMs) ||
        timeoutMs < 1 ||
        timeoutMs > 30_000) {
      throw protocolError("agent_socketio_event_refused");
    }
    const ackId = String(this.nextAckId++);
    if (this.nextAckId > Number.MAX_SAFE_INTEGER) this.nextAckId = 1;
    const pending = new Promise((resolve, reject) => {
      const timer = this.timerApi.setTimeout(() => {
        this.ackWaiters.delete(ackId);
        reject(protocolError("agent_socketio_ack_timeout"));
      }, timeoutMs);
      this.ackWaiters.set(ackId, {
        resolve: (data) => {
          this.timerApi.clearTimeout(timer);
          resolve(data);
        },
        reject: (error) => {
          this.timerApi.clearTimeout(timer);
          reject(error);
        },
      });
    });
    try {
      this.connection.sendText(
        `42${PLAYER_NAMESPACE},${ackId}${JSON.stringify([event, safePayload])}`,
      );
    } catch {
      const waiter = this.ackWaiters.get(ackId);
      this.ackWaiters.delete(ackId);
      waiter?.reject(protocolError("agent_socketio_transport_error"));
    }
    return pending;
  }

  async waitForEvent(names, timeoutMs = this.timeoutMs) {
    if (!Array.isArray(names) ||
        names.length === 0 ||
        names.some((name) => !SERVER_EVENTS.has(name)) ||
        !Number.isSafeInteger(timeoutMs) ||
        timeoutMs < 1 ||
        timeoutMs > 300_000) {
      throw protocolError("agent_socketio_event_invalid");
    }
    if (this.closed) {
      throw this.failure ?? protocolError("agent_socketio_closed");
    }
    const index = this.events.findIndex((event) => names.includes(event.name));
    if (index >= 0) {
      const [event] = this.events.splice(index, 1);
      this.eventQueueBytes = Math.max(
        0,
        this.eventQueueBytes -
          Buffer.byteLength(JSON.stringify(event), "utf8"),
      );
      return event;
    }
    if (this.failure) throw this.failure;
    if (this.eventWaiters.length >= MAX_PENDING_WAITERS) {
      throw protocolError("agent_socketio_waiter_limit");
    }
    return new Promise((resolve, reject) => {
      let settled = false;
      const waiter = {
        names: new Set(names),
        resolve: (event) => finish(null, event),
        reject: (error) => finish(error),
      };
      const timer = this.timerApi.setTimeout(() => {
        finish(protocolError("agent_socketio_event_timeout"));
      }, timeoutMs);
      const finish = (error, event) => {
        if (settled) return;
        settled = true;
        this.timerApi.clearTimeout(timer);
        const waiterIndex = this.eventWaiters.indexOf(waiter);
        if (waiterIndex >= 0) this.eventWaiters.splice(waiterIndex, 1);
        if (error) reject(error);
        else resolve(event);
      };
      this.eventWaiters.push(waiter);
    });
  }

  close() {
    if (this.closed) {
      try {
        this.connection.close();
      } catch {
        this.connection.socket.destroy();
      }
      this._clearEventState();
      return;
    }
    this.closed = true;
    try {
      this.connection.sendText(`41${PLAYER_NAMESPACE}`);
    } catch {
      // Closing is best effort; no secret-bearing diagnostic is emitted.
    }
    for (const pending of this.ackWaiters.values()) {
      pending.reject(protocolError("agent_socketio_closed"));
    }
    this.ackWaiters.clear();
    for (const waiter of this.eventWaiters.splice(0)) {
      waiter.reject(protocolError("agent_socketio_closed"));
    }
    try {
      this.connection.close();
    } catch {
      this.connection.socket.destroy();
    }
    this._clearEventState();
  }

  _clearEventState() {
    this.events.length = 0;
    this.eventQueueBytes = 0;
    for (const bytes of this.eventHistory) bytes.fill(0);
    this.eventHistory.length = 0;
    this.eventHistoryBytes = 0;
  }

  async _pump() {
    try {
      while (!this.closed) {
        let text;
        try {
          text = await this.connection.receiveText(this.heartbeatTimeoutMs);
        } catch (error) {
          throw error;
        }
        if (text[0] === "2") {
          this.connection.sendText(`3${text.slice(1)}`);
        } else if (text[0] === "3") {
          continue;
        } else if (text[0] === "1") {
          throw protocolError("agent_engineio_closed");
        } else if (text[0] === ENGINE_IO_MESSAGE_PACKET) {
          this._handleSocketPacket(parseSocketPacket(text));
        } else {
          throw protocolError("agent_engineio_packet_invalid");
        }
      }
    } catch (error) {
      this.failure = error?.code
        ? protocolError(error.code)
        : protocolError("agent_socketio_transport_error");
      this.closed = true;
      try {
        this.connection.close(1002, "protocol failure");
      } catch {
        this.connection.socket.destroy();
      }
      this._clearEventState();
      if (this.connectWaiter) {
        this.connectWaiter.reject(this.failure);
        this.connectWaiter = null;
      }
      for (const pending of this.ackWaiters.values()) pending.reject(this.failure);
      this.ackWaiters.clear();
      for (const waiter of this.eventWaiters.splice(0)) waiter.reject(this.failure);
    }
  }

  _handleSocketPacket(packet) {
    if (packet.type === 0) {
      if (this.connectWaiter) {
        this.connectWaiter.resolve();
        this.connectWaiter = null;
      }
      return;
    }
    if (packet.type === 1) {
      throw protocolError("agent_socketio_namespace_closed");
    }
    if (packet.type === 4) {
      throw protocolError("agent_socketio_connect_refused");
    }
    if (packet.type === 3) {
      const pending = this.ackWaiters.get(packet.ackId);
      if (pending) {
        this.ackWaiters.delete(packet.ackId);
        pending.resolve(packet.data);
      }
      return;
    }
    if (packet.type !== 2 ||
        !Array.isArray(packet.data) ||
        packet.data.length !== 2 ||
        !SERVER_EVENTS.has(packet.data[0])) {
      throw protocolError("agent_socketio_event_invalid");
    }
    const event = Object.freeze({
      name: packet.data[0],
      payload: packet.data[1],
    });
    const eventBytes = Buffer.from(JSON.stringify(event), "utf8");
    if (eventBytes.length <= MAX_EVENT_HISTORY_BYTES) {
      this.eventHistory.push(eventBytes);
      this.eventHistoryBytes += eventBytes.length;
      while (this.eventHistoryBytes > MAX_EVENT_HISTORY_BYTES) {
        const removed = this.eventHistory.shift();
        this.eventHistoryBytes -= removed.length;
        removed.fill(0);
      }
    }
    const waiterIndex = this.eventWaiters.findIndex((waiter) =>
      waiter.names.has(event.name));
    if (waiterIndex >= 0) {
      this.eventWaiters.splice(waiterIndex, 1)[0].resolve(event);
      return;
    }
    if (this.events.length >= MAX_QUEUED_EVENTS ||
        this.eventQueueBytes + eventBytes.length > MAX_EVENT_HISTORY_BYTES) {
      throw protocolError("agent_socketio_queue_full");
    }
    this.events.push(event);
    this.eventQueueBytes += eventBytes.length;
  }

  scanEventsForMarker(marker) {
    if (typeof marker !== "string" || marker.length === 0 || marker.length > 256) {
      throw protocolError("agent_canary_handle_invalid");
    }
    let count = 0;
    const digest = createHash("sha256");
    for (const event of this.eventHistory) {
      digest.update(event);
      count += event.toString("utf8").split(marker).length - 1;
    }
    return Object.freeze({
      count,
      sha256: digest.digest("hex"),
      canaryFound: count > 0,
    });
  }

  async _waitForConnect(timeoutMs) {
    await new Promise((resolve, reject) => {
      const timer = this.timerApi.setTimeout(() => {
        this.connectWaiter = null;
        reject(protocolError("agent_socketio_connect_timeout"));
      }, timeoutMs);
      this.connectWaiter = {
        resolve: () => {
          this.timerApi.clearTimeout(timer);
          resolve();
        },
        reject: (error) => {
          this.timerApi.clearTimeout(timer);
          reject(error);
        },
      };
    });
  }
}

export function encodeWebSocketFrame(opcode, payload, options = {}) {
  return encodeFrame(opcode, payload, options);
}

export const WEBSOCKET_LIMITS = Object.freeze({
  maxFrameBytes: MAX_FRAME_BYTES,
  maxMessageBytes: MAX_MESSAGE_BYTES,
  maxQueuedMessages: MAX_QUEUED_MESSAGES,
  maxPendingWaiters: MAX_PENDING_WAITERS,
  maxQueuedEvents: MAX_QUEUED_EVENTS,
  maxEventHistoryBytes: MAX_EVENT_HISTORY_BYTES,
});
