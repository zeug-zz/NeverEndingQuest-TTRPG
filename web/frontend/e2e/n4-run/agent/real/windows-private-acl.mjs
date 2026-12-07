// SPDX-FileCopyrightText: 2024 MoonlightByte
// SPDX-License-Identifier: Fair-Source-1.0

import { createHash } from "node:crypto";
import { execFile as nativeExecFile } from "node:child_process";
import {
  constants as fsConstants,
  lstatSync,
  realpathSync,
} from "node:fs";
import { win32 as path } from "node:path";
import { TextDecoder } from "node:util";
import { parseJsonStrict } from "../canonical-json.mjs";

export const WINDOWS_PRIVATE_ACL_SCRIPT = String.raw`$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$ErrorActionPreference = 'Stop'
function Emit($operation, $ok, $code, $value) {
  $quotedValue = ConvertTo-Json -InputObject ([string]$value) -Compress
  [Console]::Out.WriteLine('{"operation":"' + $operation + '","ok":' + ($(if ($ok) { 'true' } else { 'false' })) + ',"code":"' + $code + '","value":' + $quotedValue + '}')
}
function Fail($operation, $code) {
  Emit $operation $false $code ''
}
function IsLocalPath($candidate) {
  if ($candidate -isnot [string] -or $candidate.Length -eq 0) { return $false }
  if ($candidate -match '^(\\\\|//|\\\\[.?]\\|[A-Za-z]:[^\\])') { return $false }
  if ($candidate -notmatch '^[A-Za-z]:\\') { return $false }
  if ($candidate.Substring(2) -match '[\x00-\x1f<>:"|?*]') { return $false }
  if ($candidate.Length -gt 240) { return $false }
  foreach ($part in $candidate.Substring(3).Split('\')) {
    if ($part.Length -eq 0 -or $part.Length -gt 100 -or $part -eq '.' -or $part -eq '..') { return $false }
    if ($part.EndsWith('.') -or $part.EndsWith(' ')) { return $false }
    if ($part -match '^[^\.]+~[0-9]+(?:\.|$)') { return $false }
    if ($part -match '^(?i:OneDrive(?:\s|$))') { return $false }
    $stem = ($part -split '\.')[0]
    if ($stem -match '^(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]|CONIN\$|CONOUT\$) *$') { return $false }
  }
  return $true
}
function GetCurrentSid() {
  return [System.Security.Principal.WindowsIdentity]::GetCurrent().User
}
function IsUnderPath($root, $candidate) {
  $rootFull = [System.IO.Path]::GetFullPath($root).TrimEnd('\')
  $candidateFull = [System.IO.Path]::GetFullPath($candidate)
  return $candidateFull.Equals($rootFull, [System.StringComparison]::OrdinalIgnoreCase) -or
    $candidateFull.StartsWith(($rootFull + '\'), [System.StringComparison]::OrdinalIgnoreCase)
}
function IsDefaultLocalAppData($candidate) {
  if (-not (IsLocalPath $env:USERPROFILE)) { return $false }
  $expected = [System.IO.Path]::GetFullPath((Join-Path $env:USERPROFILE 'AppData\Local'))
  return $candidate.Equals($expected, [System.StringComparison]::OrdinalIgnoreCase)
}
function CheckPathChain($candidate, $includeLeaf) {
  if (-not (IsLocalPath $candidate)) { return $false }
  $full = [System.IO.Path]::GetFullPath($candidate)
  if (-not $full.Equals($candidate, [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
  $drive = New-Object System.IO.DriveInfo -ArgumentList $full.Substring(0, 3)
  if ($drive.DriveType -ne [System.IO.DriveType]::Fixed) { return $false }
  $profile = $env:USERPROFILE
  if (-not (IsLocalPath $profile)) { return $false }
  $oneDriveRoots = @((Join-Path $profile 'OneDrive'), (Join-Path $profile 'OneDrive - *'))
  foreach ($root in $oneDriveRoots) {
    if ($root.Contains('*')) {
      foreach ($match in [System.IO.Directory]::GetDirectories($profile, 'OneDrive - *')) {
        if (IsUnderPath $match $full) { return $false }
      }
    } else {
      if (IsUnderPath $root $full) { return $false }
    }
  }
  $current = $full.Substring(0, 3)
  $parts = $full.Substring(3).Split('\')
  $last = $parts.Length
  if (-not $includeLeaf) { $last -= 1 }
  for ($index = 0; $index -lt $last; $index += 1) {
    $current = Join-Path $current $parts[$index]
    if (-not [System.IO.File]::Exists($current) -and -not [System.IO.Directory]::Exists($current)) { return $false }
    $item = Get-Item -LiteralPath $current -Force
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { return $false }
    $resolved = [System.IO.Path]::GetFullPath($item.FullName)
    if (-not $resolved.Equals($current, [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
  }
  return $true
}
function GetRules($candidate) {
  $acl = Get-Acl -LiteralPath $candidate
  $sid = GetCurrentSid()
  $rules = @($acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]))
  return @{ Acl = $acl; Sid = $sid; Rules = $rules }
}
function CheckParentAcl($candidate) {
  $state = GetRules $candidate
  $sid = [string]$state.Sid.Value
  $allowed = @($sid, 'S-1-5-18', 'S-1-5-32-544')
  $currentPresent = $false
  foreach ($rule in $state.Rules) {
    $ruleSid = [string]$rule.IdentityReference.Value
    if ($allowed -notcontains $ruleSid -or $rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow) { return $false }
    if ($ruleSid -eq $sid) { $currentPresent = $true }
  }
  return $currentPresent
}
function VerifyTarget($candidate, $directory) {
  if (-not (CheckPathChain $candidate $true)) { return $false }
  $state = GetRules $candidate
  $acl = $state.Acl
  $sid = [string]$state.Sid.Value
  $ownerSid = $acl.GetOwner([System.Security.Principal.SecurityIdentifier])
  if (-not $acl.AreAccessRulesProtected -or
      [string]$ownerSid.Value -ne $sid -or
      $state.Rules.Count -ne 1) { return $false }
  $rule = $state.Rules[0]
  if ([string]$rule.IdentityReference.Value -ne $sid -or
      $rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow -or
      $rule.FileSystemRights -ne [System.Security.AccessControl.FileSystemRights]::FullControl -or
      $rule.IsInherited) { return $false }
  if ($directory) {
    $required = [System.Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [System.Security.AccessControl.InheritanceFlags]::ObjectInherit
    if ($rule.InheritanceFlags -ne $required -or
        $rule.PropagationFlags -ne [System.Security.AccessControl.PropagationFlags]::None) { return $false }
  } elseif ($rule.InheritanceFlags -ne [System.Security.AccessControl.InheritanceFlags]::None -or
      $rule.PropagationFlags -ne [System.Security.AccessControl.PropagationFlags]::None) {
    return $false
  }
  return $true
}
function ProtectTarget($candidate, $directory) {
  if (-not (CheckPathChain $candidate $true)) { return $false }
  $state = GetRules $candidate
  $acl = $state.Acl
  $acl.SetAccessRuleProtection($true, $false)
  foreach ($rule in @($acl.Access)) { [void]$acl.RemoveAccessRuleSpecific($rule) }
  $acl.SetOwner($state.Sid)
  if ($directory) {
    $inheritance = [System.Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [System.Security.AccessControl.InheritanceFlags]::ObjectInherit
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new($state.Sid, [System.Security.AccessControl.FileSystemRights]::FullControl, $inheritance, [System.Security.AccessControl.PropagationFlags]::None, [System.Security.AccessControl.AccessControlType]::Allow)
  } else {
    $rule = [System.Security.AccessControl.FileSystemAccessRule]::new($state.Sid, [System.Security.AccessControl.FileSystemRights]::FullControl, [System.Security.AccessControl.AccessControlType]::Allow)
  }
  $acl.SetAccessRule($rule)
  Set-Acl -LiteralPath $candidate -AclObject $acl
  return (VerifyTarget $candidate $directory)
}
try {
  $requestText = [Console]::In.ReadToEnd()
  $request = ConvertFrom-Json -InputObject $requestText -ErrorAction Stop
  $keys = @($request.PSObject.Properties | ForEach-Object { $_.Name } | Sort-Object)
  if ($keys.Count -ne 2 -or $keys[0] -ne 'operation' -or $keys[1] -ne 'path') { throw 'input' }
  $operation = [string]$request.operation
  $candidate = [string]$request.path
  $allowedOperations = @('resolve-local-app-data','check-parent','protect-directory','verify-directory','protect-file','verify-file','verify-tree','self-check')
  if ($allowedOperations -notcontains $operation) { throw 'input' }
  $expectedSystemDirectory = [System.IO.Path]::GetFullPath((Join-Path $env:SystemRoot 'System32'))
  if (-not [System.Environment]::SystemDirectory.Equals(
      $expectedSystemDirectory,
      [System.StringComparison]::OrdinalIgnoreCase)) {
    Fail $operation 'path_unsafe'
    exit 0
  }
  if ($operation -eq 'resolve-local-app-data') {
    $local = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
    if (-not (IsLocalPath $local) -or
        -not (IsDefaultLocalAppData $local) -or
        -not (CheckPathChain $local $true)) { Fail $operation 'path_unsafe'; exit 0 }
    Emit $operation $true 'ok' $local
    exit 0
  }
  if (-not (IsLocalPath $candidate)) { Fail $operation 'path_unsafe'; exit 0 }
  if ($operation -eq 'check-parent') {
    if (-not (CheckPathChain $candidate $true) -or -not (CheckParentAcl $candidate)) { Fail $operation 'parent_unsafe'; exit 0 }
    Emit $operation $true 'ok' ''
    exit 0
  }
  if ($operation -eq 'protect-directory' -or $operation -eq 'protect-file') {
    $isDirectory = $operation -eq 'protect-directory'
    if (-not (ProtectTarget $candidate $isDirectory)) { Fail $operation 'verification_failed'; exit 0 }
    Emit $operation $true 'ok' ''
    exit 0
  }
  if ($operation -eq 'verify-directory' -or $operation -eq 'verify-file') {
    $isDirectory = $operation -eq 'verify-directory'
    if (-not (VerifyTarget $candidate $isDirectory)) { Fail $operation 'verification_failed'; exit 0 }
    Emit $operation $true 'ok' ''
    exit 0
  }
  if ($operation -eq 'verify-tree') {
    if (-not (CheckPathChain $candidate $true)) { Fail $operation 'path_unsafe'; exit 0 }
    $pending = New-Object System.Collections.Queue
    $pending.Enqueue($candidate)
    while ($pending.Count -gt 0) {
      $itemPath = [string]$pending.Dequeue()
      $item = Get-Item -LiteralPath $itemPath -Force
      if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { Fail $operation 'verification_failed'; exit 0 }
      if ($item.PSIsContainer) {
        foreach ($child in [System.IO.Directory]::GetFileSystemEntries($itemPath)) { $pending.Enqueue($child) }
      } elseif (-not $item.Exists) {
        Fail $operation 'verification_failed'
        exit 0
      }
      if ($itemPath -ne $candidate) {
        $state = GetRules $itemPath
        $sid = [string]$state.Sid.Value
        $acl = $state.Acl
        $inheritance = [System.Security.AccessControl.InheritanceFlags]::None
        if ($item.PSIsContainer) {
          $inheritance = [System.Security.AccessControl.InheritanceFlags]::ContainerInherit -bor [System.Security.AccessControl.InheritanceFlags]::ObjectInherit
        }
        if ($state.Rules.Count -ne 1 -or
            $acl.AreAccessRulesProtected -or
            [string]$acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value -ne $sid -or
            -not $state.Rules[0].IsInherited -or
            $state.Rules[0].InheritanceFlags -ne $inheritance -or
            $state.Rules[0].PropagationFlags -ne [System.Security.AccessControl.PropagationFlags]::None) { Fail $operation 'verification_failed'; exit 0 }
        foreach ($rule in $state.Rules) {
          if ([string]$rule.IdentityReference.Value -ne $sid -or $rule.AccessControlType -ne [System.Security.AccessControl.AccessControlType]::Allow -or $rule.FileSystemRights -ne [System.Security.AccessControl.FileSystemRights]::FullControl) { Fail $operation 'verification_failed'; exit 0 }
        }
      }
    }
    if (-not (VerifyTarget $candidate $true)) { Fail $operation 'verification_failed'; exit 0 }
    Emit $operation $true 'ok' ''
    exit 0
  }
  if ($operation -eq 'self-check') {
    $local = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
    if (-not (IsLocalPath $local) -or
        -not (IsDefaultLocalAppData $local) -or
        -not (CheckPathChain $local $true) -or
        -not (CheckParentAcl $local)) { Fail $operation 'parent_unsafe'; exit 0 }
    $name = '.n4-private-check-' + [Guid]::NewGuid().ToString('N')
    $directory = Join-Path $local $name
    [System.IO.Directory]::CreateDirectory($directory) | Out-Null
    if (-not (ProtectTarget $directory $true)) { Fail $operation 'verification_failed'; exit 0 }
    $marker = Join-Path $directory 'marker'
    $stream = [System.IO.File]::Open($marker, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
    $stream.Dispose()
    if (-not (ProtectTarget $marker $false)) { Fail $operation 'verification_failed'; exit 0 }
    if (-not (VerifyTarget $marker $false) -or -not (VerifyTarget $directory $true)) { Fail $operation 'verification_failed'; exit 0 }
    $bytes = [System.Text.Encoding]::ASCII.GetBytes([Guid]::NewGuid().ToString('N'))
    [System.IO.File]::WriteAllBytes($marker, $bytes)
    if (-not (VerifyTarget $marker $false) -or -not (VerifyTarget $directory $true)) { Fail $operation 'verification_failed'; exit 0 }
    $digest = [System.BitConverter]::ToString(([System.Security.Cryptography.SHA256]::Create()).ComputeHash($bytes)).Replace('-', '').ToLowerInvariant()
    [System.IO.File]::Delete($marker)
    [System.IO.Directory]::Delete($directory)
    Emit $operation $true 'ok' $digest
    exit 0
  }
  throw 'input'
} catch {
  Emit 'unknown' $false 'verification_failed' ''
  exit 0
}`.replace(/^[ \t]+/gm, "");

