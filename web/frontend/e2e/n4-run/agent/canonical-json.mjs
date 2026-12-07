// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

const utf8Decoder = new TextDecoder("utf-8", { fatal: true });
const MAX_JSON_BYTES = 1024 * 1024;
const MAX_JSON_DEPTH = 64;
const MAX_JSON_NODES = 20_000;

function assertUnicodeScalars(value) {
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index);
    if (code >= 0xd800 && code <= 0xdbff) {
      const next = value.charCodeAt(index + 1);
      if (!(next >= 0xdc00 && next <= 0xdfff)) {
        throw new TypeError("canonical_json_unicode_invalid");
      }
      index += 1;
    } else if (code >= 0xdc00 && code <= 0xdfff) {
      throw new TypeError("canonical_json_unicode_invalid");
    }
  }
}

function canonicalNumber(value) {
  if (!Number.isFinite(value)) {
    throw new TypeError("canonical_json_number_invalid");
  }
  return JSON.stringify(value);
}

function canonicalValue(value, stack) {
  if (value === null) return "null";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number") return canonicalNumber(value);
  if (typeof value === "string") {
    assertUnicodeScalars(value);
    return JSON.stringify(value);
  }
  if (typeof value !== "object") {
    throw new TypeError("canonical_json_value_unsupported");
  }
  if (stack.has(value)) {
    throw new TypeError("canonical_json_cycle");
  }
  stack.add(value);
  try {
    if (Array.isArray(value)) {
      const ownKeys = Reflect.ownKeys(value);
      if (ownKeys.length !== value.length + 1 ||
          ownKeys.some((key) => {
            if (key === "length") return false;
            if (typeof key !== "string" || !/^(?:0|[1-9][0-9]*)$/.test(key)) {
              return true;
            }
            const index = Number(key);
            const descriptor = Object.getOwnPropertyDescriptor(value, key);
            return index >= value.length ||
              !descriptor ||
              !descriptor.enumerable;
          })) {
        throw new TypeError("canonical_json_array_invalid");
      }
      const parts = [];
      for (let index = 0; index < value.length; index += 1) {
        if (!Object.hasOwn(value, index)) {
          throw new TypeError("canonical_json_array_hole");
        }
        const descriptor = Object.getOwnPropertyDescriptor(value, String(index));
        if (!descriptor ||
            !descriptor.enumerable ||
            !Object.hasOwn(descriptor, "value")) {
          throw new TypeError("canonical_json_accessor_unsupported");
        }
        parts.push(canonicalValue(descriptor.value, stack));
      }
      return `[${parts.join(",")}]`;
    }

    const prototype = Object.getPrototypeOf(value);
    if (prototype !== Object.prototype && prototype !== null) {
      throw new TypeError("canonical_json_object_invalid");
    }
    const keys = Reflect.ownKeys(value);
    if (keys.some((key) => typeof key !== "string")) {
      throw new TypeError("canonical_json_symbol_key");
    }
    const orderedKeys = /** @type {string[]} */ (keys).sort();
    const parts = [];
    for (const key of orderedKeys) {
      const descriptor = Object.getOwnPropertyDescriptor(value, key);
      if (!descriptor ||
          !descriptor.enumerable ||
          !Object.hasOwn(descriptor, "value")) {
        throw new TypeError("canonical_json_accessor_unsupported");
      }
      assertUnicodeScalars(key);
      parts.push(
        `${JSON.stringify(key)}:${canonicalValue(descriptor.value, stack)}`,
      );
    }
    return `{${parts.join(",")}}`;
  } finally {
    stack.delete(value);
  }
}

/**
 * Serialize JSON-compatible values using RFC 8785 JCS ordering and ECMAScript
 * number/string serialization. Only plain records, dense arrays, and JSON
 * primitives are supported.
 *
 * @param {unknown} value
 * @returns {string}
 */
export function canonicalize(value) {
  return canonicalValue(value, new Set());
}

