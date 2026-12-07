// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { ONE_TIME_TOKEN_LENGTH } from "../token.mjs";

const TOKEN_CHAR = /^[A-Za-z0-9_-]$/;
const TOKEN_PATTERN = new RegExp(`^[A-Za-z0-9_-]{${ONE_TIME_TOKEN_LENGTH}}$`);
const CREDENTIAL_LABEL = /^[A-Za-z0-9_-]{1,32}$/;

function promptError(code) {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

function readHiddenValue({
  input,
  output,
  prompt,
  maxLength,
  validate,
  code,
}) {
  if (!input ||
      input.isTTY !== true ||
      typeof input.setRawMode !== "function" ||
      typeof input.on !== "function" ||
      typeof input.removeListener !== "function" ||
      !output ||
      output.isTTY !== true ||
      typeof output.write !== "function" ||
      !Number.isSafeInteger(maxLength) ||
      maxLength < 1 ||
      typeof validate !== "function") {
    return Promise.reject(promptError("agent_prompt_tty_required"));
  }
  return new Promise((resolve, reject) => {
    let value = "";
    let settled = false;
    const previousRaw = input.isRaw === true;
    const wasPaused = typeof input.isPaused === "function"
      ? input.isPaused()
      : true;
    const cleanup = () => {
      let restored = true;
      try {
        input.removeListener("data", onData);
        input.removeListener("error", onError);
        input.removeListener("end", onEof);
        input.removeListener("close", onEof);
      } catch {
        restored = false;
      }
      try {
        input.setRawMode(previousRaw);
      } catch {
        restored = false;
      }
      try {
        if (wasPaused) input.pause?.();
        else input.resume?.();
      } catch {
        restored = false;
      }
      try {
        output.write("\n");
      } catch {
        restored = false;
      }
      return restored;
    };
    const finish = (error, secret) => {
      if (settled) return;
      settled = true;
      const restored = cleanup();
      value = "";
      if (!restored) reject(promptError("agent_prompt_restore_failed"));
      else if (error) reject(error);
      else resolve(secret);
    };
    const onError = () => finish(promptError("agent_prompt_input_failed"));
    const onEof = () => finish(promptError("agent_prompt_eof"));
    const onData = (chunk) => {
      let text;
      try {
        text = Buffer.isBuffer(chunk)
          ? chunk.toString("utf8")
          : String(chunk);
      } catch {
        finish(promptError("agent_prompt_input_failed"));
        return;
      }
      if (text.includes("\u0003") || text.includes("\u0004")) {
        finish(promptError("agent_prompt_cancelled"));
        return;
      }
      for (const character of text) {
        if (character === "\r" || character === "\n") {
          if (validate(value)) finish(null, value);
          else finish(promptError(code));
          return;
        }
        if (character === "\u007f" || character === "\b") {
          value = Array.from(value).slice(0, -1).join("");
          continue;
        }
        if (character.charCodeAt(0) < 0x20 ||
            character.charCodeAt(0) === 0x7f ||
            Array.from(value).length >= maxLength) {
          finish(promptError(code));
          return;
        }
        value += character;
      }
    };
    try {
      input.setRawMode(true);
      input.on("data", onData);
      input.on("error", onError);
      input.on("end", onEof);
      input.on("close", onEof);
      output.write(prompt);
      input.resume?.();
    } catch {
      finish(promptError("agent_prompt_unavailable"));
    }
  });
}

export function readAgentTokenNoEcho({
  input = process.stdin,
  output = process.stdout,
} = {}) {
  return readHiddenValue({
    input,
    output,
    prompt: "Enter one-time agent token (input hidden): ",
    maxLength: ONE_TIME_TOKEN_LENGTH,
    validate: (value) => TOKEN_PATTERN.test(value),
    code: "agent_token_invalid",
  });
}

export function readPlayerCredentialNoEcho({
  input = process.stdin,
  output = process.stdout,
  credentialRef,
} = {}) {
  if (typeof credentialRef !== "string" ||
      !CREDENTIAL_LABEL.test(credentialRef)) {
    return Promise.reject(promptError("agent_credential_reference_invalid"));
  }
  return readHiddenValue({
    input,
    output,
    prompt: `Enter player credential ${credentialRef} (input hidden): `,
    maxLength: 256,
    validate: (value) =>
      value.length > 0 &&
      !/[\r\n\u0000]/.test(value),
    code: "agent_credential_invalid",
  });
}
