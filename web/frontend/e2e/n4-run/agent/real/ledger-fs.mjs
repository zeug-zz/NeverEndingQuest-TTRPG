// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash, randomBytes as nativeRandomBytes } from "node:crypto";
import { constants as fsConstants } from "node:fs";
import * as nativeFsSync from "node:fs";
import * as nativeFs from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, join, win32 as winPath } from "node:path";
import { canonicalize, parseJsonStrict } from "../canonical-json.mjs";
import {
  createWindowsPrivateAclAdapter,
  validateWindowsPrivatePath,
} from "./windows-private-acl.mjs";

const DIRECTORY_MODE = 0o700;
const FILE_MODE = 0o600;
const PRIVATE_DIR_FLAGS =
  fsConstants.O_RDONLY |
  (fsConstants.O_DIRECTORY ?? 0) |
  (fsConstants.O_NOFOLLOW ?? 0);
const READ_FLAGS = fsConstants.O_RDONLY | (fsConstants.O_NOFOLLOW ?? 0);
const CREATE_FLAGS =
  fsConstants.O_WRONLY |
  fsConstants.O_CREAT |
  fsConstants.O_EXCL |
  (fsConstants.O_NOFOLLOW ?? 0);
const MAX_LEDGER_BYTES = 1024;
const SHA256 = /^[a-f0-9]{64}$/;
const UTC_SECOND = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const LEDGER_KEYS = Object.freeze([
  "schema_id",
  "token_sha256",
  "consumed_at_utc",
]);