function strictParser(text) {
  let position = 0;
  let parsedNodes = 0;

  function fail() {
    throw new SyntaxError("canonical_json_parse_invalid");
  }

  function skipWhitespace() {
    while (position < text.length &&
           (text[position] === " " ||
            text[position] === "\n" ||
            text[position] === "\r" ||
            text[position] === "\t")) {
      position += 1;
    }
  }

  function parseString() {
    const start = position;
    if (text[position] !== '"') fail();
    position += 1;
    while (position < text.length) {
      const code = text.charCodeAt(position);
      if (code === 0x22) {
        position += 1;
        let value;
        try {
          value = JSON.parse(text.slice(start, position));
        } catch {
          fail();
        }
        assertUnicodeScalars(value);
        return value;
      }
      if (code < 0x20) fail();
      if (code === 0x5c) {
        position += 1;
        if (position >= text.length) fail();
        const escape = text[position];
        if (escape === "u") {
          const hex = text.slice(position + 1, position + 5);
          if (!/^[0-9a-fA-F]{4}$/.test(hex)) fail();
          position += 5;
          continue;
        }
        if (!'"\\/bfnrt'.includes(escape)) fail();
      }
      position += 1;
    }
    fail();
  }

  function parseNumber() {
    const matcher = /-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/y;
    matcher.lastIndex = position;
    const match = matcher.exec(text);
    if (!match) fail();
    position = matcher.lastIndex;
    const value = Number(match[0]);
    if (!Number.isFinite(value)) fail();
    return value;
  }

  function parseArray(depth) {
    if (depth > MAX_JSON_DEPTH) fail();
    position += 1;
    skipWhitespace();
    const value = [];
    if (text[position] === "]") {
      position += 1;
      return value;
    }
    while (true) {
      value.push(parseValue(depth + 1));
      skipWhitespace();
      if (text[position] === "]") {
        position += 1;
        return value;
      }
      if (text[position] !== ",") fail();
      position += 1;
      skipWhitespace();
    }
  }

  function parseObject(depth) {
    if (depth > MAX_JSON_DEPTH) fail();
    position += 1;
    skipWhitespace();
    const value = Object.create(null);
    const seen = new Set();
    if (text[position] === "}") {
      position += 1;
      return value;
    }
    while (true) {
      const key = parseString();
      if (seen.has(key)) fail();
      seen.add(key);
      skipWhitespace();
      if (text[position] !== ":") fail();
      position += 1;
      skipWhitespace();
      value[key] = parseValue(depth + 1);
      skipWhitespace();
      if (text[position] === "}") {
        position += 1;
        return value;
      }
      if (text[position] !== ",") fail();
      position += 1;
      skipWhitespace();
    }
  }

  function parseValue(depth = 0) {
    parsedNodes += 1;
    if (parsedNodes > MAX_JSON_NODES || depth > MAX_JSON_DEPTH) fail();
    skipWhitespace();
    const character = text[position];
    if (character === '"') return parseString();
    if (character === "{") return parseObject(depth);
    if (character === "[") return parseArray(depth);
    if (character === "-" || (character >= "0" && character <= "9")) {
      return parseNumber();
    }
    if (text.startsWith("true", position)) {
      position += 4;
      return true;
    }
    if (text.startsWith("false", position)) {
      position += 5;
      return false;
    }
    if (text.startsWith("null", position)) {
      position += 4;
      return null;
    }
    fail();
  }

  const result = parseValue();
  skipWhitespace();
  if (position !== text.length) fail();
  return result;
}

/**
 * Parse UTF-8 JSON while rejecting duplicate keys at every nesting level.
 *
 * @param {Uint8Array|string} input
 * @param {{requireCanonical?: boolean}} [options]
 * @returns {unknown}
 */
export function parseJsonStrict(input, { requireCanonical = false } = {}) {
  let text;
  let bytes;
  try {
    if (typeof input === "string") {
      text = input;
      bytes = new TextEncoder().encode(input);
    } else if (input instanceof Uint8Array) {
      bytes = input;
      text = utf8Decoder.decode(input);
    } else {
      throw new TypeError("canonical_json_input_invalid");
    }
  } catch {
    throw new SyntaxError("canonical_json_utf8_invalid");
  }
  if (bytes.byteLength > MAX_JSON_BYTES) {
    throw new SyntaxError("canonical_json_size_invalid");
  }
  const result = strictParser(text);
  if (requireCanonical) {
    const expected = new TextEncoder().encode(canonicalize(result));
    if (expected.byteLength !== bytes.byteLength ||
        expected.some((byte, index) => byte !== bytes[index])) {
      throw new SyntaxError("canonical_json_encoding_invalid");
    }
  }
  return result;
}
