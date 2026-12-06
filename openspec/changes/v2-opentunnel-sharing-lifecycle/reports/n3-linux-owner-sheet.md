# N3 Linux arm64 owner sheet

## What this is / is not
- This is the booked, owner-run Linux arm64 live leg; it can expose a public tunnel and make exactly two paid provider attempts.
- A provider-free rehearsal never counts as a live leg or N3 PASS. Docker Desktop on a Mac is rehearsal-only, never `run`.
- Never mount, copy, print, or send the owner's real `config.py`; the runner creates a minimal ephemeral config from the selected provider key.
- Keep that key in a private file outside the checkout. Never send it.

## Prerequisites
- Native host: `uname -s` = `Linux`; `uname -m` = `aarch64` or `arm64`.
- Check exactly the Docker fields used by the runner: `docker info --format '{{.OperatingSystem}}|{{.Architecture}}|{{.KernelVersion}}'`. Architecture must be `aarch64`/`arm64`, kernel must equal `uname -r`, and OperatingSystem must not identify Docker Desktop, Colima, OrbStack, Lima, WSL, QEMU, or Podman.
- Reserve `--memory 4g` and `--work-size 3g` plus RAM for Linux/Docker. Have disk space for base image, build layers, image, and evidence; the runner sets no disk minimum.
- Host outbound access must support Docker build inputs, GitHub pinned assets, and (for the booked run only) the relay/provider. Rehearsal makes no provider request or live relay connection.
- Use the exact full SHA named by the Overseer; status must be empty and no code may change between Linux and macOS v6:
  ```sh
  SHA="<overseer-supplied-full-sha>"
  git rev-parse HEAD
  git status --porcelain --untracked-files=all
  ```

- Use a fresh, never-reused ID for each build/rehearsal/run: `n3-[a-z0-9][a-z0-9-]{0,36}` (max 40 characters).
- Before `run`, get the separate booking ID, authorizing ruling, UTC window start/end, and window hours (1-3). Confirmation format: `LINUX-N3-<run-id>-<first-12-sha-hex>`.
- The runner creates/verifies the owner lock after fresh OD-6 preflight and host approval. It binds the booking, ruling, window, run ID, SHA, preflight/evidence paths, `linux-arm64`, party size 1, 2 provider attempts, 2 tunnel creations, 4 companion launches, and window hours. Do not create another lock manually.

## Create the private provider-key file
Use a new private directory outside the checkout; do not enable shell tracing. The file is created mode `0600` before the hidden prompt, and the key is neither an argument nor printed:
```sh
umask 077
KEY_DIR="$HOME/.local/share/neq-n3"
mkdir -m 700 -p "$KEY_DIR" || exit 1; test ! -L "$KEY_DIR" || exit 1; chmod 700 "$KEY_DIR" || exit 1
KEY_FILE="$KEY_DIR/provider-key"
(set -o noclobber; : > "$KEY_FILE") || exit 1
chmod 600 "$KEY_FILE"
read -r -s -p 'Provider key: ' KEY
printf '\n'
printf '%s' "$KEY" > "$KEY_FILE"
unset KEY
stat -c '%a %U %n' "$KEY_FILE"
```

Verify `600` and your account in `stat`; never `echo`/`cat` the file. Delete it after verification and handoff.

## Obtain and verify pinned Linux arm64 companion files
OpenTunnel v0.6.2 inputs must be private files outside the checkout:
- `opentunnel-linux-arm64.tar.gz`: `https://github.com/anomalyco/opentunnel/releases/download/v0.6.2/opentunnel-linux-arm64.tar.gz`
- `SHA256SUMS`: `https://github.com/anomalyco/opentunnel/releases/download/v0.6.2/SHA256SUMS`

