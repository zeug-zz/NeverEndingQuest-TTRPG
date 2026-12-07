// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import * as https from "node:https";
import {
  createHash,
  randomBytes as nativeRandomBytes,
} from "node:crypto";
import { lookup as nativeLookup } from "node:dns/promises";
import {
  assertRealAgentEnvironment,
  resolvePublicAddress,
  validateBookedHostname,
  validateBookedTargetUrl,
} from "./pinned-origin.mjs";
import { parseJsonStrict } from "../canonical-json.mjs";

const PLAYER_ENDPOINTS = Object.freeze({
  shell: Object.freeze({ method: "GET", path: "/" }),
  login: Object.freeze({ method: "POST", path: "/api/player/login" }),
  snapshot: Object.freeze({ method: "GET", path: "/api/player/snapshot" }),
  logout: Object.freeze({ method: "POST", path: "/api/player/logout" }),
});
const MAX_RESPONSE_BYTES = 1024 * 1024;
const MAX_HEADERS = 100;
const MAX_HEADER_BYTES = 16 * 1024;
const MAX_REQUEST_BYTES = 16 * 1024;
const REQUEST_TIMEOUT_MS = 30_000;
const TOTAL_TIMEOUT_MS = 20 * 60_000;
const COOKIE_VALUE = /^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/;
const COOKIE_NAMES = new Set([
  "neq_player_prelogin",
  "neq_player_session",
]);
const BUILD_ID = /^[a-f0-9]{32}$/;
const CSRF_TOKEN = /^[A-Za-z0-9_-]{32,128}$/;