export const WINDOWS_PRIVATE_ACL_SCRIPT_SHA256 =
  "959acc64d1ec985d2fc1722ca0885c3a3892f1497e5ba5bf851c1dba59980c0e";

const SCRIPT_DIGEST_ACTUAL = createHash("sha256")
  .update(WINDOWS_PRIVATE_ACL_SCRIPT, "utf8")
  .digest("hex");
const SCRIPT_ARGUMENT = Buffer.from(WINDOWS_PRIVATE_ACL_SCRIPT, "utf16le")
  .toString("base64");
const MAX_OUTPUT_BYTES = 8 * 1024;
const PROCESS_TIMEOUT_MS = 5_000;
const OPERATIONS = new Set([
  "resolve-local-app-data",
  "check-parent",
  "protect-directory",
  "verify-directory",
  "protect-file",
  "verify-file",
  "verify-tree",
  "self-check",
]);
const OUTPUT_CODES = new Set([
  "ok",
  "parent_unsafe",
  "path_unsafe",
  "verification_failed",
]);
const WINDOWS_ERROR_CODES = new Set([
  "windows_private_acl_executable_unavailable",
  "windows_private_acl_process_failed",
  "windows_private_acl_timeout",
  "windows_private_acl_output_invalid",
  "windows_private_acl_parent_unsafe",
  "windows_private_acl_path_unsafe",
  "windows_private_acl_verification_failed",
  "windows_private_ledger_unavailable",
  "windows_private_bundle_unavailable",
]);
const RESERVED_COMPONENT = /^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]|CONIN\$|CONOUT\$)(?: *\.| *$)/i;
const SHORT_NAME = /~[0-9]+(?:\.|$)/;

