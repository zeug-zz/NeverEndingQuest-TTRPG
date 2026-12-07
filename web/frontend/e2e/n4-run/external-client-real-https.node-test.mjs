// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";
import {
  assertRealAgentEnvironment,
  isPublicUnicastAddress,
  pinnedLookup,
  resolvePublicAddress,
  validateBookedHostname,
  validateBookedTargetUrl,
} from "./agent/real/pinned-origin.mjs";
import {
  createPinnedHttpsClient,
  HTTPS_CLIENT_LIMITS,
} from "./agent/real/https-client.mjs";

const HOST = "quest-lane.example.net";
const ORIGIN = `https://${HOST}`;
const PRELOGIN = "neq_player_prelogin=prelogin-value; Path=/; Max-Age=300; Secure; HttpOnly; SameSite=Strict";
const SESSION = "neq_player_session=session-value; Path=/; Max-Age=3600; Secure; HttpOnly; SameSite=Strict";
const CSRF = "C".repeat(32);

function response(status, headers = [], body = Buffer.alloc(0)) {
  const result = new EventEmitter();
  result.statusCode = status;
  result.rawHeaders = headers.flatMap(([name, value]) => [name, value]);
  result.complete = true;
  result.chunks = [Buffer.from(body)];
  result.destroyed = false;
  result.destroy = () => {
    result.destroyed = true;
  };
  result.resume = () => {};
  return result;
}

function makeTransport(responses, {
  resolver,
  env = {},
  now = () => 10_000,
} = {}) {
  const requests = [];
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
      request.body = body === undefined ? undefined : Buffer.from(body);
      requests.push(request);
      queueMicrotask(() => {
        const next = responses.shift();
        if (next === undefined) {
          request.emit("error", new Error("fake_response_unconfigured"));
          return;
        }
        if (next instanceof Error) {
          request.emit("error", next);
          return;
        }
        onResponse(next);
      });
    };
    return request;
  };
  const transport = createPinnedHttpsClient({
    hostname: HOST,
    resolver: resolver ?? (async (hostname, options) => {
      assert.equal(hostname, HOST);
      assert.deepEqual(options, { all: true, verbatim: true });
      return [{ address: "1.1.1.1", family: 4 }];
    }),
    requestFactory,
    env,
    now,
  });
  return { transport, requests };
}

function loginBody(password = "fixture-password") {
  return Buffer.from(JSON.stringify({ csrf_token: CSRF, password }));
}

test("public address classification rejects special, private, local, and transition ranges", () => {
  const publicAddresses = [
    "1.1.1.1",
    "8.8.8.8",
    "203.0.114.1",
    "2606:4700:4700::1111",
    "2001:4860:4860::8888",
  ];
  const deniedAddresses = [
    "0.1.2.3",
    "10.0.0.1",
    "100.64.0.1",
    "127.0.0.1",
    "169.254.1.1",
    "172.16.0.1",
    "192.0.0.8",
    "192.0.2.1",
    "192.31.196.1",
    "192.88.99.1",
    "192.168.1.1",
    "192.175.48.1",
    "198.18.0.1",
    "198.51.100.1",
    "203.0.113.1",
    "224.0.0.1",
    "240.0.0.1",
    "::",
    "::1",
    "::ffff:1.1.1.1",
    "64:ff9b::101:101",
    "100::1",
    "2001::1",
    "2001:db8::1",
    "2002:0808:0808::1",
    "3fff::1",
    "fc00::1",
    "fe80::1",
    "ff02::1",
  ];
  for (const address of publicAddresses) {
    assert.equal(isPublicUnicastAddress(address), true, address);
  }
  for (const address of deniedAddresses) {
    assert.equal(isPublicUnicastAddress(address), false, address);
  }
});

test("booked host and target require the exact lowercase public DNS origin", () => {
  assert.equal(validateBookedHostname(HOST), HOST);
  assert.equal(validateBookedTargetUrl(`${ORIGIN}/`, HOST).hostname, HOST);
  for (const hostname of [
    "LOCALHOST",
    "localhost",
    "host.local",
    "host.invalid",
    "host.test",
    "host.example",
    "127.0.0.1",
    "[::1]",
    "[2001:db8::1]",
    "[2606:4700::1]",
    "quest-lane.example.net.",
    "bad_label.example.net",
    "-bad.example.net",
    "bad-.example.net",
  ]) {
    assert.throws(() => validateBookedHostname(hostname));
  }
  for (const target of [
    `http://${HOST}/`,
    `https://${HOST}/path`,
    `https://${HOST}/?query=1`,
    `https://${HOST}/#fragment`,
    `https://user@${HOST}/`,
    `https://${HOST}:444/`,
    `https://other.example.net/`,
  ]) {
    assert.throws(() => validateBookedTargetUrl(target, HOST));
  }
});