function safeError(code) {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

function headerValue(headers, name) {
  const target = name.toLowerCase();
  if (Array.isArray(headers)) {
    const values = headers
      .filter(([key]) => typeof key === "string" &&
        key.toLowerCase() === target)
      .map(([, value]) => value);
    return values.length === 1 ? values[0] : undefined;
  }
  for (const key of Object.keys(headers ?? {})) {
    if (key.toLowerCase() === target) return headers[key];
  }
  return undefined;
}

function validHeaderName(name) {
  return typeof name === "string" &&
    /^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/.test(name);
}

function validHeaderValue(value) {
  return typeof value === "string" &&
    /^[\x09\x20-\x7e\x80-\xff]*$/.test(value);
}

function responseHeaderEntries(response) {
  const raw = response?.rawHeaders;
  if (Array.isArray(raw)) {
    if (raw.length % 2 !== 0) throw safeError("agent_response_headers_invalid");
    const result = [];
    for (let index = 0; index < raw.length; index += 2) {
      result.push([raw[index], raw[index + 1]]);
    }
    return result;
  }
  const headers = response?.headers;
  if (headers === null || typeof headers !== "object") return [];
  const result = [];
  for (const [name, value] of Object.entries(headers)) {
    if (Array.isArray(value)) {
      for (const item of value) result.push([name, item]);
    } else if (typeof value === "string") {
      result.push([name, value]);
    }
  }
  return result;
}

function cookieParts(header) {
  if (typeof header !== "string" ||
      header.length > 4096 ||
      /[\r\n\u0000]/.test(header)) {
    return null;
  }
  const sections = header.split(";");
  const first = sections.shift();
  const firstParts = first?.split("=");
  if (!firstParts || firstParts.length < 2) return null;
  const name = firstParts.shift().trim();
  const value = firstParts.join("=").trim();
  if (!COOKIE_VALUE.test(name) ||
      value.length > 2048 ||
      /[\s;,]/.test(value)) {
    return null;
  }
  let path = "/";
  let secure = false;
  let httpOnly = false;
  let sameSite;
  let maxAge;
  const seen = new Set();
  for (const section of sections) {
    const attributeParts = section.split("=");
    const key = attributeParts.shift().trim().toLowerCase();
    const attribute = attributeParts.join("=").trim();
    if (!key || seen.has(key)) return null;
    seen.add(key);
    if (key === "secure" && attribute === "") secure = true;
    else if (key === "httponly" && attribute === "") httpOnly = true;
    else if (key === "samesite") sameSite = attribute.toLowerCase();
    else if (key === "path") path = attribute;
    else if (key === "max-age" && /^-?[0-9]{1,9}$/.test(attribute)) {
      maxAge = Number(attribute);
    } else {
      // Do not accept domain-scoped or otherwise broadened cookie attributes.
      return null;
    }
  }
  if (!secure ||
      !httpOnly ||
      sameSite !== "strict" ||
      path !== "/" ||
      maxAge === undefined ||
      maxAge > 86_400 ||
      /[\r\n\u0000]/.test(path)) {
    return null;
  }
  if (value === "" && !(maxAge !== undefined && maxAge <= 0)) return null;
  return { name, value, path, secure, httpOnly, maxAge };
}

function pathMatches(cookiePath, requestPath) {
  if (cookiePath === "/") return true;
  if (requestPath === cookiePath) return true;
  const prefix = cookiePath.endsWith("/") ? cookiePath : `${cookiePath}/`;
  return requestPath.slice(0, prefix.length) === prefix;
}

function validateBody(body) {
  if (body === undefined || body === null) return undefined;
  if (!Buffer.isBuffer(body)) {
    throw safeError("agent_request_body_invalid");
  }
  const bytes = body;
  if (bytes.length > MAX_REQUEST_BYTES) {
    throw safeError("agent_request_body_too_large");
  }
  return bytes;
}

function exactRecordKeys(value, keys) {
  if (value === null ||
      typeof value !== "object" ||
      Array.isArray(value)) {
    return false;
  }
  const own = Reflect.ownKeys(value);
  return own.length === keys.length &&
    own.every((key) => typeof key === "string") &&
    [...own].sort().join("\0") === [...keys].sort().join("\0") &&
    own.every((key) => {
      const descriptor = Object.getOwnPropertyDescriptor(value, key);
      return descriptor?.enumerable === true &&
        Object.hasOwn(descriptor, "value");
    });
}

function validateRequestBody(endpoint, body) {
  if (endpoint === "shell" || endpoint === "snapshot") {
    if (body !== undefined) throw safeError("agent_request_shape_refused");
    return;
  }
  let payload;
  try {
    payload = parseJsonStrict(body);
  } catch {
    throw safeError("agent_request_body_invalid");
  }
  if (endpoint === "login") {
    if (!exactRecordKeys(payload, ["csrf_token", "password"]) ||
        typeof payload.csrf_token !== "string" ||
        !CSRF_TOKEN.test(payload.csrf_token) ||
        typeof payload.password !== "string" ||
        payload.password.length < 1 ||
        payload.password.length > 256 ||
        /[\r\n\u0000]/.test(payload.password)) {
      throw safeError("agent_request_body_invalid");
    }
    return;
  }
  if (endpoint === "logout" &&
      exactRecordKeys(payload, ["csrf_token"]) &&
      typeof payload.csrf_token === "string" &&
      CSRF_TOKEN.test(payload.csrf_token)) {
    return;
  }
  throw safeError("agent_request_body_invalid");
}

function resolveWithin(hostname, resolver, timeoutMs, timerApi) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const timer = timerApi.setTimeout(() => {
      if (settled) return;
      settled = true;
      reject(safeError("agent_dns_timeout"));
    }, timeoutMs);
    Promise.resolve()
      .then(() => resolvePublicAddress(hostname, resolver))
      .then(
        (address) => {
          if (settled) return;
          settled = true;
          timerApi.clearTimeout(timer);
          resolve(address);
        },
        () => {
          if (settled) return;
          settled = true;
          timerApi.clearTimeout(timer);
          reject(safeError("agent_dns_resolution_failed"));
        },
      );
  });
}

function readResponseBody(response, timeoutMs, timerApi, expectedLength) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    let settled = false;
    const timer = timerApi.setTimeout(() => {
      finish(safeError("agent_request_timeout"));
      response.destroy?.();
    }, timeoutMs);
    const finish = (error, body) => {
      if (settled) return;
      settled = true;
      timerApi.clearTimeout(timer);
      response.removeListener?.("data", onData);
      response.removeListener?.("end", onEnd);
      response.removeListener?.("error", onError);
      if (error) reject(error);
      else resolve(body);
    };
    const onData = (chunk) => {
      let bytes;
      try {
        bytes = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
      } catch {
        finish(safeError("agent_response_body_invalid"));
        response.destroy?.();
        return;
      }
      size += bytes.length;
      if (size > MAX_RESPONSE_BYTES) {
        finish(safeError("agent_response_too_large"));
        response.destroy?.();
        return;
      }
      chunks.push(bytes);
    };
    const onEnd = () => {
      if (response.complete === false ||
          expectedLength !== undefined && size !== expectedLength) {
        finish(safeError("agent_response_body_invalid"));
        return;
      }
      finish(null, Buffer.concat(chunks, size));
    };
    const onError = () => finish(safeError("agent_response_unavailable"));
    response.on("data", onData);
    response.once("end", onEnd);
    response.once("error", onError);
    if (response.complete === true && Array.isArray(response.chunks)) {
      for (const chunk of response.chunks) onData(chunk);
      onEnd();
    }
  });
}

