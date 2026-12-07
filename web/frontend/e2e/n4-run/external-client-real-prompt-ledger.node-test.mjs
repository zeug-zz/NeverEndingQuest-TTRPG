// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { createHash } from "node:crypto";
import {
  constants as fsConstants,
} from "node:fs";
import * as nativeFs from "node:fs/promises";
import { join, resolve } from "node:path";
import { win32 as winPath } from "node:path";
import test from "node:test";
import {
  LEDGER_FS_MODES,
  createPrivateReplayLedgerFs,
  createDefaultPrivateReplayLedgerFs,
} from "./agent/real/ledger-fs.mjs";
import {
  readAgentTokenNoEcho,
} from "./agent/real/tty-prompt.mjs";
import {
  createWindowsPrivateAclAdapter,
  validateWindowsPrivatePath,
  WINDOWS_PRIVATE_ACL_PROCESS_POLICY,
  WINDOWS_PRIVATE_ACL_SCRIPT,
  WINDOWS_PRIVATE_ACL_SCRIPT_SHA256,
} from "./agent/real/windows-private-acl.mjs";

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

function fakeWindowsStat(kind, { reparse = false } = {}) {
  return {
    attributes: reparse ? 0x400 : 0,
    isDirectory: () => kind === "directory",
    isFile: () => kind === "file",
    isSymbolicLink: () => reparse,
  };
}

function makeWindowsSystemFs({
  missingPowerShell = false,
  reparsePowerShell = false,
  powerShellKind = "file",
  reparsePath,
  mismatchedRealPath,
  missingAttributesPath,
} = {}) {
  const entries = new Map([
    ["C:\\Windows", fakeWindowsStat("directory")],
    ["C:\\Windows\\System32", fakeWindowsStat("directory")],
    ["C:\\Windows\\System32\\WindowsPowerShell", fakeWindowsStat("directory")],
    ["C:\\Windows\\System32\\WindowsPowerShell\\v1.0", fakeWindowsStat("directory")],
    ["C:\\Temp", fakeWindowsStat("directory")],
    ["C:\\Users", fakeWindowsStat("directory")],
    ["C:\\Users\\Operator", fakeWindowsStat("directory")],
    ["C:\\Users\\Operator\\AppData", fakeWindowsStat("directory")],
    ["C:\\Users\\Operator\\AppData\\Local", fakeWindowsStat("directory")],
    ["C:\\Users\\Operator\\AppData\\Local\\.n4-agent", fakeWindowsStat("directory")],
    ["C:\\Users\\Operator\\AppData\\Local\\.n4-agent\\ledger", fakeWindowsStat("directory")],
    ["C:\\Users\\Operator\\AppData\\Local\\.n4-agent\\ledger\\marker", fakeWindowsStat("file")],
    ["C:\\Users\\Operator\\AppData\\Local\\ledger", fakeWindowsStat("directory")],
    ["C:\\Users\\Operator\\AppData\\Local\\ledger\\marker", fakeWindowsStat("file")],
  ]);
  if (reparsePath) entries.set(reparsePath, fakeWindowsStat("directory", { reparse: true }));
  if (missingAttributesPath) {
    const stat = fakeWindowsStat("directory");
    delete stat.attributes;
    entries.set(missingAttributesPath, stat);
  }
  if (!missingPowerShell) {
    entries.set(
      "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe",
      fakeWindowsStat(powerShellKind, { reparse: reparsePowerShell }),
    );
  }
  return Object.freeze({
    lstatSync(value) {
      const stat = entries.get(winPath.normalize(value));
      if (!stat) {
        const error = new Error("missing");
        error.code = "ENOENT";
        throw error;
      }
      return stat;
    },
    realpathSync(value) {
      const normalized = winPath.normalize(value);
      if (reparsePowerShell &&
          normalized === "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe") {
        return "C:\\Other\\powershell.exe";
      }
      if (mismatchedRealPath &&
          normalized === winPath.normalize(mismatchedRealPath)) {
        return "C:\\Other\\aliased-path";
      }
      return normalized;
    },
  });
}

