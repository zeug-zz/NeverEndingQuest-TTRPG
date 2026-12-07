// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { spawn } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { lookup as dnsLookup } from "node:dns/promises";
import { constants as fsConstants } from "node:fs";
import * as fs from "node:fs/promises";
import * as http from "node:http";
import * as https from "node:https";
import { performance } from "node:perf_hooks";
import * as net from "node:net";
import process from "node:process";

import { collectBoundedOutput } from "./real-ports-guards.mjs";
import {
  isPublicDnsHostname,
  isPublicIpAddress,
} from "./public-host.mjs";

const MAX_FILE_BYTES = 16 * 1024 * 1024;
const MAX_TREE_FILES = 512;
const MAX_TREE_BYTES = 32 * 1024 * 1024;
const MAX_OUTPUT_BYTES = 64 * 1024;
const MAX_DNS_ADDRESSES = 32;
const MAX_HTTP_HEADER_BYTES = 16 * 1024;
const TEST_ENV_KEYS = Object.freeze([
  "CI",
  "GITHUB_ACTIONS",
  "JEST_WORKER_ID",
  "N4_GATE_TEST_PYTHON",
  "NODE_ENV",
  "NODE_TEST_CONTEXT",
  "VITEST",
]);

export function isTestEnvironment(env) {
  if (env === null || typeof env !== "object") return true;
  if (Object.hasOwn(env, "N4_GATE_TEST_PYTHON")) return true;
  return TEST_ENV_KEYS.some((key) => {
    if (key === "N4_GATE_TEST_PYTHON" || !Object.hasOwn(env, key)) {
      return false;
    }
    const value = env[key];
    return typeof value === "string" &&
      value.length > 0 &&
      value !== "false" &&
      value !== "0";
  });
}

function finiteBound(value, minimum, maximum) {
  return Number.isSafeInteger(value) && value >= minimum && value <= maximum;
}

function collectChunks(state, chunk) {
  if (state.bytes >= MAX_OUTPUT_BYTES) {
    state.truncated = true;
    return;
  }
  const remaining = MAX_OUTPUT_BYTES - state.bytes;
  const bytes = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
  const selected = bytes.subarray(0, Math.max(0, remaining));
  if (selected.length > 0) state.chunks.push(selected);
  state.bytes += selected.length;
  if (selected.length < bytes.length) state.truncated = true;
}

function normalizeOutput(state) {
  const result = collectBoundedOutput(state.chunks, MAX_OUTPUT_BYTES);
  return Object.freeze({
    text: result.text,
    bytes: result.bytes,
    truncated: state.truncated || result.truncated,
  });
}

function isSafeLocalControlUrl(url) {
  return url.protocol === "http:" &&
    url.hostname === "127.0.0.1" &&
    url.port === "8360" &&
    url.username === "" &&
    url.password === "" &&
    url.hash === "";
}

function isSafePublicHttpsUrl(url) {
  return url.protocol === "https:" &&
    url.username === "" &&
    url.password === "" &&
    (url.port === "" || url.port === "443") &&
    url.hash === "" &&
    isPublicDnsHostname(url.hostname);
}

function safeError(code) {
  const error = new Error(code);
  error.code = code;
  return error;
}

function validatePublicAddresses(addresses) {
  if (!Array.isArray(addresses) ||
      addresses.length === 0 ||
      addresses.length > MAX_DNS_ADDRESSES ||
      addresses.some((item) =>
        item === null ||
        typeof item !== "object" ||
        !isPublicIpAddress(item.address, item.family)
      )) {
    throw safeError("ERR_PUBLIC_DNS_REJECTED");
  }
  return Object.freeze(addresses.map(({ address, family }) =>
    Object.freeze({ address, family })
  ));
}

