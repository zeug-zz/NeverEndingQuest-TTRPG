// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import {
  basename,
  dirname,
  isAbsolute,
  join,
  relative,
  resolve,
  sep,
} from "node:path";

const MAX_DEFAULT_SYMLINKS = 16;

function isNormalizedAbsolutePath(value) {
  return typeof value === "string" &&
    value.length > 0 &&
    !/[\0\r\n]/.test(value) &&
    isAbsolute(value) &&
    resolve(value) === value;
}

function isUnderRoot(root, candidate) {
  const relativePath = relative(root, candidate);
  return relativePath !== "" &&
    relativePath !== ".." &&
    !relativePath.startsWith(`..${sep}`) &&
    !isAbsolute(relativePath);
}

function isRegularFile(info) {
  return info?.isFile === true &&
    info.isDirectory !== true &&
    info.isSymbolicLink !== true &&
    Number.isInteger(info.mode);
}

function isExecutableRegularFile(info) {
  return isRegularFile(info) &&
    (info.mode & 0o100) !== 0 &&
    (info.mode & 0o002) === 0;
}

function isSafeDefaultTarget(info) {
  return isExecutableRegularFile(info) &&
    (info.mode & 0o020) === 0;
}

async function resolveExplicitInterpreter(root, path, fileSystem) {
  if (!isNormalizedAbsolutePath(path) || !isUnderRoot(root, path)) {
    return null;
  }
  const info = await fileSystem.lstat(path);
  if (!isExecutableRegularFile(info)) return null;
  const realPath = await fileSystem.realpath(path);
  if (realPath !== path ||
      !isNormalizedAbsolutePath(realPath) ||
      !isUnderRoot(root, realPath)) {
    return null;
  }
  return realPath;
}

async function resolveDefaultInterpreter(root, fileSystem) {
  const virtualEnvironment = join(root, ".venv");
  const configPath = join(virtualEnvironment, "pyvenv.cfg");
  const binPath = join(virtualEnvironment, "bin");
  const interpreterPath = join(binPath, "python");

  if (!isUnderRoot(root, configPath) ||
      !isUnderRoot(root, binPath) ||
      !isUnderRoot(root, interpreterPath) ||
      typeof fileSystem.readlink !== "function") {
    return null;
  }

  const configInfo = await fileSystem.lstat(configPath);
  if (!isRegularFile(configInfo) ||
      await fileSystem.realpath(configPath) !== configPath) {
    return null;
  }

  const binInfo = await fileSystem.lstat(binPath);
  if (binInfo?.isDirectory !== true ||
      binInfo.isSymbolicLink === true ||
      await fileSystem.realpath(binPath) !== binPath) {
    return null;
  }

  // Resolve the chain for validation, but preserve the venv launcher at spawn.
  let currentPath = interpreterPath;
  let symlinkCount = 0;
  const visited = new Set();
  while (true) {
    if (!isNormalizedAbsolutePath(currentPath)) return null;
    const parentPath = await fileSystem.realpath(dirname(currentPath));
    if (!isNormalizedAbsolutePath(parentPath)) return null;
    currentPath = join(parentPath, basename(currentPath));
    if (!isNormalizedAbsolutePath(currentPath) ||
        visited.has(currentPath)) {
      return null;
    }
    visited.add(currentPath);

    const currentInfo = await fileSystem.lstat(currentPath);
    if (currentInfo?.isSymbolicLink === true) {
      if (symlinkCount >= MAX_DEFAULT_SYMLINKS) return null;
      symlinkCount += 1;
      const linkTarget = await fileSystem.readlink(currentPath);
      if (typeof linkTarget !== "string" ||
          linkTarget.length === 0 ||
          /[\0\r\n]/.test(linkTarget) ||
          (isAbsolute(linkTarget) &&
            !isNormalizedAbsolutePath(linkTarget))) {
        return null;
      }
      // Symlink-relative parent segments are valid; normalize before use.
      currentPath = isAbsolute(linkTarget)
        ? linkTarget
        : resolve(dirname(currentPath), linkTarget);
      if (!isNormalizedAbsolutePath(currentPath)) return null;
      continue;
    }

    if (!isSafeDefaultTarget(currentInfo)) return null;
    const realPath = await fileSystem.realpath(interpreterPath);
    if (!isNormalizedAbsolutePath(realPath) || realPath !== currentPath) {
      return null;
    }
    return interpreterPath;
  }
}

/**
 * Resolve one interpreter using only the supplied filesystem boundary.
 *
 * An explicitly present N4_VERIFIER_PYTHON is authoritative: invalid values
 * return null instead of falling back to the repository venv.
 *
 * @param {{checkoutRoot: string, explicitPath?: string, explicitPathSet?: boolean, fs: object}} options
 * @returns {Promise<string|null>}
 */
export async function resolveVerifierInterpreter({
  checkoutRoot,
  explicitPath,
  explicitPathSet = explicitPath !== undefined,
  fs: fileSystem,
} = {}) {
  try {
    if (!isNormalizedAbsolutePath(checkoutRoot) ||
        fileSystem === null ||
        typeof fileSystem !== "object" ||
        typeof fileSystem.lstat !== "function" ||
        typeof fileSystem.realpath !== "function") {
      return null;
    }
    const realRoot = await fileSystem.realpath(checkoutRoot);
    const rootInfo = await fileSystem.lstat(checkoutRoot);
    if (realRoot !== checkoutRoot ||
        rootInfo?.isDirectory !== true ||
        rootInfo.isSymbolicLink === true) {
      return null;
    }
    if (explicitPathSet) {
      return await resolveExplicitInterpreter(
        realRoot,
        explicitPath,
        fileSystem,
      );
    }
    return await resolveDefaultInterpreter(realRoot, fileSystem);
  } catch {
    return null;
  }
}