Use a private directory (`umask 077`, mode `0700`), download these exact URLs, then `chmod 600` both files. Manifest pins: archive `3136e3b66157db18e2f2b86bdcbf1c88016b2daeee70c0396a5c9d188eb6f293`; SHA256SUMS `1b2e3d3f4aeec8526678fbeec46075b9ec6fe484dc6c3328514ed4205b5d55c6`.
```sh
ASSET_DIR="$KEY_DIR/opentunnel-v0.6.2-$(date -u +%Y%m%d%H%M%S)-$$"
umask 077; mkdir -m 700 "$ASSET_DIR" || exit 1
(
  cd "$ASSET_DIR" || exit 1
  curl -fL -o opentunnel-linux-arm64.tar.gz https://github.com/anomalyco/opentunnel/releases/download/v0.6.2/opentunnel-linux-arm64.tar.gz
  curl -fL -o SHA256SUMS https://github.com/anomalyco/opentunnel/releases/download/v0.6.2/SHA256SUMS
  chmod 600 opentunnel-linux-arm64.tar.gz SHA256SUMS
  printf '%s  %s\n' '1b2e3d3f4aeec8526678fbeec46075b9ec6fe484dc6c3328514ed4205b5d55c6' SHA256SUMS | sha256sum -c -
  printf '%s  %s\n' '3136e3b66157db18e2f2b86bdcbf1c88016b2daeee70c0396a5c9d188eb6f293' opentunnel-linux-arm64.tar.gz | sha256sum -c -
  grep -Fx '3136e3b66157db18e2f2b86bdcbf1c88016b2daeee70c0396a5c9d188eb6f293  opentunnel-linux-arm64.tar.gz' SHA256SUMS
) || exit 1
```
- Packaging 6.1 stays BLOCKED until the owner-created `v0.1.0` tag and player pin are committed; save the exact pinned `.tar.gz` and `.metadata.json` from `https://github.com/zeug-zz/NeverEndingQuest-TTRPG/releases/download/v0.1.0/` under `$ASSET_DIR` at mode `0600`. Freeze the full SHA; in ONE Linux arm64 owner booking, clean-install at that SHA with `bash install_neverendingquest_linux.sh --install-network-sharing`, check local play/data preservation, then run `installed_attestation.py attest`; update and test a deliberately failed-update rollback, then attest again after the update (keep the final attestation). Run v6 lifecycle rows on those installed packages at the same SHA/pins. Install checks are owner-run; Docker `rehearse` never counts. Record expected/observed results and teardown under `tmp/router-rollout/v2-network/n3/<run-id>`; No separate 6.2 booking. Missing evidence is BLOCKED/FAIL; never substitute macOS or N0.

## Run in order
Use one Bash session from the clean repository root at the exact SHA so `SHA`, `KEY_FILE`, and `ASSET_DIR` persist. Use a fresh ID at each step.

1. Build and record the printed image ID:

   ```sh
   scripts/n3_linux_leg/run_n3_linux_leg.sh build \
      --run-id "n3-build-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:20])')" --sha "$SHA"
    ```
    Success: exit 0 and one `sha256:<64-hex>` ID on stdout; saved at `tmp/n3-linux-leg/<first-12-sha>/image-id.txt`.

2. Rehearse before booking:

    ```sh
   scripts/n3_linux_leg/run_n3_linux_leg.sh rehearse \
     --run-id "n3-rehearse-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:20])')" --sha "$SHA" \
      --image-id sha256:<64-hex-image-id>
    ```
    Success: exit 0, clean `host-postcheck.txt`, and `rehearsal.json` with `"counts_for_gate": false`. Phases are recorded in `container-steps.json` and `host-captures/container.log`, not streamed as a PASS line.

