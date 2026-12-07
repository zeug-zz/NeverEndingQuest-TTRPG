// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { spawnSync } from "node:child_process";
import { dirname, isAbsolute, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const REPOSITORY_ROOT = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../../../",
);
const SAFE_REASON = /^[a-z][a-z0-9_]{0,63}$/;
const VERDICTS = new Set([
  "READY_FOR_PRIMARY_REVIEW",
  "FAIL",
  "BLOCKED",
]);

function pythonPath() {
  const value = process.env.N4_GATE_TEST_PYTHON;
  if (typeof value !== "string" || !isAbsolute(value)) {
    return null;
  }
  return value;
}

/**
 * Invoke the existing N4 client-bundle CLI with a fixed module and argv only.
 *
 * @param {string[]} argumentsList
 * @returns {{status:string,reasons:string[],exitCode:number|null}}
 */
export function runClientBundleCli(argumentsList) {
  if (!Array.isArray(argumentsList) ||
      argumentsList.some((argument) =>
        typeof argument !== "string" || argument.includes("\0")
      )) {
    return {
      status: "BLOCKED",
      reasons: ["bundle_cli_arguments_invalid"],
      exitCode: null,
    };
  }

  const executable = pythonPath();
  if (executable === null) {
    return {
      status: "BLOCKED",
      reasons: ["bundle_python_unavailable"],
      exitCode: null,
    };
  }

  const environment = {
    PATH: process.env.PATH ?? "",
    PYTHONPATH: REPOSITORY_ROOT,
    PYTHONDONTWRITEBYTECODE: "1",
  };
  for (const name of ["HOME", "TMPDIR"]) {
    if (process.env[name] !== undefined) environment[name] = process.env[name];
  }

  let result;
  try {
    result = spawnSync(
      executable,
      ["-m", "scripts.n4_gate.client_bundle", ...argumentsList],
      {
        cwd: REPOSITORY_ROOT,
        env: environment,
        encoding: "utf8",
        timeout: 30_000,
        maxBuffer: 32_768,
      },
    );
  } catch {
    return {
      status: "BLOCKED",
      reasons: ["bundle_python_unavailable"],
      exitCode: null,
    };
  }

  if (result.error || result.signal !== null || result.status === null) {
    return {
      status: "BLOCKED",
      reasons: ["bundle_python_unavailable"],
      exitCode: result.status,
    };
  }

  const lines = result.stdout.trim().split(/\r?\n/);
  const status = lines.shift();
  if (!VERDICTS.has(status) ||
      lines.some((reason) => !SAFE_REASON.test(reason)) ||
      result.stderr.trim() !== "") {
    return {
      status: "BLOCKED",
      reasons: ["bundle_cli_output_invalid"],
      exitCode: result.status,
    };
  }

  return {
    status,
    reasons: lines,
    exitCode: result.status,
  };
}

/**
 * Seal a newly written remote-client bundle using the existing N3 checksum
 * helper exposed by the N4 client-bundle command.
 *
 * @param {string} bundleDirectory
 * @returns {{status:string,reasons:string[],exitCode:number|null}}
 */
export function sealClientBundle(bundleDirectory) {
  if (typeof bundleDirectory !== "string" || bundleDirectory.length === 0) {
    return {
      status: "BLOCKED",
      reasons: ["bundle_path_invalid"],
      exitCode: null,
    };
  }
  return runClientBundleCli([
    "seal",
    resolve(bundleDirectory),
  ]);
}
