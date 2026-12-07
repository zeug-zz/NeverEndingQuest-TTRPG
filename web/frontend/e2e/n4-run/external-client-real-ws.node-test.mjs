// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { EventEmitter } from "node:events";
import test from "node:test";
import { createPinnedHttpsClient } from "./agent/real/https-client.mjs";
import {
  encodeWebSocketFrame,
  SocketIoPlayerSession,
  WebSocketConnection,
  WEBSOCKET_LIMITS,
} from "./agent/real/ws-client.mjs";

const HOST = "quest-lane.example.net";
const ORIGIN = `https://${HOST}`;
const CSRF = "C".repeat(32);

function serverFrame(opcode, payload, { fin = true } = {}) {
  const bytes = Buffer.isBuffer(payload) ? payload : Buffer.from(payload);
  if (bytes.length >= 126) throw new TypeError("test_frame_too_large");
  return Buffer.concat([
    Buffer.from([(fin ? 0x80 : 0) | opcode, bytes.length]),
    bytes,
  ]);
}

function decodeClientText(frame) {
  assert.equal((frame[1] & 0x80) !== 0, true);
  const lengthCode = frame[1] & 0x7f;
  let length = lengthCode;
  let offset = 2;
  if (lengthCode === 126) {
    length = frame.readUInt16BE(2);
    offset = 4;
  } else if (lengthCode === 127) {
    length = Number(frame.readBigUInt64BE(2));
    offset = 10;
  }
  const mask = frame.subarray(offset, offset + 4);
  const payload = Buffer.from(frame.subarray(offset + 4, offset + 4 + length));
  for (let index = 0; index < payload.length; index += 1) {
    payload[index] ^= mask[index & 3];
  }
  return { opcode: frame[0] & 0x0f, payload };
}

class FakeSocket extends EventEmitter {
  constructor(onWrite = () => {}) {
    super();
    this.writes = [];
    this.destroyed = false;
    this.onWrite = onWrite;
  }

  write(frame) {
    this.writes.push(Buffer.from(frame));
    this.onWrite(Buffer.from(frame));
    return true;
  }

  end() {
    this.ended = true;
  }

  destroy() {
    this.destroyed = true;
    this.emit("close");
  }

  deliver(frame) {
    this.emit("data", frame);
  }
}

function engineOpenFrame({
  sid = "short-sid",
  pingInterval = 25_000,
  pingTimeout = 20_000,
  maxPayload = 1024,
} = {}) {
  return serverFrame(1, `0${JSON.stringify({
    sid,
    upgrades: ["websocket"],
    pingInterval,
    pingTimeout,
    maxPayload,
  })}`);
}

function connectTransport(socket, head = engineOpenFrame()) {
  const calls = [];
  return {
    calls,
    async openWebSocket(input) {
      calls.push(input);
      return { socket, head };
    },
  };
}

function httpResponse(status, headers = [], body = Buffer.alloc(0)) {
  const response = new EventEmitter();
  response.statusCode = status;
  response.rawHeaders = headers.flatMap(([name, value]) => [name, value]);
  response.complete = true;
  response.chunks = [Buffer.from(body)];
  response.destroyed = false;
  response.destroy = () => {
    response.destroyed = true;
  };
  return response;
}

