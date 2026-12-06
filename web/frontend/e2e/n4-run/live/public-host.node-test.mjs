// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import {
  isPublicDnsHostname,
  isPublicIpAddress,
} from "./public-host.mjs";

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
    ["bad_label.example.org", false],
    ["has space.example.org", false],
    ["-leading.example.org", false],
    ["trailing-.example.org", false],
    ["a".repeat(64) + ".example.org", false],
    ["x.LOCAL", false],
    ["x.EXAMPLE", false],
    ["", false],
  ]) {
    await t.test(hostname || "(empty)", () => {
      assert.equal(isPublicDnsHostname(hostname), expected);
    });
  }
});

test("public peer address policy rejects non-global and special-use DNS answers", async (t) => {
  for (const [address, family, expected] of [
    ["8.8.8.8", 4, true],
    ["1.1.1.1", 4, true],
    ["0.1.2.3", 4, false],
    ["10.0.0.1", 4, false],
    ["100.64.0.1", 4, false],
    ["127.0.0.1", 4, false],
    ["169.254.10.20", 4, false],
    ["172.31.2.3", 4, false],
    ["192.168.1.2", 4, false],
    ["192.0.2.1", 4, false],
    ["198.18.0.1", 4, false],
    ["198.51.100.2", 4, false],
    ["203.0.113.2", 4, false],
    ["224.0.0.1", 4, false],
    ["255.255.255.255", 4, false],
    ["2001:4860:4860::8888", 6, true],
    ["2606:4700:4700::1111", 6, true],
    ["::1", 6, false],
    ["fe80::1", 6, false],
    ["fc00::1", 6, false],
    ["2001:db8::1", 6, false],
    ["2002:0808:0808::1", 6, false],
    ["::ffff:8.8.8.8", 6, false],
    ["8.8.8.8", 6, false],
  ]) {
    await t.test(address, () => {
      assert.equal(isPublicIpAddress(address, family), expected);
    });
  }
});
