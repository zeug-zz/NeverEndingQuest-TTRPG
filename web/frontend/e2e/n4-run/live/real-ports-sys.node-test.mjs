// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";

import { createNodeRealPortsSys } from "./real-ports-sys.mjs";

function createSpyHttpsClient(calls) {
  return {
    request(url, options, onResponse) {
      calls.push({ url, options });
      const request = new EventEmitter();
      request.write = () => {};
      request.destroy = (error) => {
        if (error) queueMicrotask(() => request.emit("error", error));
      };
      request.end = () => {
        options.lookup(url.hostname, { all: true }, (error, addresses) => {
          if (error) {
            request.emit("error", error);
            return;
          }
          calls.push({ resolved: addresses });
          const response = new EventEmitter();
          response.statusCode = 204;
          response.headers = {};
          onResponse(response);
          response.emit("end");
        });
      };
      return request;
    },
  };
}

test("bounded HTTPS request rejects any non-public DNS answer before connecting", async () => {
  for (const addresses of [
    [{ address: "127.0.0.1", family: 4 }],
    [
      { address: "8.8.8.8", family: 4 },
      { address: "10.0.0.1", family: 4 },
    ],
  ]) {
    const calls = [];
    const sys = createNodeRealPortsSys({
      resolveHost: async () => addresses,
      httpsClient: createSpyHttpsClient(calls),
    });
    await assert.rejects(
      sys.net.request("https://example.org/", {
        method: "HEAD",
        timeoutMs: 1000,
        maxResponseBytes: 1024,
      }),
      { code: "ERR_PUBLIC_DNS_REJECTED" },
    );
    assert.deepEqual(calls, []);
  }
});

test("bounded HTTPS request pins the validated public addresses and TLS hostname", async () => {
  const calls = [];
  const resolved = [{ address: "8.8.8.8", family: 4 }];
  const sys = createNodeRealPortsSys({
    resolveHost: async (hostname, options) => {
      assert.equal(hostname, "example.org");
      assert.deepEqual(options, { all: true, order: "verbatim" });
      return resolved;
    },
    httpsClient: createSpyHttpsClient(calls),
  });
  const response = await sys.net.request("https://example.org/", {
    method: "HEAD",
    timeoutMs: 1000,
    maxResponseBytes: 1024,
  });
  assert.equal(response.statusCode, 204);
  assert.equal(calls[0].options.agent, false);
  assert.equal(calls[0].options.servername, "example.org");
  assert.deepEqual(calls[1].resolved, resolved);
});