3. Run exactly once, after fresh exact-SHA OD-6 preflight, active separate native-Linux booking, and confirmed owner-lock inputs. Replace all placeholders:

   ```sh
   LIVE_RUN_ID="n3-linux-$(python3 -c 'import uuid; print(uuid.uuid4().hex[:20])')"
   scripts/n3_linux_leg/run_n3_linux_leg.sh run \
     --run-id "$LIVE_RUN_ID" --sha "$SHA" \
     --image-id sha256:<64-hex-image-id> \
     --secret-file "$KEY_FILE" \
      --companion-archive "$ASSET_DIR/opentunnel-linux-arm64.tar.gz" \
      --companion-sums "$ASSET_DIR/SHA256SUMS" \
      --player-bundle "$ASSET_DIR/neq-player-bundle-0.1.0.tar.gz" \
      --player-bundle-sidecar "$ASSET_DIR/neq-player-bundle-0.1.0.metadata.json" \
      --booking-id <approved-booking-id> \
     --authorizing-ruling <approved-ruling-id> \
     --window-start <UTC-YYYY-MM-DDTHH:MM:SSZ> \
     --window-end <UTC-YYYY-MM-DDTHH:MM:SSZ> \
     --window-hours <1-3> \
     --confirm "LINUX-N3-${LIVE_RUN_ID}-${SHA:0:12}" \
     --memory 4g --cpus 2 --work-size 3g --watchdog-seconds 5400
   ```

   Success signs: `container.log` ends `N3 entrypoint: complete`; host postcheck has `postcheck_reason=clean` and `secret_input_removed=1`. Terminal prints `Return these two files:` then the retained directory, tar, and `.tar.sha256` paths. Evidence is under `tmp/router-rollout/v2-network/n3/<run-id>/`, live capture under `capture/`. Inspect all rows, receipts, budgets, leak reports, lock release, teardown, and checksums; exit 0 or a tarball is not a platform PASS.

The runner prints `FAIL: <reason>` on stderr. Default argument/setup failures exit 2; quarantined/finalize failures exit 3; watchdog exits 124; failed live container returns its status (Docker wait failure exits 2). Quarantined closed reasons:
- `container_create_failed` / `container_id_invalid`: container identity failed; `host_capture_failed`: host evidence incomplete.
- `prebooking_leak_check_failed` / `leak_check_failed` / `leak_report_copy_failed`: leak scan or report failed.
- `prebooking_gate_failed` / `network_handoff_failed`: preflight or paused-network handoff failed.
- `host_postcheck_failed`: teardown/lock/image/network proof failed; `secret_cleanup_container_not_removed` / `secret_cleanup_failed`: staged key removal unproven.
- `host_postcheck_write_failed` / `checksums_write_failed`: evidence metadata failed; `quarantine_path_exists` / `quarantine_failed`: quarantine failed; `runner_cleanup_failed`: shell cleanup unconfirmed.

For every FAIL, stop and report its exact reason; never retry automatically. Leave any `*.QUARANTINED-*` directory untouched.

## Verify and return evidence
The runner's return block includes the directory plus the two files to return: `<run-id>.tar` and `<run-id>.tar.sha256`. The sidecar is checked automatically.

```sh
scripts/n3_linux_leg/run_n3_linux_leg.sh verify-evidence \
  --evidence tmp/router-rollout/v2-network/n3/<run-id>.tar

scripts/n3_linux_leg/run_n3_linux_leg.sh verify-evidence \
  --evidence tmp/router-rollout/v2-network/n3/<run-id>.tar \
  --secret-file <same-private-provider-key-file> \
  --install-attestation "$ASSET_DIR/install-attestation.json"
```

Create the optional cross-check from the owner's exact installed tree; it is read-only apart from the private output file:

```sh
PYTHONPATH=. .venv/bin/python scripts/network_packaging/installed_attestation.py attest --install-root <exact-installed-tree> --expected-sha "$SHA" --out "$ASSET_DIR/install-attestation.json"
```

Without the file, verification warns `install_attestation_checked=false`; the primary judgement still requires it. With it, verification binds the installed SHA, companion/runtime manifest, and player identity to returned evidence. Success ends `EVIDENCE VERIFIED` after row verdicts. Send only the evidence tar/sidecar, attestation, and redacted verification result over the approved channel; never send the key or config. Delete the private key after handoff.

## If anything looks wrong
- Stop; do not rerun, repair a failed run, or delete evidence. Preserve the exact `FAIL:` line and any `*.QUARANTINED-*` directory.
- Run the script's read-only checks for this run ID: `docker ps -a --filter "name=^neq-n3-linux-<run-id>$" --format '{{.ID}}'` and `docker network ls --filter "label=neq.n3.run=<run-id>" --format '{{.Name}}'`.
- Report run ID, exact SHA, reason, check outputs, and artifact paths to the Overseer/primary. Do not manually remove containers or networks.