export function isAllowedPlayerEndpoint(endpoint, method) {
  const selected = PLAYER_ENDPOINTS[endpoint];
  return selected !== undefined && selected.method === method;
}

/**
 * Create a single-booked-host HTTP boundary. Every request resolves all DNS
 * answers, rejects any non-public answer, and connects only to one pinned IP.
 *
 * @param {object} options
 * @returns {object}
 */
export function createPinnedHttpsClient({
  hostname,
  targetUrl = `https://${hostname}/`,
  resolver = nativeLookup,
  requestFactory = https.request,
  env = process.env,
  now = Date.now,
  timerApi = globalThis,
  randomBytes,
  requestTimeoutMs = REQUEST_TIMEOUT_MS,
  totalTimeoutMs = TOTAL_TIMEOUT_MS,
} = {}) {
  assertRealAgentEnvironment(env);
  validateBookedHostname(hostname);
  const target = validateBookedTargetUrl(targetUrl, hostname);
  if (typeof resolver !== "function" ||
      typeof requestFactory !== "function" ||
      typeof now !== "function" ||
      typeof timerApi?.setTimeout !== "function" ||
      typeof timerApi?.clearTimeout !== "function" ||
      !Number.isSafeInteger(requestTimeoutMs) ||
      requestTimeoutMs < 1 ||
      requestTimeoutMs > REQUEST_TIMEOUT_MS ||
      !Number.isSafeInteger(totalTimeoutMs) ||
      totalTimeoutMs < requestTimeoutMs ||
      totalTimeoutMs > TOTAL_TIMEOUT_MS) {
    throw safeError("agent_https_configuration_invalid");
  }
  const createdAt = now();
  if (!Number.isFinite(createdAt) || createdAt < 0) {
    throw safeError("agent_https_clock_invalid");
  }
  const cookies = new Map();

  const cookieHeader = (path, acceptedNames) => {
    const selected = [];
    for (const [name, cookie] of cookies) {
      if (cookie.expiresAt !== null && cookie.expiresAt <= now()) {
        cookies.delete(name);
      } else if (acceptedNames.includes(name) &&
          cookie.secure &&
          cookie.httpOnly &&
          pathMatches(cookie.path, path)) {
        selected.push(`${name}=${cookie.value}`);
      }
    }
    return selected.length === 0 ? undefined : selected.join("; ");
  };

  const storeCookies = (entries, endpoint) => {
    const allowedNames = endpoint === "shell"
      ? new Set(["neq_player_prelogin"])
      : endpoint === "login"
        ? COOKIE_NAMES
        : endpoint === "logout"
          ? new Set(["neq_player_session"])
        : new Set();
    const namesSeen = new Set();
    for (const [name, value] of entries) {
      if (name.toLowerCase() !== "set-cookie") continue;
      const candidates = Array.isArray(value) ? value : [value];
      for (const candidate of candidates) {
        const parsed = cookieParts(candidate);
        if (!parsed ||
            !COOKIE_NAMES.has(parsed.name) ||
            !allowedNames.has(parsed.name)) {
          continue;
        }
        if (namesSeen.has(parsed.name)) {
          throw safeError("agent_response_cookie_ambiguous");
        }
        namesSeen.add(parsed.name);
        if (parsed.value === "" ||
            parsed.maxAge !== undefined && parsed.maxAge <= 0) {
          cookies.delete(parsed.name);
          continue;
        }
        const expiresAt = parsed.maxAge === undefined
          ? null
          : now() + Math.min(parsed.maxAge, 86_400) * 1000;
        cookies.set(parsed.name, Object.freeze({
          value: parsed.value,
          path: parsed.path,
          secure: parsed.secure,
          httpOnly: parsed.httpOnly,
          expiresAt,
        }));
      }
    }
  };

  const request = async ({
    endpoint,
    body,
    headers = {},
    timeout_ms,
  } = {}) => {
    assertRealAgentEnvironment(env);
    const route = PLAYER_ENDPOINTS[endpoint];
    if (route === undefined ||
        headers === null ||
        typeof headers !== "object" ||
        Array.isArray(headers)) {
      throw safeError("agent_route_refused");
    }
    const headerShapes = {
      shell: [],
      login: ["content-type", "origin"],
      snapshot: [
        "origin",
        "x-neq-client-build",
        "x-neq-protocol-version",
      ],
      logout: ["content-type", "origin"],
    };
    const requiredHeaders = headerShapes[endpoint];
    const supplied = Object.create(null);
    const normalizedNames = new Set();
    let ownHeaderKeys;
    try {
      const prototype = Object.getPrototypeOf(headers);
      ownHeaderKeys = Reflect.ownKeys(headers);
      if (prototype !== Object.prototype &&
          prototype !== null) {
        throw safeError("agent_request_header_refused");
      }
    } catch {
      throw safeError("agent_request_header_refused");
    }
    for (const key of ownHeaderKeys) {
      if (typeof key !== "string") {
        throw safeError("agent_request_header_refused");
      }
      let descriptor;
      try {
        descriptor = Object.getOwnPropertyDescriptor(headers, key);
      } catch {
        throw safeError("agent_request_header_refused");
      }
      const lower = key.toLowerCase();
      if (!validHeaderName(key) ||
          !requiredHeaders.includes(lower) ||
          normalizedNames.has(lower) ||
          descriptor?.enumerable !== true ||
          !Object.hasOwn(descriptor, "value") ||
          !validHeaderValue(descriptor.value)) {
        throw safeError("agent_request_header_refused");
      }
      const value = descriptor.value;
      if ((lower === "origin" && value !== `https://${hostname}`) ||
          (lower === "content-type" && value !== "application/json") ||
          (lower === "x-neq-client-build" && !BUILD_ID.test(value)) ||
          (lower === "x-neq-protocol-version" && value !== "1")) {
        throw safeError("agent_request_header_refused");
      }
      normalizedNames.add(lower);
      supplied[key] = value;
    }
    if (requiredHeaders.some((name) => !normalizedNames.has(name)) ||
        normalizedNames.size !== requiredHeaders.length) {
      throw safeError("agent_request_header_refused");
    }
    if (endpoint === "snapshot" &&
        (!normalizedNames.has("x-neq-client-build") ||
         !normalizedNames.has("x-neq-protocol-version"))) {
      throw safeError("agent_request_header_refused");
    }
    const bytes = validateBody(body);
    if ((endpoint === "login" || endpoint === "logout")
      ? bytes === undefined
      : bytes !== undefined) {
      throw safeError("agent_request_shape_refused");
    }
    if (bytes !== undefined) validateRequestBody(endpoint, bytes);
    if (endpoint === "login" && !hasCookie("neq_player_prelogin")) {
      throw safeError("agent_prelogin_cookie_unavailable");
    }
    if (["snapshot", "logout"].includes(endpoint) &&
        !hasCookie("neq_player_session")) {
      throw safeError("agent_player_session_unavailable");
    }
    if (endpoint === "snapshot" &&
        (headerValue(supplied, "x-neq-client-build") === undefined ||
         headerValue(supplied, "x-neq-protocol-version") !== "1")) {
      throw safeError("agent_request_header_refused");
    }
    if (endpoint === "logout" &&
        (!hasCookie("neq_player_session") ||
         headerValue(supplied, "origin") !== `https://${hostname}`)) {
      throw safeError("agent_request_shape_refused");
    }
    const current = now();
    const elapsed = current - createdAt;
    const remaining = totalTimeoutMs - elapsed;
    if (!Number.isFinite(current) ||
        !Number.isFinite(elapsed) ||
        elapsed < 0 ||
        remaining <= 0) {
      throw safeError("agent_total_timeout");
    }
    if (timeout_ms !== undefined &&
        (!Number.isSafeInteger(timeout_ms) || timeout_ms < 1)) {
      throw safeError("agent_request_timeout_invalid");
    }
    const cap = Math.min(
      requestTimeoutMs,
      timeout_ms ?? requestTimeoutMs,
      remaining,
    );
    const dnsStarted = now();
    let address;
    try {
      address = await resolveWithin(hostname, resolver, cap, timerApi);
    } catch (error) {
      if (error?.code === "agent_dns_timeout") throw error;
      throw safeError("agent_dns_resolution_failed");
    }
    const dnsElapsed = now() - dnsStarted;
    if (!Number.isFinite(dnsElapsed) ||
        dnsElapsed < 0 ||
        dnsElapsed >= cap) {
      throw safeError("agent_dns_timeout");
    }
    const requestCap = cap - dnsElapsed;
    const headersOut = {
      Accept: endpoint === "shell" ? "text/html" : "application/json",
      "Accept-Encoding": "identity",
      Connection: "close",
      Host: target.hostname,
      ...supplied,
    };
    if (bytes !== undefined) {
      headersOut["Content-Length"] = String(bytes.length);
    }
    const cookieNames = endpoint === "login"
      ? ["neq_player_prelogin"]
      : ["snapshot", "logout"].includes(endpoint)
        ? ["neq_player_session"]
        : [];
    const cookie = cookieHeader(route.path, cookieNames);
    if (cookie !== undefined) headersOut.Cookie = cookie;
    const lookup = (requestedHostname, lookupOptions, callback) => {
      if (requestedHostname !== hostname) {
        callback(safeError("agent_dns_hostname_mismatch"));
        return;
      }
      if (lookupOptions?.all === true) {
        callback(null, [{
          address: address.address,
          family: address.family,
        }]);
        return;
      }
      callback(null, address.address, address.family);
    };
    const options = {
      protocol: "https:",
      hostname,
      port: 443,
      method: route.method,
      path: route.path,
      headers: headersOut,
      agent: false,
      lookup,
      servername: hostname,
      rejectUnauthorized: true,
      minVersion: "TLSv1.2",
      maxHeaderSize: MAX_HEADER_BYTES,
      timeout: requestCap,
    };
    const result = await new Promise((resolve, reject) => {
      let settled = false;
      let requestObject;
      let timer;
      const finish = (error, value) => {
        if (settled) return;
        settled = true;
        if (timer !== undefined) timerApi.clearTimeout(timer);
        if (error) reject(error);
        else resolve(value);
      };
      const fail = () => finish(safeError("agent_request_unavailable"));
      timer = timerApi.setTimeout(() => {
        requestObject?.destroy?.();
        finish(safeError("agent_request_timeout"));
      }, requestCap);
      try {
        requestObject = requestFactory(options, (response) => {
          if (settled) {
            response.destroy?.();
            return;
          }
          const status = response.statusCode;
          let entries;
          try {
            entries = responseHeaderEntries(response);
          } catch {
            finish(safeError("agent_response_headers_invalid"));
            response.destroy?.();
            return;
          }
          let headerBytes = 0;
          for (const [name, value] of entries) {
            if (!validHeaderName(name) || !validHeaderValue(value)) {
              finish(safeError("agent_response_headers_invalid"));
              response.destroy?.();
              return;
            }
            headerBytes += Buffer.byteLength(name, "latin1") +
              Buffer.byteLength(value, "latin1");
          }
          if (!Number.isInteger(status) ||
              status < 200 ||
              status > 599 ||
              entries.length > MAX_HEADERS ||
              headerBytes > MAX_HEADER_BYTES) {
            finish(safeError("agent_response_headers_invalid"));
            response.destroy?.();
            return;
          }
          if (status >= 300 && status < 400) {
            finish(safeError("agent_redirect_refused"));
            response.destroy?.();
            return;
          }
          const contentLengths = entries
            .filter(([name]) => name.toLowerCase() === "content-length")
            .map(([, value]) => value);
          const contentLength = contentLengths[0];
          const transferEncodings = entries
            .filter(([name]) => name.toLowerCase() === "transfer-encoding")
            .map(([, value]) => value.toLowerCase());
          const contentEncodings = entries
            .filter(([name]) => name.toLowerCase() === "content-encoding")
            .map(([, value]) => value.toLowerCase());
          if (contentLengths.length > 1 ||
              transferEncodings.length > 1 ||
              contentLengths.length > 0 && transferEncodings.length > 0 ||
              transferEncodings.length === 1 &&
                transferEncodings[0] !== "chunked" ||
              contentEncodings.some((value) => value !== "identity") ||
              contentLength !== undefined &&
              (!/^(0|[1-9][0-9]{0,8})$/.test(String(contentLength)) ||
               Number(contentLength) > MAX_RESPONSE_BYTES)) {
            finish(safeError("agent_response_too_large"));
            response.destroy?.();
            return;
          }
          void readResponseBody(
            response,
            requestCap,
            timerApi,
            contentLength === undefined ? undefined : Number(contentLength),
          ).then(
            (responseBody) => {
              try {
                storeCookies(entries, endpoint);
              } catch {
                finish(safeError("agent_response_cookie_ambiguous"));
                return;
              }
              finish(null, Object.freeze({
                status,
                headers: Object.freeze(entries
                  .filter(([name]) => name.toLowerCase() !== "set-cookie")
                  .map(([name, value]) => Object.freeze([name, value]))),
                body: responseBody,
              }));
            },
            () => finish(safeError("agent_response_unavailable")),
          );
        });
        requestObject.once("error", fail);
        requestObject.setTimeout?.(requestCap, () => {
          requestObject.destroy?.();
          finish(safeError("agent_request_timeout"));
        });
        requestObject.end(bytes);
      } catch {
        finish(safeError("agent_request_unavailable"));
      }
    });
    return result;
  };

  const hasCookie = (name) => {
    if (typeof name !== "string" || !COOKIE_NAMES.has(name)) return false;
    const cookie = cookies.get(name);
    if (!cookie) return false;
    if (cookie.expiresAt !== null && cookie.expiresAt <= now()) {
      cookies.delete(name);
      return false;
    }
    return cookie.secure === true && cookie.httpOnly === true;
  };

  const openWebSocket = async ({ timeout_ms } = {}) => {
    assertRealAgentEnvironment(env);
    if (!hasCookie("neq_player_session")) {
      throw safeError("agent_player_session_unavailable");
    }
    const current = now();
    const elapsed = current - createdAt;
    const remaining = totalTimeoutMs - elapsed;
    if (!Number.isFinite(current) ||
        !Number.isFinite(elapsed) ||
        elapsed < 0 ||
        remaining <= 0) {
      throw safeError("agent_total_timeout");
    }
    if (timeout_ms !== undefined &&
        (!Number.isSafeInteger(timeout_ms) || timeout_ms < 1)) {
      throw safeError("agent_request_timeout_invalid");
    }
    const cap = Math.min(
      requestTimeoutMs,
      timeout_ms ?? requestTimeoutMs,
      remaining,
    );
    const dnsStarted = now();
    let address;
    try {
      address = await resolveWithin(hostname, resolver, cap, timerApi);
    } catch (error) {
      if (error?.code === "agent_dns_timeout") throw error;
      throw safeError("agent_dns_resolution_failed");
    }
    const dnsElapsed = now() - dnsStarted;
    if (!Number.isFinite(dnsElapsed) ||
        dnsElapsed < 0 ||
        dnsElapsed >= cap) {
      throw safeError("agent_dns_timeout");
    }
    const requestCap = cap - dnsElapsed;
    let keyBytes;
    try {
      keyBytes = typeof randomBytes === "function"
        ? Buffer.from(randomBytes(16))
        : randomBytes === undefined
          ? Buffer.from(nativeRandomBytes(16))
          : Buffer.alloc(0);
    } catch {
      throw safeError("agent_websocket_key_unavailable");
    }
    if (keyBytes.length !== 16) {
      throw safeError("agent_websocket_key_unavailable");
    }
    const key = keyBytes.toString("base64");
    const path = "/socket.io/?EIO=4&transport=websocket";
    const headers = {
      Connection: "Upgrade",
      Host: hostname,
      Origin: `https://${hostname}`,
      "Sec-WebSocket-Key": key,
      "Sec-WebSocket-Version": "13",
      Upgrade: "websocket",
    };
    const cookie = cookieHeader(path, ["neq_player_session"]);
    if (cookie !== undefined) headers.Cookie = cookie;
    const lookup = (requestedHostname, lookupOptions, callback) => {
      if (requestedHostname !== hostname) {
        callback(safeError("agent_dns_hostname_mismatch"));
        return;
      }
      if (lookupOptions?.all === true) {
        callback(null, [{ address: address.address, family: address.family }]);
        return;
      }
      callback(null, address.address, address.family);
    };
    const options = {
      protocol: "https:",
      hostname,
      port: 443,
      method: "GET",
      path,
      headers,
      agent: false,
      lookup,
      servername: hostname,
      rejectUnauthorized: true,
      minVersion: "TLSv1.2",
      maxHeaderSize: MAX_HEADER_BYTES,
      timeout: requestCap,
    };
    return new Promise((resolve, reject) => {
      let settled = false;
      let timer;
      let requestObject;
      const finish = (error, value) => {
        if (settled) return;
        settled = true;
        if (timer !== undefined) timerApi.clearTimeout(timer);
        if (error) reject(error);
        else resolve(value);
      };
      const fail = () => finish(safeError("agent_websocket_unavailable"));
      try {
        requestObject = requestFactory(options);
        requestObject.once("error", fail);
        requestObject.once("response", (response) => {
          const status = response.statusCode;
          finish(safeError(status >= 300 && status < 400
            ? "agent_redirect_refused"
            : "agent_websocket_upgrade_refused"));
          response.destroy?.();
        });
        requestObject.once("upgrade", (response, socket, head) => {
          if (settled) {
            socket.destroy?.();
            return;
          }
          let entries;
          try {
            entries = responseHeaderEntries(response);
          } catch {
            socket.destroy?.();
            finish(safeError("agent_websocket_upgrade_invalid"));
            return;
          }
          let headerBytes = 0;
          for (const [name, value] of entries) {
            if (!validHeaderName(name) || !validHeaderValue(value)) {
              socket.destroy?.();
              finish(safeError("agent_websocket_upgrade_invalid"));
              return;
            }
            headerBytes += Buffer.byteLength(name, "latin1") +
              Buffer.byteLength(value, "latin1");
          }
          const headerValues = (name) => entries
            .filter(([candidate]) => candidate.toLowerCase() === name)
            .map(([, value]) => value);
          const connection = headerValues("connection");
          const upgrade = headerValues("upgrade");
          const accept = headerValues("sec-websocket-accept");
          const extensions = headerValues("sec-websocket-extensions");
          const protocols = headerValues("sec-websocket-protocol");
          const framingHeaders = [
            ...headerValues("content-length"),
            ...headerValues("transfer-encoding"),
          ];
          const expectedAccept = createHash("sha1")
            .update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`)
            .digest("base64");
          const connectionTokens = connection.length === 1
            ? connection[0].split(",").map((value) =>
              value.trim().toLowerCase())
            : [];
          if (response.statusCode !== 101 ||
              entries.length > MAX_HEADERS ||
              headerBytes > MAX_HEADER_BYTES ||
              upgrade.length !== 1 ||
              upgrade[0].trim().toLowerCase() !== "websocket" ||
              !connectionTokens.includes("upgrade") ||
              accept.length !== 1 ||
              accept[0] !== expectedAccept ||
              extensions.length !== 0 ||
              protocols.length !== 0 ||
              framingHeaders.length !== 0 ||
              !Buffer.isBuffer(head)) {
            socket.destroy?.();
            finish(safeError("agent_websocket_upgrade_invalid"));
            return;
          }
          finish(null, Object.freeze({ socket, head }));
        });
        requestObject.setTimeout?.(requestCap, () => {
          requestObject.destroy?.();
          finish(safeError("agent_request_timeout"));
        });
        timer = timerApi.setTimeout(() => {
          requestObject?.destroy?.();
          finish(safeError("agent_request_timeout"));
        }, requestCap);
        requestObject.end();
      } catch {
        finish(safeError("agent_websocket_unavailable"));
      }
    });
  };

  return Object.freeze({
    hostname,
    targetUrl: target.href,
    request,
    openWebSocket,
    hasCookie,
    forgetCookies() {
      cookies.clear();
    },
  });
}

export const HTTPS_CLIENT_LIMITS = Object.freeze({
  maxHeaders: MAX_HEADERS,
  maxHeaderBytes: MAX_HEADER_BYTES,
  maxRequestBytes: MAX_REQUEST_BYTES,
  maxResponseBytes: MAX_RESPONSE_BYTES,
  maxRequestTimeoutMs: REQUEST_TIMEOUT_MS,
  maxTotalTimeoutMs: TOTAL_TIMEOUT_MS,
});
