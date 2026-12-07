// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { ONE_TIME_TOKEN_LENGTH } from "./token.mjs";

const TOKEN_PATTERN = new RegExp(`^[A-Za-z0-9_-]{${ONE_TIME_TOKEN_LENGTH}}$`);

/**
 * Read a 256-bit base64url token from an interactive TTY with terminal echo
 * disabled. The token is never written to the output stream.
 *
 * @param {{input?:object,output?:object}} [options]
 * @returns {Promise<string>}
 */
export function readAgentTokenNoEcho({
  input = process.stdin,
  output = process.stdout,
} = {}) {
  if (!input ||
      input.isTTY !== true ||
      typeof input.setRawMode !== "function" ||
      typeof input.on !== "function" ||
      typeof input.removeListener !== "function" ||
      !output ||
      output.isTTY !== true ||
      typeof output.write !== "function") {
    throw new TypeError("agent_prompt_tty_required");
  }

  return new Promise((resolve, reject) => {
    let value = "";
    let complete = false;
    const cleanup = () => {
      let restored = true;
      try {
        input.removeListener("data", onData);
        input.removeListener("error", onError);
      } catch {
        restored = false;
      }
      try {
        input.setRawMode(false);
      } catch {
        restored = false;
      }
      try {
        if (typeof input.pause === "function") input.pause();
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
    const finish = (error, token) => {
      if (complete) return;
      complete = true;
      const restored = cleanup();
      value = "";
      if (!restored) reject(new TypeError("agent_prompt_restore_failed"));
      else if (error) reject(error);
      else resolve(token);
    };
    const onError = () => finish(new TypeError("agent_prompt_input_failed"));
    const onData = (chunk) => {
      const text = Buffer.isBuffer(chunk) ? chunk.toString("utf8") : String(chunk);
      if (text.includes("\u0003") || text.includes("\u0004")) {
        finish(new TypeError("agent_prompt_cancelled"));
        return;
      }
      for (const character of text) {
        if (character === "\r" || character === "\n") {
          if (TOKEN_PATTERN.test(value)) finish(null, value);
          else finish(new TypeError("agent_prompt_token_invalid"));
          value = "";
          return;
        }
        if (character === "\u007f" || character === "\b") {
          value = value.slice(0, -1);
          continue;
        }
        if (!/^[A-Za-z0-9_-]$/.test(character) ||
            value.length >= ONE_TIME_TOKEN_LENGTH) {
          value = "";
          finish(new TypeError("agent_prompt_token_invalid"));
          return;
        }
        value += character;
      }
    };

    try {
      input.setRawMode(true);
      input.on("data", onData);
      input.on("error", onError);
      output.write("Enter one-time agent token (input hidden): ");
      if (typeof input.resume === "function") input.resume();
    } catch {
      finish(new TypeError("agent_prompt_unavailable"));
    }
  });
}
