// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import assert from "node:assert/strict";
import test from "node:test";

import { resolveVerifierInterpreter } from "./verifier-interpreter.mjs";

const ROOT = "/srv/n4-fake-root";
const DEFAULT_PATH = `${ROOT}/.venv/bin/python`;
const VENV_PYTHON313_PATH = `${ROOT}/.venv/bin/python3.13`;
const DEFAULT_TARGET = "/opt/fake/python@3.13/bin/python3.13";
const CONFIG_PATH = `${ROOT}/.venv/pyvenv.cfg`;
const BIN_PATH = `${ROOT}/.venv/bin`;

function fileInfo(mode = 0o100755) {
  return {
    isDirectory: false,
    isFile: true,
    isSymbolicLink: false,
    mode,
  };
}

function createFileSystem({
  entries = new Map([
    [ROOT, {
      isDirectory: true,
      isFile: false,
      isSymbolicLink: false,
      mode: 0o040755,
    }],
    [CONFIG_PATH, fileInfo(0o100644)],
    [BIN_PATH, {
      isDirectory: true,
      isFile: false,
      isSymbolicLink: false,
      mode: 0o040755,
    }],
    [DEFAULT_PATH, {
      isDirectory: false,
      isFile: false,
      isSymbolicLink: true,
      mode: 0o120777,
    }],
    [VENV_PYTHON313_PATH, {
      isDirectory: false,
      isFile: false,
      isSymbolicLink: true,
      mode: 0o120777,
    }],
    [DEFAULT_TARGET, fileInfo()],
  ]),
  realPaths = new Map([[DEFAULT_PATH, DEFAULT_TARGET]]),
  linkTargets = new Map([
    [DEFAULT_PATH, "python3.13"],
    [VENV_PYTHON313_PATH, DEFAULT_TARGET],
  ]),
} = {}) {
  return {
    entries,
    linkTargets,
    async lstat(path) {
      const info = entries.get(path);
      if (info === undefined) {
        const error = new Error("synthetic missing path");
        error.code = "ENOENT";
        throw error;
      }
      return { ...info };
    },
    async realpath(path) {
      return realPaths.get(path) ?? path;
    },
    async readlink(path) {
      const target = linkTargets.get(path);
      if (target === undefined) {
        const error = new Error("synthetic non-symlink path");
        error.code = "EINVAL";
        throw error;
      }
      return target;
    },
  };
}

test("default repository venv accepts a Homebrew-style base interpreter outside checkout", async () => {
  const result = await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem(),
  });

  assert.equal(result, DEFAULT_PATH);
});

test("default venv resolves relative Homebrew link targets before validating the final file", async () => {
  const cellarTarget =
    "/opt/Cellar/python@3.13/3.13.1/bin/python3.13";
  const entries = createFileSystem().entries;
  entries.set(DEFAULT_TARGET, {
    isDirectory: false,
    isFile: false,
    isSymbolicLink: true,
    mode: 0o120777,
  });
  entries.set(cellarTarget, fileInfo());
  const linkTargets = new Map([
    [DEFAULT_PATH, "python3.13"],
    [VENV_PYTHON313_PATH, DEFAULT_TARGET],
    [DEFAULT_TARGET, "../../../Cellar/python@3.13/3.13.1/bin/python3.13"],
  ]);
  const realPaths = new Map([[DEFAULT_PATH, cellarTarget]]);

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ entries, linkTargets, realPaths }),
  }), DEFAULT_PATH);
});

test("default repository venv accepts a regular launcher file", async () => {
  const entries = createFileSystem().entries;
  entries.set(DEFAULT_PATH, fileInfo());
  entries.delete(VENV_PYTHON313_PATH);
  entries.delete(DEFAULT_TARGET);

  const result = await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({
      entries,
      realPaths: new Map([[DEFAULT_PATH, DEFAULT_PATH]]),
      linkTargets: new Map(),
    }),
  });

  assert.equal(result, DEFAULT_PATH);
});

test("a valid explicit interpreter wins over the valid repository venv", async () => {
  const explicitPath = `${ROOT}/tools/python`;
  const entries = createFileSystem().entries;
  entries.set(explicitPath, fileInfo());

  const result = await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    explicitPath,
    explicitPathSet: true,
    fs: createFileSystem({ entries }),
  });

  assert.equal(result, explicitPath);
});

test("an invalid explicit interpreter never falls back to the repository venv", async () => {
  const result = await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    explicitPath: `${ROOT}/tools/missing-python`,
    explicitPathSet: true,
    fs: createFileSystem(),
  });

  assert.equal(result, null);
});

test("relative and traversal paths are refused", async () => {
  for (const explicitPath of [
    "tools/python",
    `${ROOT}/.venv/bin/../bin/python`,
  ]) {
    assert.equal(await resolveVerifierInterpreter({
      checkoutRoot: ROOT,
      explicitPath,
      explicitPathSet: true,
      fs: createFileSystem(),
    }), null);
  }
});

