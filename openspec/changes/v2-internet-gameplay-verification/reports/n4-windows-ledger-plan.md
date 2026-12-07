# N4 Windows Private Ledger Plan

Status: planning only. Submit this plan to the Overseer before implementation.

## Executive summary

Recommend Option C: a small pinned Windows PowerShell script using
`Get-Acl`/`Set-Acl`, invoked through one fixed-argv, no-shell boundary in
`agent/real/windows-private-acl.mjs`. SID-based ACL verification is stronger
than localized `icacls` output and adds no package dependency. It does violate
task 7.7's literal "no shell-out"; do not build until the Overseer approves
that narrow exception and updates the wording. Otherwise stay fail-closed.
WSL2 is only a fallback if explicitly accepted as a Windows client lane.

## 1. Current state and exact privacy requirement

Current code fails closed on `win32` with `windows_private_ledger_unavailable`.
Unix uses mode-0700/0600 storage, exclusive/no-follow creation, owner/mode
checks, fsync, and rename for the ledger; the bundle writer also creates
private directories/files. Windows `fs.mode` does not prove DACL privacy.
D14 places the Node agent on the external operator device but does not launch
a browser; the protocol still requires Windows Chrome/Edge device and network
evidence for those lanes.

### Required final ACL

Apply the same final policy to:

1. The replay-ledger directory and each replay-ledger file.
2. The returned-bundle root directory. Its descendant directories and files
   must inherit only from this protected root and must remain private.

For each protected object:

- The owner SID is the current interactive user's SID.
- The DACL is protected from parent inheritance.
- The only allowed ACE is current-user SID with Full Control. Directory ACE
  inheritance flags may propagate that same SID to descendants.
- No explicit or inherited ACE for Everyone, Users, Authenticated Users, any
  other user/group, SYSTEM, or BUILTIN\Administrators is allowed in the final
  DACL. Unknown or unresolvable SIDs fail closed.
- Rationale for excluding SYSTEM and Administrators: these objects contain
  operator-local replay state and redacted return evidence, not OS service
  data. Privileged principals are not required for normal agent operation.
  This does not claim to defeat an administrator or SYSTEM: their privileges
  can take ownership, use backup privileges, or otherwise bypass a DACL.
- Before creation, the parent must be local and must not grant access to
  untrusted/broad principals. A pre-existing parent may contain only the
  current SID plus SYSTEM and Administrators; those are trusted privileged
  principals during the create-then-protect interval. If a policy requires
  zero access by those principals even during creation, this plan is
  insufficient; use an atomic native API helper or stay fail-closed.

The ledger stores only a token digest and consumption time, never the token;
that data remains sensitive because replay prevention depends on its privacy.
Bundle output is redacted but remains private operator evidence.

### Threat coverage and limits