test("DNS resolution rejects an unsafe mixed answer set and pins the exact SNI/Host address", async () => {
  await assert.rejects(
    resolvePublicAddress(HOST, async () => [
      { address: "1.1.1.1", family: 4 },
      { address: "10.0.0.1", family: 4 },
    ]),
    /agent_dns_non_public_answer/,
  );
  await assert.rejects(
    resolvePublicAddress(HOST, async () => []),
    /agent_dns_resolution_failed/,
  );

  let lookedUp;
  const lookup = pinnedLookup({
    hostname: HOST,
    address: "1.1.1.1",
    family: 4,
  });
  await new Promise((resolve, reject) => {
    lookup(HOST, {}, (error, address, family) => {
      if (error) reject(error);
      else {
        lookedUp = { address, family };
        resolve();
      }
    });
  });
  assert.deepEqual(lookedUp, { address: "1.1.1.1", family: 4 });
  await new Promise((resolve) => {
    lookup("other.example.net", {}, (error) => {
      assert.match(error.message, /agent_dns_hostname_mismatch/);
      resolve();
    });
  });

  const { transport, requests } = makeTransport([
    response(200, [["content-type", "text/html"]], "<html></html>"),
  ]);
  await transport.request({ endpoint: "shell" });
  const options = requests[0].options;
  assert.equal(options.hostname, HOST);
  assert.equal(options.servername, HOST);
  assert.equal(options.headers.Host, HOST);
  assert.equal(options.rejectUnauthorized, true);
  assert.equal(options.minVersion, "TLSv1.2");
  assert.equal(options.agent, false);
  await new Promise((resolve, reject) => {
    options.lookup(HOST, {}, (error, address, family) => {
      if (error) reject(error);
      else {
        assert.deepEqual({ address, family }, {
          address: "1.1.1.1",
          family: 4,
        });
        resolve();
      }
    });
  });
  assert.equal(requests[0].options.path, "/");
});

test("proxy and TLS override variables are refused by name, even when empty", () => {
  assert.doesNotThrow(() => assertRealAgentEnvironment({}));
  for (const name of [
    "HTTP_PROXY",
    "https_proxy",
    "ALL_PROXY",
    "no_proxy",
    "NODE_USE_ENV_PROXY",
    "NODE_TLS_REJECT_UNAUTHORIZED",
    "NODE_EXTRA_CA_CERTS",
    "SSL_CERT_FILE",
    "SSLKEYLOGFILE",
    "OPENSSL_CONF",
    "NODE_OPTIONS",
  ]) {
    assert.throws(
      () => assertRealAgentEnvironment({ [name]: "" }),
      /agent_(?:proxy|tls_override)_environment_refused/,
      name,
    );
    assert.throws(
      () => createPinnedHttpsClient({
        hostname: HOST,
        env: { [name]: "injected" },
        requestFactory() {
          assert.fail("request factory must not be reached");
        },
      }),
      /agent_(?:proxy|tls_override)_environment_refused/,
      name,
    );
  }
});

test("TLS/certificate errors fail closed and redirects are never followed", async () => {
  const failed = makeTransport([
    Object.assign(new Error("certificate verify failed"), {
      code: "CERT_HAS_EXPIRED",
    }),
  ]);
  await assert.rejects(
    failed.transport.request({ endpoint: "shell" }),
    /agent_request_unavailable/,
  );
  assert.equal(failed.requests.length, 1);
  assert.equal(failed.requests[0].options.rejectUnauthorized, true);

  const redirected = makeTransport([
    response(302, [["location", "https://other.example.net/"]]),
  ]);
  await assert.rejects(
    redirected.transport.request({ endpoint: "shell" }),
    /agent_redirect_refused/,
  );
  assert.equal(redirected.requests.length, 1);
  assert.equal(redirected.requests[0].options.path, "/");
});

