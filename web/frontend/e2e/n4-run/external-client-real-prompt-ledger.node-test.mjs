// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import {
  constants as fsConstants,
} from "node:fs";
import * as nativeFs from "node:fs/promises";
import { join, resolve } from "node:path";
import test from "node:test";
import {
  LEDGER_FS_MODES,
  createPrivateReplayLedgerFs,
  createDefaultPrivateReplayLedgerFs,
} from "./agent/real/ledger-fs.mjs";
import {
  readAgentTokenNoEcho,
} from "./agent/real/tty-prompt.mjs";

const TOKEN = "Q".repeat(43);
const TOKEN_SHA256 = "1".repeat(64);
const CONSUMED_AT = "2030-04-05T09:35:00Z";

function makeFakeTty({ inputError, restoreError } = {}) {
  const events = [];
  class FakeInput extends EventEmitter {
    constructor() {
      super();
      this.isTTY = true;
      this.isRaw = false;
    }

    isPaused() {
      return true;
    }

    setRawMode(value) {
      events.push(`raw-${value}`);
      if (value === false && restoreError) throw new Error("restore_failed");
      this.isRaw = value;
    }

    resume() {
      events.push("resume");
      queueMicrotask(() => {
        if (inputError) this.emit("error", new Error("input_failed"));
        else this.emit("data", Buffer.from(`${TOKEN}\n`));
      });
    }

    pause() {
      events.push("pause");
    }
  }
  const input = new FakeInput();
  const output = {
    isTTY: true,
    writes: [],
    write(value) {
      this.writes.push(value);
      events.push("output");
      return true;
    },
  };
  return { input, output, events };
}

async function makeTestDirectory() {
  const scratchParent = resolve(process.cwd(), "tmp");
  await nativeFs.mkdir(scratchParent, { recursive: true, mode: 0o700 });
  return nativeFs.mkdtemp(join(scratchParent, "n4-real-agent-ledger-"));
}

function confinedFs(root, events) {
  const absoluteRoot = resolve(root);
  const checkedPath = (value) => {
    const full = resolve(value);
    if (full !== absoluteRoot && !full.startsWith(`${absoluteRoot}/`)) {
      throw new Error("test_filesystem_escape");
    }
    events.push(full);
    return value;
  };
  return Object.freeze({
    async mkdir(path, options) {
      checkedPath(path);
      return nativeFs.mkdir(path, options);
    },
    async lstat(path) {
      checkedPath(path);
      return nativeFs.lstat(path);
    },
    async open(path, flags, mode) {
      checkedPath(path);
      return nativeFs.open(path, flags, mode);
    },
    async rename(from, to) {
      checkedPath(from);
      checkedPath(to);
      return nativeFs.rename(from, to);
    },
    async unlink(path) {
      checkedPath(path);
      return nativeFs.unlink(path);
    },
  });
}

test("hidden TTY prompt reads a token without echo and restores terminal state", async () => {
  const tty = makeFakeTty();
  const token = await readAgentTokenNoEcho(tty);
  assert.equal(token, TOKEN);
  assert.equal(tty.input.isRaw, false);
  assert.deepEqual(tty.events, [
    "raw-true",
    "output",
    "resume",
    "raw-false",
    "pause",
    "output",
  ]);
  assert.equal(tty.output.writes.some((value) => value.includes(TOKEN)), false);
});

test("hidden prompt refuses non-TTY, input failure, and terminal restoration failure", async () => {
  await assert.rejects(
    readAgentTokenNoEcho({
      input: { isTTY: false },
      output: { isTTY: true, write() {} },
    }),
    /agent_prompt_tty_required/,
  );

  const failedInput = makeFakeTty({ inputError: true });
  await assert.rejects(
    readAgentTokenNoEcho(failedInput),
    /agent_prompt_input_failed/,
  );
  assert.equal(failedInput.output.writes.some((value) =>
    value.includes(TOKEN)
  ), false);

  const failedRestore = makeFakeTty({ restoreError: true });
  await assert.rejects(
    readAgentTokenNoEcho(failedRestore),
    /agent_prompt_restore_failed/,
  );
});