test("explicit symlink and outside-checkout paths are refused", async () => {
  const symlinkPath = `${ROOT}/tools/python-link`;
  const symlinkEntries = createFileSystem().entries;
  symlinkEntries.set(symlinkPath, {
    isDirectory: false,
    isFile: false,
    isSymbolicLink: true,
    mode: 0o120777,
  });
  const outsidePath = "/srv/n4-outside/python";
  const outsideEntries = createFileSystem().entries;
  outsideEntries.set(outsidePath, fileInfo());

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    explicitPath: symlinkPath,
    explicitPathSet: true,
    fs: createFileSystem({ entries: symlinkEntries }),
  }), null);
  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    explicitPath: outsidePath,
    explicitPathSet: true,
    fs: createFileSystem({ entries: outsideEntries }),
  }), null);
});

test("default venv is refused without a regular pyvenv.cfg", async () => {
  const entries = createFileSystem().entries;
  entries.delete(CONFIG_PATH);

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ entries }),
  }), null);
});

test("default venv refuses a symlinked or aliased bin directory", async () => {
  const symlinkBinEntries = createFileSystem().entries;
  symlinkBinEntries.set(BIN_PATH, {
    isDirectory: false,
    isFile: false,
    isSymbolicLink: true,
    mode: 0o120777,
  });
  const outsideBin = "/srv/n4-outside/bin";

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ entries: symlinkBinEntries }),
  }), null);
  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({
      realPaths: new Map([[BIN_PATH, outsideBin]]),
    }),
  }), null);
});

test("default venv refuses a symlinked pyvenv.cfg", async () => {
  const entries = createFileSystem().entries;
  entries.set(CONFIG_PATH, {
    isDirectory: false,
    isFile: false,
    isSymbolicLink: true,
    mode: 0o120777,
  });

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ entries }),
  }), null);
});

test("default venv refuses a launcher location outside checkout", async () => {
  const result = await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({
      realPaths: new Map([[BIN_PATH, "/srv/n4-outside/.venv/bin"]]),
    }),
  });

  assert.equal(result, null);
});

test("default venv refuses dangling links and link loops", async () => {
  const danglingEntries = createFileSystem().entries;
  danglingEntries.delete(DEFAULT_TARGET);
  const loopTargets = new Map([
    [DEFAULT_PATH, "python3.13"],
    [VENV_PYTHON313_PATH, "python"],
  ]);

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ entries: danglingEntries }),
  }), null);
  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ linkTargets: loopTargets }),
  }), null);
});

test("default venv refuses a directory at the end of the symlink chain", async () => {
  const entries = createFileSystem().entries;
  entries.set(DEFAULT_TARGET, {
    isDirectory: true,
    isFile: false,
    isSymbolicLink: false,
    mode: 0o040755,
  });

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ entries }),
  }), null);
});

test("default venv refuses non-normalized absolute and control-character link targets", async () => {
  for (const linkTarget of [
    "/opt/fake/../python3.13",
    "python3.13\0",
    "python3.13\r",
    "python3.13\n",
  ]) {
    assert.equal(await resolveVerifierInterpreter({
      checkoutRoot: ROOT,
      fs: createFileSystem({
        linkTargets: new Map([
          [DEFAULT_PATH, linkTarget],
          [VENV_PYTHON313_PATH, DEFAULT_TARGET],
        ]),
      }),
    }), null);
  }
});

test("default venv refuses symlink chains longer than the bound", async () => {
  const entries = createFileSystem().entries;
  const linkTargets = new Map();
  let previous = DEFAULT_PATH;
  for (let index = 0; index < 17; index += 1) {
    const next = `${ROOT}/.venv/bin/python-link-${index}`;
    entries.set(previous, {
      isDirectory: false,
      isFile: false,
      isSymbolicLink: true,
      mode: 0o120777,
    });
    linkTargets.set(previous, next);
    previous = next;
  }
  entries.set(previous, fileInfo());
  linkTargets.delete(VENV_PYTHON313_PATH);

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({
      entries,
      linkTargets,
      realPaths: new Map([[DEFAULT_PATH, previous]]),
    }),
  }), null);
});

test("world-writable explicit interpreters are refused", async () => {
  const explicitPath = `${ROOT}/tools/python`;
  const entries = createFileSystem().entries;
  entries.set(explicitPath, fileInfo(0o100777));

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    explicitPath,
    explicitPathSet: true,
    fs: createFileSystem({ entries }),
  }), null);
});

test("world-writable default venv targets are refused", async () => {
  const entries = createFileSystem().entries;
  entries.set(DEFAULT_TARGET, fileInfo(0o100777));

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ entries }),
  }), null);
});

test("group-writable default venv targets are refused", async () => {
  const entries = createFileSystem().entries;
  entries.set(DEFAULT_TARGET, fileInfo(0o100775));

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    fs: createFileSystem({ entries }),
  }), null);
});

test("NUL, CR, and LF in explicit paths are refused", async () => {
  for (const control of ["\0", "\r", "\n"]) {
    assert.equal(await resolveVerifierInterpreter({
      checkoutRoot: ROOT,
      explicitPath: `${ROOT}/tools/python${control}`,
      explicitPathSet: true,
      fs: createFileSystem(),
    }), null);
  }
});

test("owner-non-executable explicit interpreters are refused", async () => {
  const explicitPath = `${ROOT}/tools/python`;
  const entries = createFileSystem().entries;
  entries.set(explicitPath, fileInfo(0o100644));

  assert.equal(await resolveVerifierInterpreter({
    checkoutRoot: ROOT,
    explicitPath,
    explicitPathSet: true,
    fs: createFileSystem({ entries }),
  }), null);
});