function makeWindowsAclHarness({
  stdoutFor = (operation) => Buffer.from(
    `${JSON.stringify({ operation, ok: true, code: "ok", value: "" })}\n`,
    "utf8",
  ),
  stderr = Buffer.alloc(0),
  processError = null,
  execThrow = null,
  fsModule = makeWindowsSystemFs(),
} = {}) {
  const calls = [];
  const env = {
    SystemRoot: "C:\\Windows",
    windir: "C:\\Windows",
    SystemDrive: "C:",
    TEMP: "C:\\Temp",
    TMP: "C:\\Temp",
    USERPROFILE: "C:\\Users\\Operator",
    LOCALAPPDATA: "C:\\Users\\Operator\\AppData\\Local",
    PATH: "must-not-inherit",
    PATHEXT: "must-not-inherit",
    COMSPEC: "must-not-inherit",
    PSModulePath: "must-not-inherit",
    NODE_OPTIONS: "must-not-inherit",
    HTTPS_PROXY: "must-not-inherit",
  };
  const execFile = (file, args, options, callback) => {
    const call = { file, args, options, stdin: null };
    calls.push(call);
    if (execThrow) throw execThrow;
    return {
      stdin: {
        on() {},
        end(value) {
          call.stdin = value;
          const request = JSON.parse(value);
          callback(
            processError,
            processError ? Buffer.alloc(0) : stdoutFor(request.operation, request),
            stderr,
          );
        },
      },
    };
  };
  const adapter = createWindowsPrivateAclAdapter({
    env,
    platform: "win32",
    fsModule,
    execFile,
  });
  return { adapter, calls, env };
}

function validWindowsAclLine(operation, value = "") {
  return Buffer.from(
    `${JSON.stringify({ operation, ok: true, code: "ok", value })}\n`,
    "utf8",
  );
}