test("private replay ledger creates only hash/consumption evidence in confined mode-0600 storage", async (t) => {
  const root = await makeTestDirectory();
  t.after(async () => nativeFs.rm(root, { recursive: true, force: true }));
  const fsEvents = [];
  const ledger = createPrivateReplayLedgerFs({
    directory: join(root, "ledger"),
    fsModule: confinedFs(root, fsEvents),
  });

  const consumed = await ledger.consumeReplayLedger({
    tokenSha256: TOKEN_SHA256,
    consumedAt: CONSUMED_AT,
    mode: LEDGER_FS_MODES.file,
    currentUserOnly: true,
    createOnly: true,
    storeOnlyHashAndConsumption: true,
  });
  assert.equal(consumed.consumed, true);
  assert.equal(consumed.uses, 1);
  assert.match(consumed.ledgerSha256, /^[a-f0-9]{64}$/);

  const directoryStat = await nativeFs.lstat(join(root, "ledger"));
  const ledgerPath = join(root, "ledger", `replay-${TOKEN_SHA256}.json`);
  const fileStat = await nativeFs.lstat(ledgerPath);
  const document = await nativeFs.readFile(ledgerPath, "utf8");
  assert.equal(directoryStat.isDirectory(), true);
  assert.equal(directoryStat.mode & 0o7777, LEDGER_FS_MODES.directory);
  assert.equal(fileStat.isFile(), true);
  assert.equal(fileStat.mode & 0o7777, LEDGER_FS_MODES.file);
  assert.equal(document.includes(TOKEN), false);
  assert.deepEqual(JSON.parse(document), {
    schema_id: "n4-agent-replay-ledger.v1",
    token_sha256: TOKEN_SHA256,
    consumed_at_utc: CONSUMED_AT,
  });
  assert.ok(fsEvents.length > 0);
  assert.equal(fsEvents.every((path) => {
    const full = resolve(path);
    return full === root || full.startsWith(`${root}/`);
  }), true);

  const replay = await ledger.consumeReplayLedger({
    tokenSha256: TOKEN_SHA256,
    consumedAt: CONSUMED_AT,
    mode: LEDGER_FS_MODES.file,
    currentUserOnly: true,
    createOnly: true,
    storeOnlyHashAndConsumption: true,
  });
  assert.equal(replay.consumed, false);
  assert.equal(replay.uses, 1);
  assert.equal(replay.consumedAt, CONSUMED_AT);
});

test("private ledger rejects unsafe symlinks, unsupported Windows ACLs, and malformed policy", async (t) => {
  const root = await makeTestDirectory();
  t.after(async () => nativeFs.rm(root, { recursive: true, force: true }));
  const unsafePath = join(root, "ledger-link");
  await nativeFs.symlink(join(root, "missing-target"), unsafePath);
  const ledger = createPrivateReplayLedgerFs({
    directory: unsafePath,
    fsModule: confinedFs(root, []),
  });
  await assert.rejects(
    ledger.consumeReplayLedger({
      tokenSha256: TOKEN_SHA256,
      consumedAt: CONSUMED_AT,
      mode: 0o600,
      currentUserOnly: true,
      createOnly: true,
      storeOnlyHashAndConsumption: true,
    }),
    /agent_private_ledger_directory_unsafe/,
  );

  assert.throws(
    () => createPrivateReplayLedgerFs({
      directory: join(root, "windows"),
      platform: "win32",
      uid: 1,
      fsModule: confinedFs(root, []),
    }),
    /windows_private_ledger_unavailable/,
  );
  assert.throws(
    () => createDefaultPrivateReplayLedgerFs({
      platform: "win32",
      uid: 1,
      fsModule: confinedFs(root, []),
    }),
    /windows_private_ledger_unavailable/,
  );
  assert.throws(
    () => createPrivateReplayLedgerFs({
      directory: join(root, "no-nofollow"),
      fsModule: {
        mkdir: async () => {},
        lstat: async () => {},
        open: async () => {
          throw new Error("unexpected_open");
        },
        unlink: async () => {},
      },
    }),
    /agent_private_ledger_unavailable/,
  );
  await assert.rejects(
    ledger.consumeReplayLedger({
      tokenSha256: TOKEN_SHA256,
      consumedAt: CONSUMED_AT,
      mode: 0o644,
      currentUserOnly: true,
      createOnly: true,
      storeOnlyHashAndConsumption: true,
    }),
    /agent_private_ledger_request_invalid/,
  );
  assert.equal(Boolean(fsConstants.O_NOFOLLOW), true);
});

test("private ledger rejects extra, duplicate, and non-canonical stored fields", async (t) => {
  const root = await makeTestDirectory();
  t.after(async () => nativeFs.rm(root, { recursive: true, force: true }));
  const records = [
    `{"consumed_at_utc":"${CONSUMED_AT}","leaked_token":"${TOKEN}","schema_id":"n4-agent-replay-ledger.v1","token_sha256":"${TOKEN_SHA256}"}`,
    `{"schema_id":"n4-agent-replay-ledger.v1","schema_id":"n4-agent-replay-ledger.v1","token_sha256":"${TOKEN_SHA256}","consumed_at_utc":"${CONSUMED_AT}"}`,
    `{"schema_id":"n4-agent-replay-ledger.v1","token_sha256":"${TOKEN_SHA256}","consumed_at_utc":"${CONSUMED_AT}"}`,
  ];
  const paths = [
    join(root, "extra"),
    join(root, "duplicate"),
    join(root, "noncanonical"),
  ];
  for (let index = 0; index < records.length; index += 1) {
    const directory = paths[index];
    await nativeFs.mkdir(directory, { mode: LEDGER_FS_MODES.directory });
    const ledgerPath = join(directory, `replay-${TOKEN_SHA256}.json`);
    await nativeFs.writeFile(ledgerPath, records[index], {
      mode: LEDGER_FS_MODES.file,
    });
    const ledger = createPrivateReplayLedgerFs({
      directory,
      fsModule: confinedFs(root, []),
    });
    await assert.rejects(
      ledger.consumeReplayLedger({
        tokenSha256: TOKEN_SHA256,
        consumedAt: CONSUMED_AT,
        mode: LEDGER_FS_MODES.file,
        currentUserOnly: true,
        createOnly: true,
        storeOnlyHashAndConsumption: true,
      }),
      /agent_private_ledger_file_invalid/,
    );
  }
});