test("cookies stay host-only, strict, secure, and scoped to the player flow", async () => {
  const { transport, requests } = makeTransport([
    response(200, [
      ["content-type", "text/html"],
      ["set-cookie", "neq_player_session=bad; Domain=example.net; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=300"],
      ["set-cookie", PRELOGIN],
    ], "<html><input name=\"csrf_token\" value=\"fixture\"></html>"),
    response(200, [
      ["content-type", "application/json"],
      ["set-cookie", SESSION],
    ], JSON.stringify({ csrf_token: CSRF, expires_at: 4_102_444_800 })),
    response(401, [["content-type", "application/json"]]),
    response(204),
  ]);
  await transport.request({ endpoint: "shell" });
  assert.equal(transport.hasCookie("neq_player_prelogin"), true);
  assert.equal(transport.hasCookie("neq_player_session"), false);
  await transport.request({
    endpoint: "login",
    headers: { "Content-Type": "application/json", Origin: ORIGIN },
    body: loginBody(),
  });
  assert.equal(transport.hasCookie("neq_player_session"), true);
  await transport.request({
    endpoint: "snapshot",
    headers: {
      Origin: ORIGIN,
      "X-NEQ-Client-Build": "a".repeat(32),
      "X-NEQ-Protocol-Version": "1",
    },
  });
  await transport.request({
    endpoint: "logout",
    headers: { "Content-Type": "application/json", Origin: ORIGIN },
    body: Buffer.from(JSON.stringify({ csrf_token: CSRF })),
  });

  assert.equal(requests[0].options.headers.Cookie, undefined);
  assert.equal(
    requests[1].options.headers.Cookie,
    "neq_player_prelogin=prelogin-value",
  );
  assert.equal(
    requests[2].options.headers.Cookie,
    "neq_player_session=session-value",
  );
  assert.equal(
    requests[3].options.headers.Cookie,
    "neq_player_session=session-value",
  );
  assert.equal(requests[1].options.path, "/api/player/login");
  assert.equal(requests[2].options.path, "/api/player/snapshot");
  assert.equal(requests[3].options.path, "/api/player/logout");
});

test("request, response, header, timeout, and endpoint caps are enforced", async () => {
  assert.throws(
    () => createPinnedHttpsClient({
      hostname: HOST,
      env: {},
      requestTimeoutMs: HTTPS_CLIENT_LIMITS.maxRequestTimeoutMs + 1,
    }),
    /agent_https_configuration_invalid/,
  );

  const oversizedRequest = makeTransport([]);
  await assert.rejects(
    oversizedRequest.transport.request({
      endpoint: "login",
      headers: { "Content-Type": "application/json", Origin: ORIGIN },
      body: Buffer.alloc(HTTPS_CLIENT_LIMITS.maxRequestBytes + 1),
    }),
    /agent_request_body_too_large/,
  );
  assert.equal(oversizedRequest.requests.length, 0);

  const oversizedResponse = makeTransport([
    response(200, [], Buffer.alloc(HTTPS_CLIENT_LIMITS.maxResponseBytes + 1)),
  ]);
  await assert.rejects(
    oversizedResponse.transport.request({ endpoint: "shell" }),
    /agent_response_too_large|agent_response_unavailable/,
  );
  assert.equal(oversizedResponse.requests.length, 1);

  const tooManyHeaders = makeTransport([
    response(200, Array.from({ length: HTTPS_CLIENT_LIMITS.maxHeaders + 1 },
      (_, index) => [`x-test-${index}`, "v"])),
  ]);
  await assert.rejects(
    tooManyHeaders.transport.request({ endpoint: "shell" }),
    /agent_response_headers_invalid/,
  );
  assert.equal(tooManyHeaders.requests.length, 1);

  const allowlist = makeTransport([
    response(200, [["content-type", "text/html"]], "<html></html>"),
  ]);
  await assert.rejects(
    allowlist.transport.request({ endpoint: "media", path: "/anything" }),
    /agent_route_refused/,
  );
  await allowlist.transport.request({
    endpoint: "shell",
    path: "/api/n4/host/snapshot",
  });
  assert.equal(allowlist.requests.length, 1);
  assert.equal(allowlist.requests[0].options.path, "/");
});