function makePinnedTransport(handshake) {
  const requests = [];
  const socket = new FakeSocket();
  const resolverCalls = [];
  const requestFactory = (options, onResponse) => {
    const request = new EventEmitter();
    request.options = options;
    request.setTimeout = (milliseconds) => {
      request.timeoutMs = milliseconds;
    };
    request.destroy = () => {
      request.destroyed = true;
    };
    request.end = (body) => {
      requests.push({
        options,
        body: body === undefined ? undefined : Buffer.from(body),
        request,
      });
      queueMicrotask(() => {
        if (options.path === "/") {
          onResponse(httpResponse(200, [[
            "Set-Cookie",
            "neq_player_prelogin=prelogin-value; Path=/; Max-Age=300; Secure; HttpOnly; SameSite=Strict",
          ]]));
          return;
        }
        if (options.path === "/api/player/login") {
          onResponse(httpResponse(200, [[
            "Set-Cookie",
            "neq_player_session=session-value; Path=/; Max-Age=3600; Secure; HttpOnly; SameSite=Strict",
          ]]));
          return;
        }
        handshake({ options, request, socket });
      });
    };
    return request;
  };
  const transport = createPinnedHttpsClient({
    hostname: HOST,
    resolver: async (hostname, options) => {
      resolverCalls.push([hostname, options]);
      return [{ address: "1.1.1.1", family: 4 }];
    },
    requestFactory,
    env: {},
    now: () => 10_000,
  });
  return { transport, requests, resolverCalls, socket };
}

async function establishPlayerCookie(transport) {
  await transport.request({ endpoint: "shell" });
  await transport.request({
    endpoint: "login",
    headers: {
      "Content-Type": "application/json",
      Origin: ORIGIN,
    },
    body: Buffer.from(JSON.stringify({
      csrf_token: CSRF,
      password: "fixture-password",
    })),
  });
}