| Threat or path class | Required behavior |
| --- | --- |
| Other local users | Prevent read, create, replace, or traversal through a broad DACL; reject broad parent ACLs before creating anything. |
| Symlinks, junctions, mount points, and other reparse points | Reject them in every existing path component and at the target. Use Node `lstat`/`realpath` as preliminary checks and Windows `FILE_ATTRIBUTE_REPARSE_POINT` inspection in the helper as authoritative. Recheck after creation and before writes. |
| Create/ACL-set TOCTOU | Check the parent before creation. Create only beneath a parent that excludes unprivileged other users; immediately set/protect and verify the new DACL before writing any bytes. The ledger's pending marker is not exempt. If verification fails, do not read, write, rename, or reuse the object. |
| Network drives and UNC paths | Reject UNC/device paths, mapped/network volumes, and any volume that cannot be proven local and ACL-capable. |
| OneDrive-redirected or cloud-backed profile paths | Resolve the OS LocalApplicationData known folder, reject known OneDrive roots and any redirected/reparse ancestor, and fail closed if local unredirected storage cannot be established. Do not trust only the `LOCALAPPDATA` environment string. |
| 8.3 short names | Reject short-name components (including `~<digits>`) and require canonical real-path comparison to match the requested path case-insensitively. |
| Case-insensitivity | Normalize separators and compare canonical paths with ordinal case-insensitive rules. Reject case-fold collisions in generated bundle paths. Never treat two names differing only by case as distinct. |
| Alternate data streams | Permit only the drive-letter colon in an absolute path; reject every colon in later components. Do not open or emit named streams. |
| Trailing dots/spaces and reserved device names | Reject any component ending in dot/space and Windows reserved names (including CON, PRN, AUX, NUL, COM1-COM9, LPT1-LPT9, CONIN$, and CONOUT$), case-insensitively and before extension handling. |
| Long paths | Reject `\\?\` and other device prefixes. Cap the normalized absolute path at 240 UTF-16 code units and each component at the implementation's conservative bound; do not depend on system long-path policy. |
| Same-user malware or another process running as the same user | Out of scope. Such a process can read the token from memory, change the user's ACLs, race same-user file operations, or alter the agent package before launch. |
| SYSTEM, administrators, kernel compromise, physical access, backups, pagefile, or forensic recovery | Out of scope. ACLs are access control, not encryption or protection from privileged recovery. |

## 2. Options

| Option | Security and feasibility | Non-Windows testability | Supply-chain and reviewability | Assessment |
| --- | --- | --- | --- | --- |
| A. Node standard library only; rely on profile ACL and verify it | Not sufficient. Node `fs.open` mode on Windows only controls write permission; Node has no built-in SID/DACL read/write API. `stat.mode`, `uid`, `O_NOFOLLOW`, and `chmod` cannot prove the required Windows DACL. Inherited ACLs may be broader than intended. | Easy to fake, but tests cannot prove real ACL behavior and there is no production verifier to test. | No new executable, but an unverified security assumption is not reviewable evidence. | Reject as standalone implementation. |
| B. Fixed-argv `icacls.exe` | Can set inheritance and grants by SID, but command output is human-oriented/localized. `/verify` checks canonical ACL structure, not the exact owner and ACE policy. Strictly parsing display output for owner, inherited ACEs, and every SID is brittle. | Output parser can be tested with fixtures, but fixtures cannot prove output compatibility across Windows locales/releases. | Uses an OS binary, no package dependency or script, but an output-format contract is weak. | Reject as preferred verifier. Missing `icacls.exe` must fail closed; never fall back to a shell or alternate executable. |
| C. Fixed-argv `powershell.exe` with pinned `Get-Acl`/`Set-Acl` script | Can operate on SID objects, owner, ACE type/mask, inheritance flags, and protected-DACL state. Script emits a strict machine-readable result. Parent validation plus immediate protect-and-verify prevents unprivileged users from exploiting the create/set window. Still does not defeat same-user or privileged races. | Strong fake-runner and parser tests; Windows semantics still require one live Windows self-check. | Adds a reviewed, per-file-digest-pinned `.ps1` plus one OS-provided executable; no dependency install. Script and process boundary are reviewable, but the process exception is new. | Recommend, conditional on explicit Overseer approval of the child-process exception. |
| D. Prebuilt signed native helper/addon | A native Win32 implementation could create objects with a restrictive security descriptor atomically and inspect reparse points/handles more directly. | Hard to exercise on macOS/Linux; fake adapter tests do not validate binary behavior. | Adds binary provenance, code-signing, build/reproducibility, architecture, Node ABI, and release/update questions; contrary to the current stdlib-only agent contract. | Reject unless atomic creation is a hard requirement that C cannot meet and the Overseer authorizes a separate native supply-chain review. |
| E. Keep Windows fail-closed; run agent with Linux Node in WSL2 | Preserves the no-child-process boundary and Unix file checks when the agent and ledger are on WSL's Linux filesystem, not `/mnt/c`. It does not make the Node process a native Windows process. | Existing Unix tests remain useful; WSL behavior still needs an operator check. | No ACL helper or new executable trust, but splits runtime identity from browser/device identity. | Not a compliant substitute without an Overseer ruling. Same-device WSL2 plus a manually operated Windows browser might preserve the Windows device/browser lane, but a separate Linux/macOS device does not establish Windows Chrome/Edge coverage. Capture both WSL runtime and Windows browser/network identity if considered. |

The design requires an operator-run agent on the assigned device/lane but does
not explicitly require `process.platform === "win32"`. The protocol names
Windows device/browser lanes and requires Windows-specific proxy, route,
hosts-file, DNS, and TLS checks. Native Windows execution is therefore not
proven to be a strict D14 requirement, but WSL2 cannot be silently substituted.
Only the Overseer can accept same-device WSL2; a separate Linux/macOS device
does not establish a Windows lane.

## 3. Recommended design: scoped PowerShell ACL adapter

### Files and process graph

- New `agent/real/windows-private-acl.mjs`: path policy, executable validation,
  strict stdout parser, and the only process adapter.
- New `agent/real/windows-private-acl.ps1`: fixed `check-parent`,
  `protect-directory`, `verify-directory`, `protect-file`, `verify-file`, and
  `self-check` operations. No dynamic cmdlets, profile loading, module import,
  network, or user-supplied script text.
- `agent-main.mjs` injects the narrow adapter into the existing `sys` object.
  `ledger-fs.mjs` and `bundle-writer.mjs` call only the named ACL operations;
  they do not receive a general process runner.
- The Windows ledger root is proposed as `%LOCALAPPDATA%\\.n4-agent\\ledger`,
  with LocalApplicationData resolved and cross-checked by the helper. Unix
  paths and Unix creation semantics remain unchanged.
- The returned bundle root remains the operator-selected `--bundle-out` leaf,
  but Windows requires an absolute, new, local path whose existing parent
  passes the same parent-DACL and reparse checks. The root is protected and
  verified before `client.json`, result rows, bindings, or checksums are
  written. Descendants inherit only the protected current-user ACE.

### Process boundary

- Import `execFileSync` from `node:child_process` only in
  `agent/real/windows-private-acl.mjs`. Do not use `exec`, a shell command
  string, `cmd.exe`, `ComSpec`, `PATH` lookup, `spawn`, or a generic command
  wrapper. Set `shell: false` explicitly.
- Resolve the executable as the absolute
  `%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe` path.
  Require absolute local drive paths, no device/UNC syntax or reparse
  components, matching canonical `SystemRoot`/`windir`, and a regular file at
  the expected path. The script also verifies the process/system directory
  against the real Windows system directory; uncertainty fails closed.
- Use only fixed argv: `-NoLogo`, `-NoProfile`, `-NonInteractive`,
  `-ExecutionPolicy`, `Bypass`, `-File`, the pinned script path, one closed
  `-Operation` value, and one validated `-Path` value. No expression,
  concatenated command, or caller-supplied PowerShell source is permitted.
- Use a fixed environment allowlist only: validated `SystemRoot`, `windir`,
  `SystemDrive`, `TEMP`, `TMP`, and `USERPROFILE` as needed. Do not inherit
  `PATH`, `PATHEXT`, `COMSPEC`, `PSModulePath`, `NODE_OPTIONS`, proxy, or
  arbitrary environment values. Validate each path-valued variable.
- Bound each invocation to 5 seconds and 8 KiB per output stream; hide the
  child window. Require exit code zero, empty stderr, exactly one strict
  UTF-8 JSON record on stdout, exact keys/schema, expected operation echo,
  and no trailing output. Any timeout, truncation, malformed/localized text,
  extra line, or mismatch fails closed. Never expose stderr, raw path, SID, or
  PowerShell exception text to the CLI or evidence.
- The script sets no-profile/noninteractive behavior, suppresses progress,
  emits only fixed-order ASCII JSON with no BOM, and maps every failure to a
  closed error code. It derives the current SID from the current Windows
  identity, not from caller input. It uses SID objects, not localized account
  names.
- Before applying the DACL, verify the parent DACL and path chain. Protect the
  target DACL from inheritance, set owner to the current SID, replace access
  rules with the exact current-user ACE, then read back and verify owner,
  protected status, ACE SID/type/mask/inheritance, and absence of all
  additional ACEs. Do not trust a successful `Set-Acl` return as verification.
- Node `lstat`/`realpath` checks are necessary but not sufficient for Windows
  reparse points. The helper checks `FILE_ATTRIBUTE_REPARSE_POINT` for every
  existing ancestor and target, including junctions and cloud/provider
  reparse points. Compare pre/post canonical paths and available file identity.
  The ACL-protected parent is the cross-user race barrier; same-user races
  remain out of scope.

### Create-before-write order

1. Validate the lexical path: local drive absolute path only; reject UNC,
   `\\\\?\\`, `\\\\.\\`, device paths, relative paths, `.`/`..`, ADS colons
   except the drive colon, trailing dots/spaces, reserved device names, 8.3
   aliases, and paths over 240 UTF-16 code units.
2. Resolve the parent and inspect all existing components. Reject reparse
   points, network/removable volumes, known OneDrive roots, case-fold
   collisions, broad parent ACEs, unknown SIDs, or an unresolved profile
   redirection.
3. Create the new directory under that prevalidated parent. Immediately set
   the protected current-user DACL and read it back. No secret or bundle bytes
   may be written until this succeeds. If it fails, stop; do not reuse the path.
4. For each ledger file and temp file, use exclusive creation in the already
   protected directory. Verify/protect the new file before writing even the
   pending marker. Preserve the existing canonical schema, size bound, fsync,
   rename, replay, and post-rename verification. Read existing records only
   after ACL and file identity checks.
5. For a returned bundle, protect the new root before any content write.
   Verify the root again after writing and verify every descendant is a
   regular file/directory, not a reparse point, with ACLs limited to the
   current SID. A failed check blocks bundle return and must not invoke an
   unsafe recursive cleanup.
6. If the parent is not private before step 3, do not create then repair it.
   The process must fail closed. This ordering ensures no unprivileged other
   user can access the brief create/protect interval; it does not defend
   against same-user or privileged races.

### Closed errors and integrity pins

Use this closed internal error set:

- `windows_private_acl_executable_unavailable`
- `windows_private_acl_process_failed`
- `windows_private_acl_timeout`
- `windows_private_acl_output_invalid`
- `windows_private_acl_parent_unsafe`
- `windows_private_acl_path_unsafe`
- `windows_private_acl_verification_failed`
- `windows_private_ledger_unavailable`
- `windows_private_bundle_unavailable`

No error includes a path, SID, stderr, exception text, token, or bundle data.
Existing Unix error behavior is unchanged. The launcher may expose only these
stable codes; all unknown process errors map to
`windows_private_acl_process_failed`.

Add both new files to `APPROVED_AGENT_FILE_DIGESTS` in
`agent/agent-integrity.mjs`. Recompute its pinned SHA-256 in
`APPROVED_AGENT_INTEGRITY_SHA256` in `agent/instructions.mjs`. The generated
instruction sheet already enumerates the per-file digest map; it must also
state that native Windows requires local, non-OneDrive LocalApplicationData,
the approved helper digest, no custom ACL repair, and stop-on-self-check-failure.
Update its launcher instructions with:

`node agent-main.mjs --check-private-ledger`

This check prints only `[PASS]`/`[FAIL]`, closed reason codes, and SHA-256
digests. It must not print paths, usernames, SIDs, raw ACLs, or secrets.

### Child-process exception

The reviewed property "no `node:child_process` in the signed agent graph"
changes to exactly one reviewed edge:

`agent-main.mjs -> agent/real/windows-private-acl.mjs -> node:child_process`

The unrelated `agent/client-bundle-cli.mjs` process import is not in the
approved real-agent graph and does not expand this exception. Add a static
test that permits `node:child_process` only in the new ACL module and proves
that no arbitrary executable, argv, environment, shell, browser, listener, or
network capability is exposed. This is a narrow process-launch exception, not
a general-purpose process boundary. Because task 7.7 currently says "no
shell-out", obtain an explicit Overseer ruling and revise that requirement
before code. If denied, preserve fail-closed behavior; do not reinterpret
PowerShell as compliant with "no shell-out" merely because `shell: false`.

## 4. Provider-free tests and Windows-only evidence

### macOS/Linux CI

Use the existing registered Node suites
`external-client-real-prompt-ledger.node-test.mjs` and
`external-client-real-main.node-test.mjs`; extend them rather than adding a
new unregistered suite or changing a test manifest. Inject a fake `sys` ACL
adapter and fake executable runner. All filesystem fixtures stay in the
existing project-local `tmp/` test area. Assert zero real PowerShell,
`icacls`, DNS, network, listener, TTY, or browser activity.

Tests must cover:

- Fake spawn/run spies: absolute executable validation, exact argv, `shell:
  false`, exact environment allowlist, timeout/output caps, no fallback, and
  no unexpected process call.
- Recorded valid JSON fixtures and strict parser negatives: extra ACE,
  inherited ACE, Everyone/Users/Authenticated Users ACE, SYSTEM or
  Administrators ACE in the final DACL, wrong owner SID, unknown SID, wrong
  operation, extra keys/lines, localized human text, BOM, malformed UTF-8,
  truncation, and non-empty stderr.
- Unsafe paths: symlink, junction, generic reparse point, UNC/device path,
  network path, OneDrive root, 8.3 alias, ADS, case-only alias, trailing
  dot/space, reserved name, and long path.
- Process failures: timeout, oversized stdout/stderr, nonzero exit, missing
  `powershell.exe`, and missing `icacls.exe` with an assertion that the
  selected implementation never falls back to it. Every case returns only a
  closed failure code.
- Ordering: no ledger marker/digest write and no bundle byte write before
  directory/file ACL verification; no reads of existing ledger data before
  verification; no unsafe cleanup after target identity changes.
- Static import scan: only `agent/real/windows-private-acl.mjs` imports
  `node:child_process` in the approved real-agent graph; no non-built-in
  dependency or shell-string execution is introduced.
- Unix regression: existing 0700/0600, exclusive-create, replay, rename, and
  bundle tests remain unchanged and pass.

These tests establish boundary wiring and parser behavior only. They do not
prove Windows ACL semantics, reparse behavior, executable identity, OneDrive
redirection detection, or Windows command-line quoting.

### Live Windows operator check (not gameplay evidence)

Only a live Windows operator can verify the OS/build, current-user SID,
PowerShell version/encoding, real executable path, local volume, inherited ACE
removal, owner/DACL readback, reparse detection, and actual profile policy.
Before booking, run the self-check on a dedicated test profile and local
ACL-capable volume. It creates a random disposable marker, verifies its ACL
before writing a non-secret test byte, then removes it after rechecks. It makes
no network request and consumes no N4 token.

Capture a private implementation record with source SHA, Node/Windows/
PowerShell versions, volume class, command, closed result, and helper/integrity
digests. Output contains only pass/fail codes and digests; capture no paths,
username, SID, raw ACL text, screenshots, or secrets. This is
builder/security-review evidence only, not a booking, lane result, gameplay
evidence, or task 7.6 substitute.

## 5. Scope, tier, and PR order

### Planned files

- Product code, only under `web/frontend/e2e/n4-run/agent/`:
  `real/windows-private-acl.mjs`, `real/windows-private-acl.ps1`,
  `real/ledger-fs.mjs`, `real/bundle-writer.mjs`, `agent-main.mjs`,
  `agent-integrity.mjs`, and `instructions.mjs`.
- Tests only:
  `external-client-real-prompt-ledger.node-test.mjs` and
  `external-client-real-main.node-test.mjs`. These are already in the N4
  provider-free test wrapper.
- `openspec/changes/v2-internet-gameplay-verification/tasks.md` may record
  task 7.7/7.8 evidence after the relevant verification; do not change
  acceptance criteria without an Overseer ruling.

Expected tier: heavy/security-sensitive. Expected size: 250-350 implementation
lines across JS/PowerShell plus 200-300 focused test lines; split if needed for
an independent, complete security review.

### Forbidden scope

- No product code outside `agent/`; no host, gameplay, browser, tunnel, provider,
  Python, or web-server changes.
- No booking/live-gate or release-manifest edits; no digest changes except the
  new per-file agent pins and the instruction sheet's integrity-module pin.
- No test-manifest or workflow edits; use the already registered suites.
- No dependency, native binary, compiled addon, arbitrary shell, general
  subprocess helper, or fallback to weaker ACL/mode checks.
- No commit, push, booking, browser launch, network probe, or N4 evidence claim
  in the ACL helper PR.

### Order and gates

1. Submit this plan for Overseer review now. No build before a ruling.
2. Keep task 7.7 scheduled after PR-4 and before any N4 booking, as already
   recorded. Confirm the PR-4 prerequisites are merged/current before starting.
3. If C is approved, implement only the bounded agent/tests scope above and
   run provider-free tests on macOS/Linux.
4. Run the live Windows self-check and preserve its private implementation
   evidence; it is not N4 gameplay evidence.
5. Task 7.8 is a blocking, independent Overseer security review before merge.
   Review the exact diff, process graph/argv/environment, path and ACL policy,
   parser fixtures, failed-create ordering, digest pins, and live self-check.
   Do not mark either task complete based only on unit tests or builder claims.
6. Merge only after task 7.8 passes. This does not authorize a booking or
   complete task 7.6. The primary orchestrator still owns all booking,
   provider-free preflight, Windows Chrome/Edge execution, and N4 verdicts.

## 6. Decisions needed from the Overseer

1. **May task 7.7 permit one fixed-argv PowerShell child process?**
   Recommendation: approve only the exact `windows-private-acl.mjs` exception
   above and amend "no shell-out" to make clear that no shell is spawned, but
   one OS PowerShell process is. If denied, keep native Windows fail-closed.
2. **Is the exact final DACL policy acceptable?**
   Recommendation: owner=current SID; only current SID Full Control; no
   inherited ACEs in the final protected object; SYSTEM/Administrators absent
   from the final DACL but recognized as privileged bypass principals. Permit
   only current SID plus SYSTEM/Administrators in the validated parent.
3. **Which Windows storage paths are approved?**
   Recommendation: LocalApplicationData for the ledger and a new bundle leaf
   on a local, non-OneDrive ACL-capable volume; reject UNC/network/removable,
   known cloud roots, unresolved redirection, and unsafe parent ACLs.
4. **Does WSL2 on the same physical Windows operator device count as a Windows
   Chrome/Edge lane if the browser is operated manually?**
   Recommendation: do not count it without explicit approval and separate
   capture of the Windows browser/device/network identity and WSL runtime.
   A Linux/macOS device is not a Windows browser lane.
5. **Is one live Windows self-check required before task 7.8 review?**
   Recommendation: yes, on a non-booked test profile; require no token, no
   public request, only disposable local data, and the bounded evidence listed
   above.

## 7. Residual risks

- The PowerShell executable and script run with the operator's authority;
  process isolation is not a sandbox. The pinned script reduces substitution
  risk but does not defend against same-user malware that can replace the
  package before the launcher verifies it.
- `Get-Acl`/`Set-Acl` are path-based. Parent privacy and reparse checks block
  other-user interference, but same-user and privileged races remain outside
  scope. A requirement for race-free handle-relative ACL creation requires a
  separately reviewed native helper.
- Windows profile redirection and cloud-provider behavior varies. If the
  implementation cannot prove a local, non-OneDrive, ACL-capable path, it
  must refuse rather than guess.
- PowerShell availability, execution policy, locale, encoding, and Windows
  build differences may cause safe false blocks. No localized output is
  accepted.
- ACL privacy is not encryption and does not protect against administrators,
  SYSTEM, the same user, backups, pagefile, physical access, or forensic
  recovery.

## References checked

- `openspec/changes/v2-internet-gameplay-verification/design.md`, D13-D20.
- `openspec/changes/v2-internet-gameplay-verification/tasks.md`, tasks 7.6-7.8.
- `openspec/changes/v2-internet-gameplay-verification/reports/n4-pr2b-real-boundary.md`;
  `docs/network/n4-external-client-protocol.md`.
- Node.js v22 filesystem/child-process docs:
  `https://nodejs.org/docs/latest-v22.x/api/fs.html`,
  `https://nodejs.org/docs/latest-v22.x/api/child_process.html`.
- Microsoft Learn `icacls`:
  `https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls`.