function makeVirtualWindowsLedger({
  unsafeParent = false,
  failFileVerify = false,
  existingAgentDirectory = true,
} = {}) {
  const events = [];
  const entries = new Map([
    ["C:\\Data", { kind: "directory", data: Buffer.alloc(0) }],
    ...(existingAgentDirectory
      ? [["C:\\Data\\.n4-agent", { kind: "directory", data: Buffer.alloc(0) }]]
      : []),
  ]);
  const statFor = (entry) => ({
    size: entry.data.length,
    attributes: 0,
    isDirectory: () => entry.kind === "directory",
    isFile: () => entry.kind === "file",
    isSymbolicLink: () => false,
  });
  const fsModule = {
    async mkdir(path) {
      events.push(["mkdir", path]);
      if (entries.has(path)) {
        const error = new Error("exists");
        error.code = "EEXIST";
        throw error;
      }
      if (!entries.has(winPath.dirname(path))) {
        throw new Error("missing-parent");
      }
      entries.set(path, { kind: "directory", data: Buffer.alloc(0) });
    },
    async lstat(path) {
      events.push(["lstat", path]);
      const entry = entries.get(path);
      if (!entry) {
        const error = new Error("missing");
        error.code = "ENOENT";
        throw error;
      }
      return statFor(entry);
    },
    async open(path, flags) {
      events.push(["open", path, flags]);
      let entry = entries.get(path);
      if ((flags & fsConstants.O_EXCL) !== 0) {
        if (entry) {
          const error = new Error("exists");
          error.code = "EEXIST";
          throw error;
        }
        entry = { kind: "file", data: Buffer.alloc(0) };
        entries.set(path, entry);
      }
      if (!entry || entry.kind !== "file") throw new Error("bad-file");
      return {
        async writeFile(value) {
          events.push(["write", path]);
          entry.data = Buffer.from(value);
        },
        async sync() {
          events.push(["sync", path]);
        },
        async close() {
          events.push(["close", path]);
        },
        async stat() {
          return statFor(entry);
        },
        async readFile() {
          events.push(["read", path]);
          return Buffer.from(entry.data);
        },
      };
    },
    async rename(from, to) {
      events.push(["rename", from, to]);
      const entry = entries.get(from);
      if (!entry) throw new Error("missing-source");
      entries.set(to, entry);
      entries.delete(from);
    },
    async unlink(path) {
      events.push(["unlink", path]);
      entries.delete(path);
    },
  };
  const privateAcl = {
    async resolveLocalAppData() {
      events.push(["resolve-local-app-data"]);
      return "C:\\Data";
    },
    async checkParent(path) {
      events.push(["check-parent", path]);
      if (unsafeParent) {
        const error = new TypeError("windows_private_acl_parent_unsafe");
        error.code = "windows_private_acl_parent_unsafe";
        throw error;
      }
    },
    async protectDirectory(path) {
      events.push(["protect-directory", path]);
    },
    async verifyDirectory(path) {
      events.push(["verify-directory", path]);
    },
    async protectFile(path) {
      events.push(["protect-file", path]);
    },
    async verifyFile(path) {
      events.push(["verify-file", path]);
      if (failFileVerify) {
        const error = new TypeError("windows_private_acl_verification_failed");
        error.code = "windows_private_acl_verification_failed";
        throw error;
      }
    },
  };
  return { events, fsModule, privateAcl };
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

test("Windows ACL adapter uses one fixed shell-free PowerShell edge and exact allowlisted process input", async () => {
  const { adapter, calls, env } = makeWindowsAclHarness();
  await adapter.checkParent("C:\\Users\\Operator\\AppData\\Local");

  assert.equal(calls.length, 1);
  const [call] = calls;
  assert.equal(call.file, "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe");
  assert.deepEqual(call.args, [
    "-NoLogo",
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy",
    "Bypass",
    "-EncodedCommand",
    Buffer.from(WINDOWS_PRIVATE_ACL_SCRIPT, "utf16le").toString("base64"),
  ]);
  assert.equal(Buffer.from(call.args[6], "base64").toString("utf16le"),
    WINDOWS_PRIVATE_ACL_SCRIPT);
  assert.equal(call.options.shell, false);
  assert.equal(call.options.cwd, "C:\\Windows");
  assert.equal(call.options.timeout, 5000);
  assert.equal(call.options.maxBuffer, 8192);
  assert.equal(call.options.windowsHide, true);
  assert.equal(call.options.encoding, "buffer");
  assert.deepEqual(Object.keys(call.options.env).sort(), [
    "SystemDrive",
    "SystemRoot",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "windir",
  ]);
  for (const name of [
    "PATH",
    "PATHEXT",
    "COMSPEC",
    "PSModulePath",
    "NODE_OPTIONS",
    "HTTPS_PROXY",
  ]) {
    assert.equal(Object.hasOwn(call.options.env, name), false);
  }
  assert.equal(
    call.stdin,
    JSON.stringify({
      operation: "check-parent",
      path: "C:\\Users\\Operator\\AppData\\Local",
    }),
  );
  assert.notEqual(env.PATH, call.options.env.PATH);
  assert.deepEqual(WINDOWS_PRIVATE_ACL_PROCESS_POLICY, {
    timeoutMs: 5000,
    maxOutputBytes: 8192,
    shell: false,
    argv: [
      "-NoLogo",
      "-NoProfile",
      "-NonInteractive",
      "-ExecutionPolicy",
      "Bypass",
      "-EncodedCommand",
    ],
  });
});

test("Windows ACL executable validation rejects mismatched, remote, reparse, non-file, and missing PowerShell without fallback", () => {
  const baseFs = makeWindowsSystemFs();
  const execFileCalls = [];
  const makeAdapter = (env, fsModule = baseFs) =>
    createWindowsPrivateAclAdapter({
      env,
      platform: "win32",
      fsModule,
      execFile: (...args) => execFileCalls.push(args),
    });
  const env = {
    SystemRoot: "C:\\Windows",
    windir: "C:\\Windows",
    SystemDrive: "C:",
    TEMP: "C:\\Temp",
    TMP: "C:\\Temp",
    USERPROFILE: "C:\\Users\\Operator",
  };

  assert.throws(
    () => makeAdapter({ ...env, windir: "D:\\Windows" }),
    /windows_private_acl_executable_unavailable/,
  );
  assert.throws(
    () => makeAdapter({ ...env, SystemDrive: undefined }),
    /windows_private_acl_executable_unavailable/,
  );
  assert.throws(
    () => makeAdapter({ ...env, TMP: undefined }),
    /windows_private_acl_executable_unavailable/,
  );
  assert.throws(
    () => makeAdapter({ ...env, USERPROFILE: "C:\\Users\\Operator\\OneDrive" }),
    /windows_private_acl_executable_unavailable/,
  );
  assert.throws(
    () => makeAdapter({ ...env, SystemRoot: "\\\\server\\Windows", windir: "\\\\server\\Windows" }),
    /windows_private_acl_executable_unavailable/,
  );
  assert.throws(
    () => makeAdapter(env, makeWindowsSystemFs({ reparsePowerShell: true })),
    /windows_private_acl_executable_unavailable/,
  );
  assert.throws(
    () => makeAdapter(env, makeWindowsSystemFs({ powerShellKind: "directory" })),
    /windows_private_acl_executable_unavailable/,
  );
  assert.throws(
    () => makeAdapter(env, makeWindowsSystemFs({ missingPowerShell: true })),
    /windows_private_acl_executable_unavailable/,
  );
  assert.equal(execFileCalls.length, 0);
});

test("Windows ACL adapter rejects candidate reparse points and realpath aliases before process launch", async () => {
  const baseEnv = {
    SystemRoot: "C:\\Windows",
    windir: "C:\\Windows",
    SystemDrive: "C:",
    TEMP: "C:\\Temp",
    TMP: "C:\\Temp",
    USERPROFILE: "C:\\Users\\Operator",
    LOCALAPPDATA: "C:\\Users\\Operator\\AppData\\Local",
  };
  const calls = [];
  for (const fsModule of [
    makeWindowsSystemFs({
      reparsePath: "C:\\Users\\Operator\\AppData",
    }),
    makeWindowsSystemFs({
      mismatchedRealPath: "C:\\Users\\Operator\\AppData",
    }),
    makeWindowsSystemFs({
      missingAttributesPath: "C:\\Users\\Operator\\AppData",
    }),
  ]) {
    const adapter = createWindowsPrivateAclAdapter({
      env: baseEnv,
      platform: "win32",
      fsModule,
      execFile: (...args) => calls.push(args),
    });
    await assert.rejects(
      adapter.checkParent("C:\\Users\\Operator\\AppData\\Local"),
      /windows_private_acl_path_unsafe/,
    );
  }
  assert.equal(calls.length, 0);
});

test("Windows ACL adapter resolves LocalApplicationData only through OS cross-check", async () => {
  const { adapter, calls } = makeWindowsAclHarness({
    stdoutFor: (operation) => validWindowsAclLine(
      operation,
      "C:\\Users\\Operator\\AppData\\Local",
    ),
  });
  assert.equal(
    await adapter.resolveLocalAppData(),
    "C:\\Users\\Operator\\AppData\\Local",
  );
  assert.equal(calls[0].stdin, JSON.stringify({
    operation: "resolve-local-app-data",
    path: "",
  }));
  const mismatch = makeWindowsAclHarness({
    stdoutFor: (operation) => validWindowsAclLine(operation, "C:\\Temp"),
  });
  await assert.rejects(
    mismatch.adapter.resolveLocalAppData(),
    /windows_private_ledger_unavailable/,
  );
});

test("Windows private path policy rejects aliases, device paths, streams, reserved names, and overlong paths", () => {
  assert.equal(
    validateWindowsPrivatePath("C:\\Users\\Operator\\AppData\\Local\\ledger"),
    "C:\\Users\\Operator\\AppData\\Local\\ledger",
  );
  const invalid = [
    "\\\\server\\share\\ledger",
    "\\\\?\\C:\\ledger",
    "\\\\.\\C:\\ledger",
    "relative\\ledger",
    "C:\\ledger\\..\\escape",
    "C:\\ledger\\token:stream",
    "C:\\ledger\\trailing.",
    "C:\\ledger\\trailing ",
    "C:\\ledger\\CON.txt",
    "C:\\ledger\\CON .txt",
    "C:\\ledger\\COM1",
    "C:\\ledger\\LPT9.log",
    "C:\\ledger\\CONIN$",
    "C:\\PROGRA~1\\ledger",
    "C:\\Users\\Operator\\OneDrive\\bundle",
    "C:\\ledger\\bad\x01name",
    `C:\\${"b".repeat(101)}`,
    "C:/ledger",
    `C:\\${"a".repeat(238)}`,
  ];
  for (const candidate of invalid) {
    assert.throws(
      () => validateWindowsPrivatePath(candidate),
      /windows_private_acl_path_unsafe/,
      candidate,
    );
  }
});

test("Windows ACL parser accepts exactly one strict UTF-8 JSON line and maps policy failures closed", async () => {
  const semanticFailures = [
    "extra ACE",
    "inherited ACE",
    "Everyone ACE",
    "Users ACE",
    "Authenticated Users ACE",
    "SYSTEM ACE",
    "Administrators ACE",
    "wrong owner SID",
    "unknown SID",
  ];
  for (const _scenario of semanticFailures) {
    const { adapter } = makeWindowsAclHarness({
      stdoutFor: (operation) => Buffer.from(
        `${JSON.stringify({
          operation,
          ok: false,
          code: "verification_failed",
          value: "",
        })}\n`,
      ),
    });
    await assert.rejects(
      adapter.verifyFile("C:\\Users\\Operator\\AppData\\Local\\ledger\\marker"),
      /windows_private_acl_verification_failed/,
    );
  }

  const malformed = [
    (operation) => Buffer.from(JSON.stringify({
      operation,
      ok: true,
      code: "ok",
      value: "",
      extra: true,
    }) + "\n"),
    (operation) => Buffer.from(
      `${JSON.stringify({ operation: "wrong-operation", ok: true, code: "ok", value: "" })}\n`,
    ),
    (operation) => Buffer.from(
      `${JSON.stringify({ operation, ok: true, code: "ok", value: "" })}\n{}\n`,
    ),
    (operation) => Buffer.concat([
      Buffer.from([0xef, 0xbb, 0xbf]),
      validWindowsAclLine(operation),
    ]),
    () => Buffer.from([0xc3, 0x28, 0x0a]),
    (operation) => Buffer.from(
      JSON.stringify({ operation, ok: true, code: "ok", value: "" }),
    ),
    () => Buffer.from("Access is denied.\n"),
    (operation) => Buffer.from(
      `{"operation":"${operation}","operation":"${operation}","ok":true,"code":"ok","value":""}\n`,
    ),
  ];
  for (const stdoutFor of malformed) {
    const { adapter } = makeWindowsAclHarness({ stdoutFor });
    await assert.rejects(
      adapter.verifyFile("C:\\Users\\Operator\\AppData\\Local\\ledger\\marker"),
      /windows_private_acl_output_invalid/,
    );
  }
  const withStderr = makeWindowsAclHarness({ stderr: Buffer.from("localized") });
  await assert.rejects(
    withStderr.adapter.verifyFile("C:\\Users\\Operator\\AppData\\Local\\ledger\\marker"),
    /windows_private_acl_output_invalid/,
  );
  const unexpectedValue = makeWindowsAclHarness({
    stdoutFor: (operation) => validWindowsAclLine(operation, "unexpected"),
  });
  await assert.rejects(
    unexpectedValue.adapter.verifyFile("C:\\Users\\Operator\\AppData\\Local\\ledger\\marker"),
    /windows_private_acl_output_invalid/,
  );
  const invalidSelfCheckDigest = makeWindowsAclHarness({
    stdoutFor: (operation) => validWindowsAclLine(operation, "not-a-digest"),
  });
  await assert.rejects(
    invalidSelfCheckDigest.adapter.selfCheck(),
    /windows_private_acl_output_invalid/,
  );
  const overflow = makeWindowsAclHarness({
    stdoutFor: () => Buffer.alloc(8193, 0x20),
  });
  await assert.rejects(
    overflow.adapter.verifyFile("C:\\Users\\Operator\\AppData\\Local\\ledger\\marker"),
    /windows_private_acl_output_invalid/,
  );
  const unsafeParent = makeWindowsAclHarness({
    stdoutFor: (operation) => Buffer.from(`${JSON.stringify({
      operation,
      ok: false,
      code: "parent_unsafe",
      value: "",
    })}\n`),
  });
  await assert.rejects(
    unsafeParent.adapter.checkParent("C:\\Users\\Operator\\AppData\\Local"),
    /windows_private_acl_parent_unsafe/,
  );
});

test("Windows ACL process failures, timeout, and output overflow expose only closed codes", async () => {
  const cases = [
    [{ code: "ETIMEDOUT", killed: true }, "windows_private_acl_timeout"],
    [{ code: "ERR_CHILD_PROCESS_STDIO_MAXBUFFER" }, "windows_private_acl_output_invalid"],
    [{ code: 1 }, "windows_private_acl_process_failed"],
  ];
  for (const [processError, expected] of cases) {
    const { adapter } = makeWindowsAclHarness({ processError });
    await assert.rejects(
      adapter.verifyFile("C:\\Users\\Operator\\AppData\\Local\\ledger\\marker"),
      new RegExp(expected),
    );
  }
  const thrown = makeWindowsAclHarness({
    execThrow: new Error("sensitive executable detail"),
  });
  await assert.rejects(
    thrown.adapter.verifyFile("C:\\Users\\Operator\\AppData\\Local\\ledger\\marker"),
    /windows_private_acl_process_failed/,
  );
  assert.equal(thrown.calls.length, 1);
});

test("Windows ACL script text is SHA-256 pinned", () => {
  assert.equal(
    createHash("sha256")
      .update(WINDOWS_PRIVATE_ACL_SCRIPT, "utf8")
      .digest("hex"),
    WINDOWS_PRIVATE_ACL_SCRIPT_SHA256,
  );
  assert.equal(WINDOWS_PRIVATE_ACL_SCRIPT_SHA256.length, 64);
  assert.match(WINDOWS_PRIVATE_ACL_SCRIPT, /AreAccessRulesProtected/);
  assert.match(WINDOWS_PRIVATE_ACL_SCRIPT, /FullControl/);
  assert.match(WINDOWS_PRIVATE_ACL_SCRIPT, /S-1-5-18/);
  assert.match(WINDOWS_PRIVATE_ACL_SCRIPT, /S-1-5-32-544/);
  assert.match(WINDOWS_PRIVATE_ACL_SCRIPT, /Environment\]::SystemDirectory/);
  assert.match(WINDOWS_PRIVATE_ACL_SCRIPT, /IsDefaultLocalAppData/);
  assert.match(WINDOWS_PRIVATE_ACL_SCRIPT, /PropagationFlags/);
  assert.match(WINDOWS_PRIVATE_ACL_SCRIPT, /\$acl\.AreAccessRulesProtected/);
  const encodedCommandLength = Buffer.from(WINDOWS_PRIVATE_ACL_SCRIPT, "utf16le")
    .toString("base64").length;
  assert.ok(encodedCommandLength + 256 < 32767);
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

test("Windows ledger verifies parent and new file ACLs before marker bytes and verifies old files before reads", async () => {
  const { events, fsModule, privateAcl } = makeVirtualWindowsLedger();
  const ledger = createPrivateReplayLedgerFs({
    directory: "C:\\Data\\.n4-agent\\ledger",
    fsModule,
    platform: "win32",
    uid: 1,
    privateAcl,
  });
  const input = {
    tokenSha256: TOKEN_SHA256,
    consumedAt: CONSUMED_AT,
    mode: LEDGER_FS_MODES.file,
    currentUserOnly: true,
    createOnly: true,
    storeOnlyHashAndConsumption: true,
  };
  const created = await ledger.consumeReplayLedger(input);
  assert.equal(created.consumed, true);

  const parentCheck = events.findIndex(([kind]) => kind === "check-parent");
  const directoryCreate = events.findIndex(([kind]) => kind === "mkdir");
  assert.ok(parentCheck >= 0 && parentCheck < directoryCreate);
  const writes = events
    .map((event, index) => ({ event, index }))
    .filter(({ event }) => event[0] === "write");
  assert.equal(writes.length, 2);
  for (const { event, index } of writes) {
    const precedingCreate = events.findLastIndex((prior, priorIndex) =>
      priorIndex < index && prior[0] === "open" && prior[1] === event[1]);
    const precedingVerification = events.findLastIndex((prior, priorIndex) =>
      priorIndex < index &&
      prior[0] === "verify-file" &&
      prior[1] === event[1]);
    assert.ok(precedingCreate >= 0);
    assert.ok(precedingVerification > precedingCreate);
  }

  const beforeReplay = events.length;
  const replay = await ledger.consumeReplayLedger(input);
  assert.equal(replay.consumed, false);
  const replayEvents = events.slice(beforeReplay);
  const verifyIndex = replayEvents.findIndex(([kind]) => kind === "verify-file");
  const readIndex = replayEvents.findIndex(([kind]) => kind === "read");
  assert.ok(verifyIndex >= 0 && readIndex > verifyIndex);
});

test("Windows ledger fails closed before create or bytes on unsafe parent or file ACL", async () => {
  const unsafe = makeVirtualWindowsLedger({ unsafeParent: true });
  const unsafeLedger = createPrivateReplayLedgerFs({
    directory: "C:\\Data\\.n4-agent\\ledger",
    fsModule: unsafe.fsModule,
    platform: "win32",
    uid: 1,
    privateAcl: unsafe.privateAcl,
  });
  const input = {
    tokenSha256: TOKEN_SHA256,
    consumedAt: CONSUMED_AT,
    mode: LEDGER_FS_MODES.file,
    currentUserOnly: true,
    createOnly: true,
    storeOnlyHashAndConsumption: true,
  };
  await assert.rejects(
    unsafeLedger.consumeReplayLedger(input),
    /windows_private_acl_parent_unsafe/,
  );
  assert.equal(unsafe.events.some(([kind]) => kind === "mkdir"), false);
  assert.equal(unsafe.events.some(([kind]) => kind === "write"), false);
  assert.equal(unsafe.events.some(([kind]) => kind === "read"), false);

  const aclFailure = makeVirtualWindowsLedger({ failFileVerify: true });
  const failedLedger = createPrivateReplayLedgerFs({
    directory: "C:\\Data\\.n4-agent\\ledger",
    fsModule: aclFailure.fsModule,
    platform: "win32",
    uid: 1,
    privateAcl: aclFailure.privateAcl,
  });
  await assert.rejects(
    failedLedger.consumeReplayLedger(input),
    /windows_private_acl_verification_failed/,
  );
  assert.equal(aclFailure.events.some(([kind]) => kind === "write"), false);
  assert.equal(aclFailure.events.some(([kind]) => kind === "read"), false);
});

test("default Windows ledger initializes only under OS LocalApplicationData with protected parents", async () => {
  const { events, fsModule, privateAcl } = makeVirtualWindowsLedger({
    existingAgentDirectory: false,
  });
  const wrapper = createDefaultPrivateReplayLedgerFs({
    platform: "win32",
    uid: 1,
    fsModule,
    privateAcl,
  });
  const ledger = await wrapper.initialize();
  const consumed = await ledger.consumeReplayLedger({
    tokenSha256: TOKEN_SHA256,
    consumedAt: CONSUMED_AT,
    mode: LEDGER_FS_MODES.file,
    currentUserOnly: true,
    createOnly: true,
    storeOnlyHashAndConsumption: true,
  });
  assert.equal(consumed.consumed, true);
  const parentChecks = events.filter(([kind]) => kind === "check-parent");
  assert.deepEqual(parentChecks.slice(0, 2).map(([, path]) => path), [
    "C:\\Data",
    "C:\\Data\\.n4-agent",
  ]);
  assert.ok(events.some(([kind, path]) =>
    kind === "mkdir" && path === "C:\\Data\\.n4-agent"));
  assert.ok(events.some(([kind, path]) =>
    kind === "mkdir" && path === "C:\\Data\\.n4-agent\\ledger"));
  assert.ok(events.some(([kind, path]) =>
    kind === "protect-directory" && path === "C:\\Data\\.n4-agent"));
  assert.ok(events.some(([kind, path]) =>
    kind === "protect-directory" && path === "C:\\Data\\.n4-agent\\ledger"));
  assert.equal(events.some(([kind, path]) =>
    (kind === "write" || kind === "read") &&
    !path.startsWith("C:\\Data\\.n4-agent\\ledger\\")), false);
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
    /windows_private_acl_executable_unavailable/,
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
