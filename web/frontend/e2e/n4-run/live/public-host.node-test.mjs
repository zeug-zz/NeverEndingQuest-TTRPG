// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import { isPublicDnsHostname } from "./public-host.mjs";

test("public DNS hostname policy uses normalized exact labels", async (t) => {
  for (const [hostname, expected] of [
    ["example.org", true],
    ["play.neq.example.org", true],
    ["EXAMPLE.ORG", true],
    ["localhost", false],
    ["a.localhost", false],
    ["x.local", false],
    ["y.invalid", false],
    ["z.test", false],
    ["site.example", false],
    ["host.internal", false],
    ["device.lan", false],
    ["machine.home", false],
    ["service.corp", false],
    ["name", false],
    ["127.0.0.1", false],
    ["::1", false],
    ["[::1]", false],
    ["10.0.0.1", false],
    [".example.org", false],
    ["a..example.org", false],
    ["example.org.", false],
    ["example.org..", false],
    ["x.LOCAL", false],
    ["x.EXAMPLE", false],
    ["", false],
  ]) {
    await t.test(hostname || "(empty)", () => {
      assert.equal(isPublicDnsHostname(hostname), expected);
    });
  }
});