function validUpgrade({ options, request, socket }, acceptOverride) {
  const key = options.headers["Sec-WebSocket-Key"];
  const accept = createHash("sha1")
    .update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`)
    .digest("base64");
  const response = httpResponse(101, [
    ["Upgrade", "websocket"],
    ["Connection", "keep-alive, Upgrade"],
    ["Sec-WebSocket-Accept", acceptOverride ?? accept],
  ]);
  request.emit("upgrade", response, socket, Buffer.alloc(0));
}

test("client frames are masked and bounded, and the socket responds to ping", () => {
  const socket = new FakeSocket();
  const connection = new WebSocketConnection(socket, {
    randomBytes: () => Buffer.from([1, 2, 3, 4]),
  });
  connection.sendText("client payload");
  const sent = decodeClientText(socket.writes[0]);
  assert.equal(sent.opcode, 1);
  assert.equal(sent.payload.toString("utf8"), "client payload");
  assert.equal(socket.writes[0][1] & 0x80, 0x80);

  socket.deliver(serverFrame(9, "ping"));
  const pong = decodeClientText(socket.writes[1]);
  assert.equal(pong.opcode, 10);
  assert.equal(pong.payload.toString("utf8"), "ping");
  assert.equal(
    WEBSOCKET_LIMITS.maxMessageBytes,
    1024 * 1024,
  );
  connection.close();
});

test("incoming fragmented text is assembled; malformed, binary, and oversized frames close", async () => {
  const socket = new FakeSocket();
  const connection = new WebSocketConnection(socket);
  const received = connection.receiveText();
  socket.deliver(Buffer.concat([
    serverFrame(1, "hello ", { fin: false }),
    serverFrame(0, "world"),
  ]));
  assert.equal(await received, "hello world");
  connection.close();

  for (const [frame, expected] of [
    [serverFrame(2, "binary"), /agent_websocket_binary_refused/],
    [Buffer.from([0x81, 0x80, 1, 2, 3, 4]), /agent_websocket_frame_invalid/],
    [serverFrame(1, Buffer.from([0xff])), /agent_websocket_utf8_invalid/],
  ]) {
    const invalidSocket = new FakeSocket();
    const invalid = new WebSocketConnection(invalidSocket);
    invalidSocket.deliver(frame);
    await assert.rejects(invalid.receiveText(), expected);
    assert.equal(invalidSocket.destroyed, true);
  }

  const oversizedSocket = new FakeSocket();
  const oversized = new WebSocketConnection(oversizedSocket, {
    maxFrameBytes: 2,
    maxMessageBytes: 2,
  });
  oversizedSocket.deliver(Buffer.from([
    0x81, 5, 0x6c, 0x61, 0x72, 0x67, 0x65,
  ]));
  await assert.rejects(
    oversized.receiveText(),
    /agent_websocket_frame_too_large|agent_websocket_message_too_large/,
  );
});

test("receive waiters are bounded and transport closure rejects pending reads", async () => {
  const socket = new FakeSocket();
  const connection = new WebSocketConnection(socket);
  const waiters = Array.from({ length: 128 }, () => connection.receiveText());
  await assert.rejects(
    connection.receiveText(),
    /agent_websocket_waiter_limit/,
  );
  assert.equal(connection.waiters.length, 128);
  connection._terminate(new TypeError("agent_websocket_closed"));
  const outcomes = await Promise.allSettled(waiters);
  assert.equal(outcomes.every((outcome) => outcome.status === "rejected"), true);
});

test("Socket.IO handshake accepts Engine.IO session IDs and bounds auth, events, and heartbeat", async () => {
  let socket;
  socket = new FakeSocket((frame) => {
    const { payload } = decodeClientText(frame);
    const text = payload.toString("utf8");
    if (text.startsWith("40/player,")) {
      socket.deliver(serverFrame(1, "40/player,{}"));
    } else if (text.startsWith("42/player,")) {
      const match = /^42\/player,([0-9]+)(.*)$/.exec(text);
      if (match) {
        socket.deliver(serverFrame(
          1,
          `43/player,${match[1]}{"accepted":true}`,
        ));
      }
    }
  });
  const transport = connectTransport(socket);
  const session = await SocketIoPlayerSession.connect({
    transport,
    auth: {
      client_build_id: "a".repeat(32),
      protocol_version: 1,
    },
    randomBytes: () => Buffer.from([1, 2, 3, 4]),
  });
  assert.deepEqual(transport.calls, [{ timeout_ms: 30_000 }]);
  assert.equal(session.heartbeatTimeoutMs, 45_000);
  assert.equal(
    decodeClientText(socket.writes[0]).payload.toString("utf8")
      .startsWith("40/player,"),
    true,
  );

  const ack = await session.emitWithAck(
    "player.snapshot.request",
    {
      schema_version: 1,
      instance_id: "A".repeat(32),
      session_epoch: "B".repeat(32),
    },
  );
  assert.equal(ack.accepted, true);
  assert.equal(Object.getPrototypeOf(ack), null);

  socket.deliver(serverFrame(
    1,
    `42/player,${JSON.stringify(["player.event", { cursor: 1 }])}`,
  ));
  const event = await session.waitForEvent(["player.event"]);
  assert.equal(event.name, "player.event");
  assert.equal(event.payload.cursor, 1);
  assert.equal(Object.getPrototypeOf(event.payload), null);
  session.close();
});

test("Socket.IO rejects invalid handshake, auth, namespace, and message queues", async () => {
  const shortPing = connectTransport(
    new FakeSocket(),
    engineOpenFrame({ pingInterval: 999 }),
  );
  await assert.rejects(
    SocketIoPlayerSession.connect({
      transport: shortPing,
      auth: {
        client_build_id: "a".repeat(32),
        protocol_version: 1,
      },
    }),
    /agent_engineio_open_invalid/,
  );

  const duplicateOpen = connectTransport(
    new FakeSocket(),
    serverFrame(1, `0{"sid":"first","sid":"second","upgrades":["websocket"],"pingInterval":25000,"pingTimeout":20000}`),
  );
  await assert.rejects(
    SocketIoPlayerSession.connect({
      transport: duplicateOpen,
      auth: {
        client_build_id: "a".repeat(32),
        protocol_version: 1,
      },
    }),
    /agent_engineio_open_invalid/,
  );

  const invalidAuth = connectTransport(new FakeSocket());
  await assert.rejects(
    SocketIoPlayerSession.connect({
      transport: invalidAuth,
      auth: {
        client_build_id: "a".repeat(32),
        protocol_version: 1,
        extra: true,
      },
    }),
    /agent_socketio_configuration_invalid/,
  );
  assert.equal(invalidAuth.calls.length, 0);

  let wrongNamespaceSocket;
  wrongNamespaceSocket = new FakeSocket((frame) => {
    const text = decodeClientText(frame).payload.toString("utf8");
    if (text.startsWith("40/player,")) {
      wrongNamespaceSocket.deliver(serverFrame(1, "40/host,{}"));
    }
  });
  await assert.rejects(
    SocketIoPlayerSession.connect({
      transport: connectTransport(wrongNamespaceSocket),
      auth: {
        client_build_id: "a".repeat(32),
        protocol_version: 1,
      },
    }),
    /agent_socketio_namespace_refused/,
  );
  assert.equal(wrongNamespaceSocket.ended, true);
});

test("real WebSocket upgrade pins public DNS, SNI, TLS, origin, and session cookie", async () => {
  const fixture = makePinnedTransport((input) => validUpgrade(input));
  await establishPlayerCookie(fixture.transport);
  const opened = await fixture.transport.openWebSocket({ timeout_ms: 5_000 });
  const request = fixture.requests.at(-1);
  assert.equal(opened.socket, fixture.socket);
  assert.equal(Buffer.isBuffer(opened.head), true);
  assert.equal(fixture.requests.length, 3);
  assert.deepEqual(fixture.resolverCalls, [
    [HOST, { all: true, verbatim: true }],
    [HOST, { all: true, verbatim: true }],
    [HOST, { all: true, verbatim: true }],
  ]);
  assert.equal(request.options.hostname, HOST);
  assert.equal(request.options.port, 443);
  assert.equal(request.options.path, "/socket.io/?EIO=4&transport=websocket");
  assert.equal(request.options.servername, HOST);
  assert.equal(request.options.rejectUnauthorized, true);
  assert.equal(request.options.minVersion, "TLSv1.2");
  assert.equal(request.options.agent, false);
  assert.equal(request.options.checkServerIdentity, undefined);
  assert.equal(
    request.options.headers.Cookie,
    "neq_player_session=session-value",
  );
  assert.equal(request.options.headers.Cookie.includes("prelogin-value"), false);
  const pinnedAddress = await new Promise((resolve, reject) => {
    request.options.lookup(HOST, {}, (error, address, family) => {
      if (error) reject(error);
      else resolve({ address, family });
    });
  });
  assert.deepEqual(pinnedAddress, { address: "1.1.1.1", family: 4 });
  const hostnameMismatch = await new Promise((resolve) => {
    request.options.lookup("attacker.example.net", {}, (error) => {
      resolve(error?.code);
    });
  });
  assert.equal(hostnameMismatch, "agent_dns_hostname_mismatch");
});

test("WebSocket redirects and invalid upgrades are destroyed without following or draining", async () => {
  let redirectResponse;
  const redirectFixture = makePinnedTransport(({ request }) => {
    redirectResponse = httpResponse(302, [["Location", "https://elsewhere.invalid/"]]);
    redirectResponse.resumed = false;
    redirectResponse.resume = () => {
      redirectResponse.resumed = true;
    };
    request.emit("response", redirectResponse);
  });
  await establishPlayerCookie(redirectFixture.transport);
  await assert.rejects(
    redirectFixture.transport.openWebSocket({ timeout_ms: 5_000 }),
    /agent_redirect_refused/,
  );
  assert.equal(redirectResponse.destroyed, true);
  assert.equal(redirectResponse.resumed, false);
  assert.equal(redirectFixture.requests.length, 3);

  const invalidFixture = makePinnedTransport((input) =>
    validUpgrade(input, "invalid-accept"),
  );
  await establishPlayerCookie(invalidFixture.transport);
  await assert.rejects(
    invalidFixture.transport.openWebSocket({ timeout_ms: 5_000 }),
    /agent_websocket_upgrade_invalid/,
  );
  assert.equal(invalidFixture.socket.destroyed, true);
  assert.equal(invalidFixture.requests.length, 3);
});