function aclError(code) {
  const error = new TypeError(code);
  error.code = code;
  return error;
}

function isAbsoluteLocalWindowsPath(value) {
  if (typeof value !== "string" || value.length < 3 || value.length > 240) {
    return false;
  }
  if (!/^[A-Za-z]:\\/.test(value) ||
      /[\x00-\x1f<>:"|?*]/.test(value.slice(2)) ||
      /[. ]\\/.test(value) ||
      /[. ]$/.test(value)) {
    return false;
  }
  const components = value.slice(3).split("\\");
  for (const component of components) {
    const stem = component.split(".")[0];
    if (component.length === 0 ||
        component === "." ||
        component === ".." ||
        component.length > 100 ||
        RESERVED_COMPONENT.test(stem) ||
        /^onedrive(?:\s|$)/i.test(component) ||
        SHORT_NAME.test(component)) {
      return false;
    }
  }
  return true;
}

function canonicalPath(value) {
  if (!isAbsoluteLocalWindowsPath(value)) {
    throw aclError("windows_private_acl_path_unsafe");
  }
  const normalized = path.normalize(value);
  if (normalized.toLowerCase() !== value.toLowerCase()) {
    throw aclError("windows_private_acl_path_unsafe");
  }
  return normalized;
}

function assertNoReparseChain(value, fsModule) {
  if (typeof fsModule.realpathSync !== "function") {
    throw aclError("windows_private_acl_path_unsafe");
  }
  const canonical = canonicalPath(value);
  const root = path.parse(canonical).root;
  const relative = path.relative(root, canonical);
  const parts = relative.split(path.sep).filter(Boolean);
  let current = root;
  for (let index = 0; index < parts.length; index += 1) {
    current = path.join(current, parts[index]);
    let stat;
    try {
      stat = fsModule.lstatSync(current);
    } catch {
      throw aclError("windows_private_acl_path_unsafe");
    }
    const last = index === parts.length - 1;
    if (stat.isSymbolicLink?.() !== false ||
        !Number.isInteger(stat.attributes) ||
        (stat.attributes & 0x400) !== 0 ||
        (last ? !(stat.isFile?.() || stat.isDirectory?.()) : !stat.isDirectory?.())) {
      throw aclError("windows_private_acl_path_unsafe");
    }
    let realPath;
    try {
      const resolveRealPath = fsModule.realpathSync.native ??
        fsModule.realpathSync;
      realPath = resolveRealPath(current);
    } catch {
      throw aclError("windows_private_acl_path_unsafe");
    }
    if (typeof realPath !== "string") {
      throw aclError("windows_private_acl_path_unsafe");
    }
    const normalizedRealPath = realPath.replace(/^\\\\\?\\/, "");
    if (path.normalize(normalizedRealPath).toLowerCase() !== current.toLowerCase()) {
      throw aclError("windows_private_acl_path_unsafe");
    }
  }
  return canonical;
}

function validatedEnvironment(env, fsModule) {
  if (env === null || typeof env !== "object") {
    throw aclError("windows_private_acl_executable_unavailable");
  }
  const systemRoot = env.SystemRoot;
  const windir = env.windir;
  if (!isAbsoluteLocalWindowsPath(systemRoot) ||
      !isAbsoluteLocalWindowsPath(windir) ||
      systemRoot.toLowerCase() !== windir.toLowerCase()) {
    throw aclError("windows_private_acl_executable_unavailable");
  }
  try {
    assertNoReparseChain(systemRoot, fsModule);
  } catch {
    throw aclError("windows_private_acl_executable_unavailable");
  }
  const systemDrive = env.SystemDrive;
  if (typeof systemDrive !== "string" ||
      !/^[A-Za-z]:$/.test(systemDrive) ||
      systemDrive.toLowerCase() !== systemRoot.slice(0, 2).toLowerCase()) {
    throw aclError("windows_private_acl_executable_unavailable");
  }
  const childEnv = {
    SystemRoot: systemRoot,
    windir,
    SystemDrive: systemDrive,
  };
  for (const name of ["TEMP", "TMP", "USERPROFILE"]) {
    const value = env[name];
    if (!isAbsoluteLocalWindowsPath(value)) {
      throw aclError("windows_private_acl_executable_unavailable");
    }
    try {
      assertNoReparseChain(value, fsModule);
    } catch {
      throw aclError("windows_private_acl_executable_unavailable");
    }
    childEnv[name] = value;
  }
  return Object.freeze(childEnv);
}

function executablePath(env, fsModule) {
  const childEnv = validatedEnvironment(env, fsModule);
  const expected = path.join(
    childEnv.SystemRoot,
    "System32",
    "WindowsPowerShell",
    "v1.0",
    "powershell.exe",
  );
  try {
    const checked = assertNoReparseChain(expected, fsModule);
    const stat = fsModule.lstatSync(checked);
    if (!stat.isFile?.() ||
        stat.isSymbolicLink?.() !== false ||
        !Number.isInteger(stat.attributes) ||
        (stat.attributes & 0x400) !== 0) {
      throw new Error("not-regular");
    }
  } catch {
    throw aclError("windows_private_acl_executable_unavailable");
  }
  return { executable: expected, env: childEnv };
}

function parseOutput(operation, stdout, stderr) {
  if (!Buffer.isBuffer(stdout) ||
      !Buffer.isBuffer(stderr) ||
      stdout.length === 0 ||
      stdout.length > MAX_OUTPUT_BYTES ||
      stderr.length !== 0 ||
      stdout[0] === 0xef) {
    throw aclError("windows_private_acl_output_invalid");
  }
  let text;
  try {
    text = new TextDecoder("utf-8", { fatal: true }).decode(stdout);
  } catch {
    throw aclError("windows_private_acl_output_invalid");
  }
  if (!text.endsWith("\n") ||
      text.slice(0, -1).includes("\n") ||
      text.includes("\r")) {
    throw aclError("windows_private_acl_output_invalid");
  }
  let value;
  try {
    value = parseJsonStrict(Buffer.from(text.slice(0, -1), "utf8"));
  } catch {
    throw aclError("windows_private_acl_output_invalid");
  }
  const keys = value && typeof value === "object" && !Array.isArray(value)
    ? Reflect.ownKeys(value)
    : [];
  if (keys.length !== 4 ||
      !["operation", "ok", "code", "value"].every((key) => keys.includes(key)) ||
      value.operation !== operation ||
      typeof value.ok !== "boolean" ||
      typeof value.code !== "string" ||
      !OUTPUT_CODES.has(value.code) ||
      typeof value.value !== "string") {
    throw aclError("windows_private_acl_output_invalid");
  }
  if (!value.ok || value.code !== "ok") {
    if (value.value !== "") {
      throw aclError("windows_private_acl_output_invalid");
    }
    const code = value.code === "parent_unsafe"
      ? "windows_private_acl_parent_unsafe"
      : value.code === "path_unsafe"
        ? "windows_private_acl_path_unsafe"
        : "windows_private_acl_verification_failed";
    throw aclError(code);
  }
  if ((operation === "self-check" && !/^[a-f0-9]{64}$/.test(value.value)) ||
      (operation !== "self-check" &&
       operation !== "resolve-local-app-data" &&
       value.value !== "")) {
    throw aclError("windows_private_acl_output_invalid");
  }
  return value.value;
}

function runExecFile(execFile, executable, operation, candidate, env) {
  return new Promise((resolve, reject) => {
    let finished = false;
    let child;
    const finish = (error, stdout, stderr) => {
      if (finished) return;
      finished = true;
      if (error) {
        const code = error.code === "ETIMEDOUT" || error.killed === true
          ? "windows_private_acl_timeout"
          : error.code === "ERR_CHILD_PROCESS_STDIO_MAXBUFFER"
            ? "windows_private_acl_output_invalid"
            : "windows_private_acl_process_failed";
        reject(aclError(code));
        return;
      }
      try {
        resolve(parseOutput(operation, stdout, stderr));
      } catch (parseError) {
        reject(WINDOWS_ERROR_CODES.has(parseError?.code)
          ? parseError
          : aclError("windows_private_acl_output_invalid"));
      }
    };
    try {
      child = execFile(
        executable,
        [
          "-NoLogo",
          "-NoProfile",
          "-NonInteractive",
          "-ExecutionPolicy",
          "Bypass",
          "-EncodedCommand",
          SCRIPT_ARGUMENT,
        ],
        {
          shell: false,
          env,
          cwd: env.SystemRoot,
          windowsHide: true,
          timeout: PROCESS_TIMEOUT_MS,
          maxBuffer: MAX_OUTPUT_BYTES,
          encoding: "buffer",
        },
        finish,
      );
      if (child?.stdin === null || typeof child?.stdin?.end !== "function") {
        throw new Error("stdin-unavailable");
      }
      child.stdin.on?.("error", () => {
        if (!finished) {
          try {
            child.kill?.();
          } catch {
            // The bounded process result maps to one closed code.
          }
        }
      });
      child.stdin.end(JSON.stringify({ operation, path: candidate }));
    } catch {
      try {
        child?.kill?.();
      } catch {
        // The bounded process result maps to one closed code.
      }
      finish(aclError("windows_private_acl_process_failed"), Buffer.alloc(0), Buffer.alloc(0));
    }
  });
}

export function createWindowsPrivateAclAdapter({
  env = process.env,
  platform = process.platform,
  fsModule = { lstatSync, realpathSync },
  execFile = nativeExecFile,
} = {}) {
  if (platform !== "win32" ||
      typeof fsModule?.lstatSync !== "function" ||
      typeof fsModule?.realpathSync !== "function" ||
      typeof execFile !== "function" ||
      SCRIPT_DIGEST_ACTUAL !== WINDOWS_PRIVATE_ACL_SCRIPT_SHA256) {
    throw aclError("windows_private_ledger_unavailable");
  }
  const { executable, env: childEnv } = executablePath(env, fsModule);
  const invoke = async (operation, candidate = "") => {
    if (!OPERATIONS.has(operation) ||
        typeof candidate !== "string" ||
        (operation !== "resolve-local-app-data" &&
         operation !== "self-check" &&
         !isAbsoluteLocalWindowsPath(candidate)) ||
        ((operation === "resolve-local-app-data" || operation === "self-check") &&
         candidate !== "")) {
      throw aclError("windows_private_acl_path_unsafe");
    }
    if (operation !== "resolve-local-app-data" && operation !== "self-check") {
      try {
        assertNoReparseChain(candidate, fsModule);
      } catch {
        throw aclError("windows_private_acl_path_unsafe");
      }
    }
    return runExecFile(execFile, executable, operation, candidate, childEnv);
  };
  const assertOutput = async (operation, candidate) => {
    try {
      return await invoke(operation, candidate);
    } catch (error) {
      throw WINDOWS_ERROR_CODES.has(error?.code)
        ? error
        : aclError("windows_private_acl_process_failed");
    }
  };
  return Object.freeze({
    async resolveLocalAppData() {
      const resolved = await assertOutput("resolve-local-app-data", "");
      const localAppData = env.LOCALAPPDATA;
      if (!isAbsoluteLocalWindowsPath(localAppData) ||
          canonicalPath(localAppData).toLowerCase() !== canonicalPath(resolved).toLowerCase()) {
        throw aclError("windows_private_ledger_unavailable");
      }
      try {
        assertNoReparseChain(resolved, fsModule);
      } catch {
        throw aclError("windows_private_ledger_unavailable");
      }
      return canonicalPath(resolved);
    },
    async checkParent(candidate) {
      await assertOutput("check-parent", canonicalPath(candidate));
      return true;
    },
    async protectDirectory(candidate) {
      await assertOutput("protect-directory", canonicalPath(candidate));
      return true;
    },
    async verifyDirectory(candidate) {
      await assertOutput("verify-directory", canonicalPath(candidate));
      return true;
    },
    async protectFile(candidate) {
      await assertOutput("protect-file", canonicalPath(candidate));
      return true;
    },
    async verifyFile(candidate) {
      await assertOutput("verify-file", canonicalPath(candidate));
      return true;
    },
    async verifyTree(candidate) {
      await assertOutput("verify-tree", canonicalPath(candidate));
      return true;
    },
    async selfCheck() {
      const digest = await assertOutput("self-check", "");
      if (!/^[a-f0-9]{64}$/.test(digest)) {
        throw aclError("windows_private_acl_output_invalid");
      }
      return Object.freeze({ resultSha256: digest });
    },
  });
}

export function validateWindowsPrivatePath(candidate) {
  return canonicalPath(candidate);
}

export const WINDOWS_PRIVATE_ACL_PROCESS_POLICY = Object.freeze({
  timeoutMs: PROCESS_TIMEOUT_MS,
  maxOutputBytes: MAX_OUTPUT_BYTES,
  shell: false,
  argv: Object.freeze([
    "-NoLogo",
    "-NoProfile",
    "-NonInteractive",
    "-ExecutionPolicy",
    "Bypass",
    "-EncodedCommand",
  ]),
});

export const WINDOWS_PRIVATE_ACL_ERROR_CODES = Object.freeze([
  ...WINDOWS_ERROR_CODES,
]);