function ledgerError(code) {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

function validateIdentity({ platform, uid, fsModule, privateAcl }) {
  if (platform !== "darwin" && platform !== "linux" && platform !== "win32") {
    throw ledgerError("agent_private_ledger_platform_unsupported");
  }
  if (!fsModule ||
      typeof fsModule.mkdir !== "function" ||
      typeof fsModule.lstat !== "function" ||
      typeof fsModule.open !== "function" ||
      typeof fsModule.rename !== "function" ||
      typeof fsModule.unlink !== "function") {
    throw ledgerError(platform === "win32"
      ? "windows_private_ledger_unavailable"
      : "agent_private_ledger_unavailable");
  }
  if (platform === "win32") {
    if (!fsConstants.O_EXCL ||
        !privateAcl ||
        typeof privateAcl.resolveLocalAppData !== "function" ||
        typeof privateAcl.checkParent !== "function" ||
        typeof privateAcl.protectDirectory !== "function" ||
        typeof privateAcl.verifyDirectory !== "function" ||
        typeof privateAcl.protectFile !== "function" ||
        typeof privateAcl.verifyFile !== "function") {
      throw ledgerError("windows_private_ledger_unavailable");
    }
    return;
  }
  if (!Number.isSafeInteger(uid) ||
      uid < 0 ||
      !fsConstants.O_NOFOLLOW ||
      !fsConstants.O_EXCL) {
    throw ledgerError("agent_private_ledger_unavailable");
  }
}

function ownerMode(stat, expectedType, uid, mode) {
  return stat !== null &&
    typeof stat === "object" &&
    stat.uid === uid &&
    (stat.mode & 0o7777) === mode &&
    stat.isSymbolicLink?.() === false &&
    (expectedType === "directory"
      ? stat.isDirectory?.() === true
      : stat.isFile?.() === true);
}

function safeObjectType(stat, expectedType, platform, uid, mode) {
  if (platform !== "win32") {
    return ownerMode(stat, expectedType, uid, mode);
  }
  return stat !== null &&
    typeof stat === "object" &&
    stat.isSymbolicLink?.() === false &&
    Number.isInteger(stat.attributes) &&
    (stat.attributes & 0x400) === 0 &&
    (expectedType === "directory"
      ? stat.isDirectory?.() === true
      : stat.isFile?.() === true);
}

function exactLedgerKeys(value) {
  if (value === null ||
      typeof value !== "object" ||
      Array.isArray(value)) {
    return false;
  }
  const keys = Reflect.ownKeys(value);
  return keys.length === LEDGER_KEYS.length &&
    keys.every((key) => typeof key === "string") &&
    [...keys].sort().join("\0") === [...LEDGER_KEYS].sort().join("\0");
}

async function ensureWindowsPrivateDirectory(
  directory,
  fsModule,
  privateAcl,
  pathModule,
) {
  try {
    await privateAcl.checkParent(pathModule.dirname(directory));
  } catch (error) {
    if (error?.code?.startsWith("windows_private_")) throw error;
    throw ledgerError("windows_private_ledger_unavailable");
  }
  let stat;
  try {
    stat = await fsModule.lstat(directory);
  } catch (error) {
    if (error?.code !== "ENOENT") {
      throw ledgerError("windows_private_ledger_unavailable");
    }
  }
  if (stat !== undefined) {
    if (!safeObjectType(stat, "directory", "win32", -1, DIRECTORY_MODE)) {
      throw ledgerError("windows_private_ledger_unavailable");
    }
    try {
      await privateAcl.verifyDirectory(directory);
    } catch {
      throw ledgerError("windows_private_acl_verification_failed");
    }
    return;
  }
  try {
    await fsModule.mkdir(directory);
    stat = await fsModule.lstat(directory);
    if (!safeObjectType(stat, "directory", "win32", -1, DIRECTORY_MODE)) {
      throw ledgerError("windows_private_ledger_unavailable");
    }
    await privateAcl.protectDirectory(directory);
    await privateAcl.verifyDirectory(directory);
  } catch (error) {
    if (error?.code?.startsWith("windows_private_")) throw error;
    throw ledgerError("windows_private_ledger_unavailable");
  }
}

async function ensurePrivateDirectory(
  directory,
  fsModule,
  uid,
  platform,
  privateAcl,
  pathModule = { dirname },
) {
  if (platform === "win32") {
    return ensureWindowsPrivateDirectory(
      directory,
      fsModule,
      privateAcl,
      pathModule,
    );
  }
  try {
    await fsModule.mkdir(directory, { mode: DIRECTORY_MODE });
  } catch (error) {
    if (error?.code !== "EEXIST") {
      throw ledgerError("agent_private_ledger_directory_unavailable");
    }
  }
  let stat;
  try {
    stat = await fsModule.lstat(directory);
  } catch {
    throw ledgerError("agent_private_ledger_directory_unavailable");
  }
  if (!ownerMode(stat, "directory", uid, DIRECTORY_MODE)) {
    throw ledgerError("agent_private_ledger_directory_unsafe");
  }
  if (PRIVATE_DIR_FLAGS & fsConstants.O_NOFOLLOW) {
    let handle;
    try {
      handle = await fsModule.open(directory, PRIVATE_DIR_FLAGS);
      const opened = await handle.stat();
      if (!ownerMode(opened, "directory", uid, DIRECTORY_MODE)) {
        throw ledgerError("agent_private_ledger_directory_unsafe");
      }
    } catch {
      throw ledgerError("agent_private_ledger_directory_unsafe");
    } finally {
      await handle?.close().catch(() => {});
    }
  }
}

function isUtcSecond(value) {
  if (typeof value !== "string" || !UTC_SECOND.test(value)) return false;
  const millis = Date.parse(value);
  return Number.isFinite(millis) &&
    new Date(millis).toISOString().replace(".000Z", "Z") === value;
}

export function createPrivateReplayLedgerFs({
  directory,
  fsModule = nativeFs,
  platform = process.platform,
  uid = typeof process.getuid === "function" ? process.getuid() : -1,
  randomBytes = nativeRandomBytes,
  privateAcl,
} = {}) {
  validateIdentity({ platform, uid, fsModule, privateAcl });
  if (typeof directory !== "string" ||
      directory.length === 0 ||
      typeof randomBytes !== "function") {
    throw ledgerError("agent_private_ledger_configuration_invalid");
  }
  const dir = platform === "win32"
    ? validateWindowsPrivatePath(directory)
    : directory;
  const paths = platform === "win32" ? winPath : { join, dirname };
  let locationVerified = false;
  const verifyWindowsLedgerLocation = async () => {
    if (platform !== "win32" || locationVerified) return;
    let localAppData;
    try {
      localAppData = await privateAcl.resolveLocalAppData();
    } catch {
      throw ledgerError("windows_private_ledger_unavailable");
    }
    let canonicalLocalAppData;
    try {
      canonicalLocalAppData = validateWindowsPrivatePath(localAppData);
    } catch {
      throw ledgerError("windows_private_ledger_unavailable");
    }
    const expected = paths.join(canonicalLocalAppData, ".n4-agent", "ledger");
    if (expected.toLowerCase() !== dir.toLowerCase()) {
      throw ledgerError("windows_private_ledger_unavailable");
    }
    locationVerified = true;
  };

  const readExisting = async (filePath) => {
    let handle;
    try {
      const linkInfo = await fsModule.lstat(filePath);
      if (!safeObjectType(linkInfo, "file", platform, uid, FILE_MODE) ||
          linkInfo.size > MAX_LEDGER_BYTES) {
        throw ledgerError(platform === "win32"
          ? "windows_private_ledger_unavailable"
          : "agent_private_ledger_file_unsafe");
      }
      if (platform === "win32") {
        await privateAcl.verifyFile(filePath);
      }
      handle = await fsModule.open(filePath, READ_FLAGS);
      const stat = await handle.stat();
      if (!safeObjectType(stat, "file", platform, uid, FILE_MODE) ||
          stat.size > MAX_LEDGER_BYTES ||
          stat.size !== linkInfo.size) {
        throw ledgerError(platform === "win32"
          ? "windows_private_ledger_unavailable"
          : "agent_private_ledger_file_unsafe");
      }
      if (platform === "win32") {
        await privateAcl.verifyFile(filePath);
      }
      const bytes = await handle.readFile();
      const value = parseJsonStrict(bytes, { requireCanonical: true });
      if (bytes.length !== stat.size ||
          !exactLedgerKeys(value) ||
          value.schema_id !== "n4-agent-replay-ledger.v1" ||
          typeof value.token_sha256 !== "string" ||
          !SHA256.test(value.token_sha256) ||
          !isUtcSecond(value.consumed_at_utc)) {
        throw ledgerError("agent_private_ledger_file_invalid");
      }
      return {
        bytes,
        value,
        ledgerSha256: createHash("sha256").update(bytes).digest("hex"),
      };
    } catch (error) {
      if (error?.code?.startsWith("agent_private_ledger_") ||
          error?.code?.startsWith("windows_private_")) throw error;
      throw ledgerError("agent_private_ledger_file_invalid");
    } finally {
      await handle?.close().catch(() => {});
    }
  };

  const consumeReplayLedger = async ({
    tokenSha256,
    consumedAt,
    mode,
    currentUserOnly,
    createOnly,
    storeOnlyHashAndConsumption,
  } = {}) => {
    if (typeof tokenSha256 !== "string" ||
        !SHA256.test(tokenSha256) ||
        !isUtcSecond(consumedAt) ||
        mode !== FILE_MODE ||
        currentUserOnly !== true ||
        createOnly !== true ||
        storeOnlyHashAndConsumption !== true) {
      throw ledgerError("agent_private_ledger_request_invalid");
    }
    await verifyWindowsLedgerLocation();
    await ensurePrivateDirectory(
      dir,
      fsModule,
      uid,
      platform,
      privateAcl,
      paths,
    );
    const finalPath = paths.join(dir, `replay-${tokenSha256}.json`);
    let marker;
    try {
      marker = await fsModule.open(finalPath, CREATE_FLAGS, FILE_MODE);
      if (platform === "win32") {
        await privateAcl.protectFile(finalPath);
        await privateAcl.verifyFile(finalPath);
      }
      await marker.writeFile('{"schema_id":"n4-agent-replay-ledger.pending.v1"}');
      await marker.sync();
      await marker.close();
      marker = null;
    } catch (error) {
      await marker?.close().catch(() => {});
      if (error?.code === "EEXIST") {
        const existing = await readExisting(finalPath);
        return Object.freeze({
          consumed: false,
          uses: 1,
          consumedAt: existing.value.consumed_at_utc,
          ledgerSha256: existing.ledgerSha256,
        });
      }
      throw error?.code?.startsWith("windows_private_")
        ? error
        : ledgerError("agent_private_ledger_write_failed");
    }

    const tempName = `.pending-${Buffer.from(randomBytes(16)).toString("hex")}`;
    const tempPath = paths.join(dir, tempName);
    const document = Buffer.from(canonicalize({
      schema_id: "n4-agent-replay-ledger.v1",
      token_sha256: tokenSha256,
      consumed_at_utc: consumedAt,
    }), "utf8");
    let temp;
    let renamed = false;
    try {
      temp = await fsModule.open(tempPath, CREATE_FLAGS, FILE_MODE);
      if (platform === "win32") {
        await privateAcl.protectFile(tempPath);
        await privateAcl.verifyFile(tempPath);
      }
      await temp.writeFile(document);
      await temp.sync();
      await temp.close();
      temp = null;
      await fsModule.rename(tempPath, finalPath);
      renamed = true;
      const verified = await readExisting(finalPath);
      if (verified.value.token_sha256 !== tokenSha256 ||
          verified.value.consumed_at_utc !== consumedAt) {
        throw ledgerError("agent_private_ledger_file_invalid");
      }
      return Object.freeze({
        consumed: true,
        uses: 1,
        consumedAt,
        ledgerSha256: verified.ledgerSha256,
      });
    } catch (error) {
      await temp?.close().catch(() => {});
      if (!renamed && platform !== "win32") {
        await fsModule.unlink(tempPath).catch(() => {});
      }
      throw error?.code?.startsWith("agent_private_ledger_") ||
          error?.code?.startsWith("windows_private_")
        ? error
        : ledgerError("agent_private_ledger_write_failed");
    }
  };

  return Object.freeze({ consumeReplayLedger });
}

export function createDefaultPrivateReplayLedgerFs(options = {}) {
  const platform = options.platform ?? process.platform;
  const fsModule = options.fsModule ?? nativeFs;
  const uid = options.uid ??
    (typeof process.getuid === "function" ? process.getuid() : -1);
  if (platform === "win32") {
    if (options.directory !== undefined) {
      throw ledgerError("windows_private_ledger_unavailable");
    }
    const privateAcl = options.privateAcl ?? createWindowsPrivateAclAdapter({
      env: options.env ?? process.env,
      platform,
      fsModule: options.syncFsModule ?? nativeFsSync,
      execFile: options.execFile,
    });
    const paths = winPath;
    let initialization;
    return Object.freeze({
      async initialize() {
        initialization ??= (async () => {
          const localAppData = await privateAcl.resolveLocalAppData();
          const canonicalLocalAppData = validateWindowsPrivatePath(localAppData);
          const parent = paths.join(canonicalLocalAppData, ".n4-agent");
          const directory = paths.join(parent, "ledger");
          await ensurePrivateDirectory(
            parent,
            fsModule,
            uid,
            platform,
            privateAcl,
            paths,
          );
          const store = createPrivateReplayLedgerFs({
            ...options,
            directory,
            fsModule,
            uid,
            platform,
            privateAcl,
          });
          await ensurePrivateDirectory(
            directory,
            fsModule,
            uid,
            platform,
            privateAcl,
            paths,
          );
          return store;
        })();
        return initialization;
      },
    });
  }
  const parent = join(homedir(), ".n4-agent");
  const directory = join(parent, "ledger");
  const store = createPrivateReplayLedgerFs({
    ...options,
    directory,
    fsModule,
    uid,
    platform,
  });
  return Object.freeze({
    async initialize() {
      await ensurePrivateDirectory(parent, fsModule, uid, platform);
      await ensurePrivateDirectory(directory, fsModule, uid, platform);
      return store;
    },
  });
}

export const LEDGER_FS_MODES = Object.freeze({
  directory: DIRECTORY_MODE,
  file: FILE_MODE,
});