function boundedRequest(urlValue, {
  method = "GET",
  headers = {},
  body = undefined,
  timeoutMs = 10_000,
  maxResponseBytes = MAX_OUTPUT_BYTES,
} = {}, timers, resolveHost = dnsLookup, clients = { http, https }) {
  let url;
  try {
    url = new URL(urlValue);
  } catch {
    return Promise.reject(new TypeError("request_url_invalid"));
  }
  if ((!isSafeLocalControlUrl(url) && !isSafePublicHttpsUrl(url)) ||
      !["GET", "HEAD", "POST"].includes(method) ||
      !finiteBound(timeoutMs, 1, 30_000) ||
      !finiteBound(maxResponseBytes, 1, MAX_OUTPUT_BYTES) ||
      headers === null ||
      typeof headers !== "object" ||
      Array.isArray(headers) ||
      Object.keys(headers).length > 16 ||
      Object.entries(headers).some(([name, value]) =>
        !/^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,128}$/.test(name) ||
        typeof value !== "string" ||
        value.length > 4096 ||
        /[\0\r\n]/.test(value)
      ) ||
      (body !== undefined &&
        (typeof body !== "string" ||
          new TextEncoder().encode(body).byteLength > 8192)) ||
      typeof timers?.setTimeout !== "function" ||
      typeof timers?.clearTimeout !== "function") {
    return Promise.reject(new TypeError("request_contract_invalid"));
  }
  const client = url.protocol === "https:"
    ? clients.httpsClient
    : clients.httpClient;
  return new Promise((resolve, reject) => {
    let settled = false;
    let total = 0;
    const chunks = [];
    let request = null;
    let deadlineTimer;
    const clearDeadline = () => {
      if (deadlineTimer !== undefined) timers.clearTimeout(deadlineTimer);
    };
    const rejectOnce = (error) => {
      if (settled) return;
      settled = true;
      clearDeadline();
      reject(error);
    };
    deadlineTimer = timers.setTimeout(() => {
      const error = safeError("ERR_SOCKET_TIMEOUT");
      if (request !== null) request.destroy(error);
      rejectOnce(error);
    }, timeoutMs);
    const issueRequest = (lookup) => {
      if (settled) return;
      request = client.request(url, {
        method,
        headers,
        agent: false,
        timeout: timeoutMs,
        ...(lookup === null
          ? {}
          : {
            lookup,
            servername: url.hostname,
            maxHeaderSize: MAX_HTTP_HEADER_BYTES,
          }),
      }, (response) => {
        response.on("data", (chunk) => {
          if (settled) return;
          const bytes = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
          total += bytes.length;
          if (total > maxResponseBytes) {
            const error = safeError("ERR_RESPONSE_TOO_LARGE");
            request.destroy(error);
            rejectOnce(error);
            return;
          }
          chunks.push(bytes);
        });
        response.on("error", (error) => {
          rejectOnce(error);
        });
        response.on("end", () => {
          if (settled) return;
          settled = true;
          clearDeadline();
          resolve(Object.freeze({
            statusCode: response.statusCode ?? 0,
            headers: Object.freeze({ ...response.headers }),
            body: Buffer.concat(chunks, total).toString("utf8"),
          }));
        });
      });
      request.on("timeout", () => {
        const error = safeError("ERR_SOCKET_TIMEOUT");
        request.destroy(error);
      });
      request.on("error", rejectOnce);
      if (body !== undefined) request.write(body);
      request.end();
    };
    const resolveAndIssue = async () => {
      try {
        if (url.protocol !== "https:") {
          issueRequest(null);
          return;
        }
        const addresses = validatePublicAddresses(
          await resolveHost(url.hostname, { all: true, order: "verbatim" }),
        );
        const lookup = (hostname, options, callback) => {
          if (typeof callback !== "function" ||
              hostname.toLowerCase() !== url.hostname.toLowerCase()) {
            callback?.(safeError("ERR_PUBLIC_DNS_REJECTED"));
            return;
          }
          const familyAddresses = options?.family
            ? addresses.filter((item) => item.family === options.family)
            : addresses;
          if (familyAddresses.length === 0) {
            callback(safeError("ERR_PUBLIC_DNS_REJECTED"));
            return;
          }
          if (options?.all === true) {
            callback(null, familyAddresses);
          } else {
            callback(null, familyAddresses[0].address, familyAddresses[0].family);
          }
        };
        issueRequest(lookup);
      } catch (error) {
        rejectOnce(error);
      }
    };
    void resolveAndIssue();
  });
}

function probeLoopbackPort(port, timeoutMs = 1000, timers) {
  if (!finiteBound(port, 1, 65535) || !finiteBound(timeoutMs, 1, 5000)) {
    return Promise.reject(new TypeError("port_probe_invalid"));
  }
  if (typeof timers?.setTimeout !== "function" ||
      typeof timers?.clearTimeout !== "function") {
    return Promise.reject(new TypeError("port_probe_invalid"));
  }
  return new Promise((resolve, reject) => {
    let settled = false;
    const socket = net.createConnection({ host: "127.0.0.1", port });
    const finish = (result, error = null) => {
      if (settled) return;
      settled = true;
      timers.clearTimeout(deadlineTimer);
      socket.destroy();
      if (error !== null) reject(error);
      else resolve(Object.freeze(result));
    };
    const deadlineTimer = timers.setTimeout(() => finish({ listening: false }), timeoutMs);
    socket.setTimeout(timeoutMs);
    socket.once("connect", () => finish({ listening: true }));
    socket.once("timeout", () => finish({ listening: false }));
    socket.once("error", (error) => {
      if (error?.code === "ECONNREFUSED" || error?.code === "EHOSTUNREACH") {
        finish({ listening: false });
      } else {
        finish(null, error);
      }
    });
  });
}

export function createNodeRealPortsSys({
  resolveHost = dnsLookup,
  httpClient = http,
  httpsClient = https,
} = {}) {
  if (typeof resolveHost !== "function" ||
      typeof httpClient?.request !== "function" ||
      typeof httpsClient?.request !== "function") {
    throw new TypeError("dns_resolver_invalid");
  }
  const clients = Object.freeze({ httpClient, httpsClient });
  const env = Object.freeze({ ...process.env });
  const sys = {
    env,
    runtime: Object.freeze({
      isTestEnvironment() {
        return isTestEnvironment(env);
      },
      hostLane() {
        if (process.platform === "darwin" && process.arch === "arm64") {
          return "macos-arm64";
        }
        if (process.platform === "linux" &&
            ["arm64", "aarch64"].includes(process.arch)) {
          return "linux-arm64";
        }
        return null;
      },
    }),
    fs: {
      async lstat(path) {
        const stat = await fs.lstat(path);
        return Object.freeze({
          isDirectory: stat.isDirectory(),
          isFile: stat.isFile(),
          isSymbolicLink: stat.isSymbolicLink(),
          mode: stat.mode & 0o777,
          size: stat.size,
        });
      },
      realpath(path) {
        return fs.realpath(path);
      },
      readlink(path) {
        return fs.readlink(path);
      },
      async readFileBounded(path, maxBytes) {
        if (!finiteBound(maxBytes, 1, MAX_FILE_BYTES)) {
          throw new TypeError("read_limit_invalid");
        }
        const flags = fsConstants.O_RDONLY |
          (fsConstants.O_NOFOLLOW ?? 0) |
          (fsConstants.O_CLOEXEC ?? 0);
        const handle = await fs.open(path, flags);
        try {
          const stat = await handle.stat();
          if (!stat.isFile() || stat.size > maxBytes) {
            throw new TypeError("file_unavailable");
          }
          const bytes = await handle.readFile();
          if (bytes.byteLength > maxBytes) {
            throw new TypeError("file_unavailable");
          }
          return bytes;
        } finally {
          await handle.close();
        }
      },
      async hashTree(root, {
        maxFiles = MAX_TREE_FILES,
        maxBytes = MAX_TREE_BYTES,
      } = {}) {
        if (!finiteBound(maxFiles, 1, MAX_TREE_FILES) ||
            !finiteBound(maxBytes, 1, MAX_TREE_BYTES)) {
          throw new TypeError("tree_limit_invalid");
        }
        const rootInfo = await fs.lstat(root);
        if (!rootInfo.isDirectory() || rootInfo.isSymbolicLink()) {
          throw new TypeError("tree_root_invalid");
        }
        const records = [];
        let totalBytes = 0;
        const walk = async (directory, relative) => {
          const entries = await fs.readdir(directory, { withFileTypes: true });
          entries.sort((left, right) => left.name.localeCompare(right.name));
          for (const entry of entries) {
            const absolute = `${directory}/${entry.name}`;
            const selected = relative ? `${relative}/${entry.name}` : entry.name;
            const metadata = await fs.lstat(absolute);
            if (metadata.isSymbolicLink()) {
              throw new TypeError("tree_symlink_rejected");
            }
            if (metadata.isDirectory()) {
              await walk(absolute, selected);
              continue;
            }
            if (!metadata.isFile()) throw new TypeError("tree_special_file_rejected");
            if (records.length >= maxFiles ||
                metadata.size > maxBytes - totalBytes) {
              throw new TypeError("tree_limit_exceeded");
            }
            const bytes = await sys.fs.readFileBounded(
              absolute,
              Math.min(MAX_FILE_BYTES, maxBytes - totalBytes),
            );
            totalBytes += bytes.byteLength;
            records.push({ path: selected, bytes });
          }
        };
        await walk(root, "");
        const digest = createHash("sha256");
        for (const record of records) {
          digest.update(record.path, "utf8");
          digest.update(Buffer.from([0]));
          digest.update(record.bytes);
          digest.update(Buffer.from([0]));
        }
        return digest.digest("hex");
      },
      mkdir(path, options) {
        return fs.mkdir(path, options);
      },
      copyFile(source, destination, flags = fsConstants.COPYFILE_EXCL) {
        return fs.copyFile(source, destination, flags);
      },
      writeFile(path, data, options) {
        return fs.writeFile(path, data, options);
      },
      rename(source, destination) {
        return fs.rename(source, destination);
      },
      chmod(path, mode) {
        return fs.chmod(path, mode);
      },
      unlink(path) {
        return fs.unlink(path);
      },
      async removeTree(path) {
        return fs.rm(path, { recursive: true, force: false });
      },
      async readdir(path) {
        return fs.readdir(path);
      },
    },
    crypto: {
      sha256(bytes) {
        return createHash("sha256").update(bytes).digest("hex");
      },
      randomBytes(length) {
        if (!finiteBound(length, 1, 64)) throw new TypeError("random_length_invalid");
        return randomBytes(length);
      },
    },
    timers: Object.freeze({
      setTimeout(callback, delay) {
        return globalThis.setTimeout(callback, delay);
      },
      clearTimeout(handle) {
        globalThis.clearTimeout(handle);
      },
    }),
    clock: Object.freeze({
      nowUtc() {
        return new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
      },
      monotonic() {
        return performance.now() / 1000;
      },
      sleep(seconds) {
        return new Promise((resolve) => sys.timers.setTimeout(resolve, seconds * 1000));
      },
    }),
    process: {
      spawn(command, args, options = {}) {
        if (typeof command !== "string" ||
            !command.startsWith("/") ||
            !Array.isArray(args) ||
            args.length > 32 ||
            args.some((arg) => typeof arg !== "string" ||
              arg.length > 4096 || /[\0\r\n]/.test(arg)) ||
            options.shell !== false ||
            typeof options.cwd !== "string" ||
            !options.cwd.startsWith("/") ||
            options.env === null ||
            typeof options.env !== "object" ||
            Array.isArray(options.env) ||
            !finiteBound(options.timeoutMs, 1, 120_000) ||
            !finiteBound(options.maxOutputBytes, 1, MAX_OUTPUT_BYTES)) {
          throw new TypeError("spawn_contract_invalid");
        }
        const child = spawn(command, args, {
          cwd: options.cwd,
          env: options.env,
          shell: false,
          detached: false,
          windowsHide: true,
          stdio: ["ignore", "pipe", "pipe"],
        });
        const state = { chunks: [], bytes: 0, truncated: false };
        child.stdout?.on("data", (chunk) => collectChunks(state, chunk));
        child.stderr?.on("data", (chunk) => collectChunks(state, chunk));
        let exitResult = null;
        let exitError = null;
        let resolveExit;
        const exitPromise = new Promise((resolve) => { resolveExit = resolve; });
        child.once("error", (error) => {
          exitError = error;
        });
        child.once("close", (code, signal) => {
          exitResult = Object.freeze({
            exitCode: Number.isInteger(code) ? code : null,
            signal: signal ?? null,
            output: normalizeOutput(state),
          });
          resolveExit(exitResult);
        });
        return Object.freeze({
          pid: child.pid,
          child,
          exitPromise,
          get exitError() { return exitError; },
          get exitResult() { return exitResult; },
          get output() { return normalizeOutput(state); },
        });
      },
      signal(handle, signal) {
        if (handle === null ||
            typeof handle !== "object" ||
            !handle.child ||
            !Number.isSafeInteger(handle.pid) ||
            handle.child.pid !== handle.pid ||
            !["SIGTERM", "SIGKILL"].includes(signal)) {
          return false;
        }
        try {
          return handle.child.kill(signal);
        } catch {
          return false;
        }
      },
      waitForExit(handle) {
        if (handle?.exitResult !== null && handle?.exitResult !== undefined) {
          return Promise.resolve(handle.exitResult);
        }
        if (handle?.exitError) return Promise.reject(handle.exitError);
        if (!handle?.exitPromise) {
          return Promise.reject(new TypeError("process_handle_invalid"));
        }
        return handle.exitPromise;
      },
      async runBounded(command, args, options = {}) {
        const handle = sys.process.spawn(command, args, options);
        let timer;
        let timedOut = false;
        const timeout = new Promise((_, reject) => {
          timer = sys.timers.setTimeout(() => {
            timedOut = true;
            sys.process.signal(handle, "SIGTERM");
            reject(new Error("process_timeout"));
          }, options.timeoutMs);
        });
        try {
          const result = await Promise.race([
            sys.process.waitForExit(handle),
            timeout,
          ]);
          if (result.output.bytes > options.maxOutputBytes) {
            throw new Error("process_output_limit");
          }
          return result;
        } catch (error) {
          if (timedOut) sys.process.signal(handle, "SIGKILL");
          throw error;
        } finally {
          if (!timedOut) sys.timers.clearTimeout(timer);
        }
      },
    },
    net: {
        request(url, options) {
          return boundedRequest(url, options, sys.timers, resolveHost, clients);
        },
        probeLoopbackPort(port, timeoutMs) {
          return probeLoopbackPort(port, timeoutMs, sys.timers);
        },
    },
  };
  return Object.freeze(sys);
}
