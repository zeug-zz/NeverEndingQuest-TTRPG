#!/bin/bash
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

set -euo pipefail
umask 077

N3_STEP_COUNT=0
N3_LAST_STEP_STATUS=0
N3_EXIT_STATUS=0
N3_CLEANUP_FAILED=0
N3_FAILURE_REASON="entrypoint_failed"
N3_MODE=""
N3_RUN_ID=""
N3_SHA=""
N3_CONFIRM=""
N3_BOOKING_ID=""
N3_AUTHORIZING_RULING=""
N3_WINDOW_START=""
N3_WINDOW_END=""
N3_WINDOW_HOURS=""
N3_GITDIR_REL=""
N3_REPO="/work/repo"
N3_OUT_RUN=""
N3_STEPS_FILE=""
N3_PRIVATE_DIR="/run/n3/minimal-config"
N3_CONTROL_DIR="/run/n3-control"
N3_CONFIG_FILE="/run/n3/minimal-config/config.py"
N3_SEEDED_CONFIG="/work/repo/tmp/combat_capture/config.py"
N3_SEED_STARTED=0
N3_LOCK_CREATED=0

# TABLETOP MODE: discard inherited values from the pinned Python base image.
unset GPG_KEY PYTHON_VERSION PYTHON_SHA256 LANG

_n3_valid_run_id() {
    [[ "$1" =~ ^n3-[a-z0-9][a-z0-9-]{0,36}$ ]]
}

_n3_valid_sha() {
    [[ "$1" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]]
}

_n3_valid_booking_id() {
    [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$ ]]
}

_n3_valid_mode_and_environment() {
    local name
    local mode="${NEQ_N3_MODE:-}"
    local run_id="${NEQ_N3_RUN_ID:-}"
    local sha="${NEQ_N3_SHA:-}"
    local confirm="${NEQ_N3_CONFIRM:-}"
    local gitdir_rel="${NEQ_N3_GITDIR_REL:-}"
    local expected_confirm=""

    for name in $(compgen -e); do
        if [[ "$name" =~ (KEY|SECRET|TOKEN|PASSWORD) ]]; then
            return 1
        fi
        case "$name" in
            HOME|PATH|XDG_CACHE_HOME|NEQ_N3_MODE|NEQ_N3_RUN_ID|NEQ_N3_SHA|\
            NEQ_N3_CONFIRM|NEQ_N3_GITDIR_REL|NEQ_N3_AUTHORIZING_RULING|\
            NEQ_N3_WINDOW_START|NEQ_N3_WINDOW_END|NEQ_N3_WINDOW_HOURS|\
            TMPDIR|GIT_OPTIONAL_LOCKS|GIT_WORK_TREE|NEQ_OPEN_BROWSER|PYTHONDONTWRITEBYTECODE|\
            HOSTNAME|PWD|SHLVL|_)
                ;;
            *)
                return 1
                ;;
        esac
    done

    [[ "$mode" == "rehearse" || "$mode" == "run" ]] || return 1
    _n3_valid_run_id "$run_id" || return 1
    _n3_valid_sha "$sha" || return 1
    [[ "$gitdir_rel" == "." || "$gitdir_rel" =~ ^[A-Za-z0-9._/-]+$ ]] || return 1
    [[ "$gitdir_rel" != /* && "$gitdir_rel" != *$'\n'* ]] || return 1
    [[ "${GIT_OPTIONAL_LOCKS:-}" == "0" ]] || return 1
    [[ "${GIT_WORK_TREE:-}" == "$N3_REPO" ]] || return 1
    local component
    IFS='/' read -r -a gitdir_components <<< "$gitdir_rel"
    for component in "${gitdir_components[@]}"; do
        [[ "$component" != ".." && "$component" != "." ]] || {
            [[ "$gitdir_rel" == "." && "$component" == "." ]] || return 1
        }
    done
    [[ "${HOME:-}" == "/work/home" ]] || return 1
    [[ "${TMPDIR:-}" == "/work/tmp" ]] || return 1
    [[ "${XDG_CACHE_HOME:-}" == "/run/n3" ]] || return 1
    [[ "${NEQ_OPEN_BROWSER:-}" == "0" ]] || return 1
    [[ "${PYTHONDONTWRITEBYTECODE:-}" == "1" ]] || return 1
    [[ -n "${PATH:-}" && ":$PATH:" != *":.:"* ]] || return 1

    if [[ "$mode" == "run" ]]; then
        expected_confirm="LINUX-N3-${run_id}-${sha:0:12}"
        [[ "$confirm" == "$expected_confirm" ]] || return 1
        [[ -n "${NEQ_N3_AUTHORIZING_RULING:-}" ]] || return 1
        [[ "${NEQ_N3_WINDOW_START:-}" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] \
            || return 1
        [[ "${NEQ_N3_WINDOW_END:-}" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ ]] \
            || return 1
        [[ "${NEQ_N3_WINDOW_HOURS:-}" =~ ^[1-3]$ ]] || return 1
        return 0
    fi
    [[ -z "$confirm" && -z "${NEQ_N3_AUTHORIZING_RULING:-}" \
        && -z "${NEQ_N3_WINDOW_START:-}" && -z "${NEQ_N3_WINDOW_END:-}" \
        && -z "${NEQ_N3_WINDOW_HOURS:-}" ]]
}

_n3_valid_arguments() {
    if [[ "${NEQ_N3_MODE:-}" == "rehearse" ]]; then
        [[ $# -eq 0 ]]
        return
    fi
    [[ "${NEQ_N3_MODE:-}" == "run" && $# -eq 2 ]] || return 1
    [[ "$1" == "--booking-id" ]] || return 1
    _n3_valid_booking_id "$2"
}

_n3_record_step() {
    local step_name="$1"
    local exit_code="$2"
    local started_at="$3"
    local finished_at="$4"
    case "$step_name" in
            validation|source_checkout|venv_relocation|config_generation|capture_seed|\
            runtime_identity|companion_install|companion_verify|player_bundle_install|\
            player_bundle_verify|live_plan|websocket_precheck|\
            od6_preflight|preflight_validation|preflight_leak_check|\
            prebooking_handoff|owner_lock_write|owner_lock_verify|network_handoff|\
            live_driver|cleanup_minimal_config|cleanup_seed_config|\
        cleanup_owner_lock|evidence_copy)
            ;;
        *)
            N3_EXIT_STATUS=1
            N3_FAILURE_REASON="step_name_invalid"
            return 1
            ;;
    esac
    if (( N3_STEP_COUNT > 0 )); then
        printf ',\n' >> "$N3_STEPS_FILE"
    fi
    printf '{"step":"%s","exit_code":%s,"started_at":"%s","finished_at":"%s"}' \
        "$step_name" "$exit_code" "$started_at" "$finished_at" \
        >> "$N3_STEPS_FILE"
    N3_STEP_COUNT=$((N3_STEP_COUNT + 1))
}

_n3_step() {
    local step_name="$1"
    shift
    local started_at
    local finished_at
    local result=0
    started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    "$@" >/dev/null 2>&1 || result=$?
    finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    _n3_record_step "$step_name" "$result" "$started_at" "$finished_at"
    N3_LAST_STEP_STATUS="$result"
    if (( result != 0 )); then
        N3_FAILURE_REASON="step_failed"
    fi
}

_n3_check_private_out() {
    /usr/local/bin/python3 -c '
import os, stat, sys
path = sys.argv[1]
try:
    info = os.lstat(path)
except OSError:
    raise SystemExit(1)
if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700):
    raise SystemExit(1)
' "$N3_OUT_RUN"
}

_n3_checkout_source() {
    if [[ -e "$N3_REPO" || -L "$N3_REPO" ]]; then
        return 1
    fi
    mkdir -m 700 -p /work/home
    mkdir -m 700 -p /work/tmp
    mkdir -m 700 "$N3_REPO" || return 1
    git --git-dir=/src archive --format=tar "$N3_SHA" \
        | tar -xf - -C "$N3_REPO" >/dev/null 2>&1 || return 1
    local gitdir="/git-common"
    if [[ "$N3_GITDIR_REL" != "." ]]; then
        gitdir="$gitdir/$N3_GITDIR_REL"
    fi
    [[ -d "$gitdir" && ! -L "$gitdir" ]] || return 1
    printf 'gitdir: %s\n' "$gitdir" > "$N3_REPO/.git" || return 1
    chmod 600 "$N3_REPO/.git" || return 1
    [[ "$(git -c safe.directory=/work/repo -C "$N3_REPO" rev-parse --show-toplevel 2>/dev/null)" == "$N3_REPO" ]] \
        || return 1
    [[ "$(git -c safe.directory=/work/repo -C "$N3_REPO" rev-parse HEAD 2>/dev/null)" == "$N3_SHA" ]] \
        || return 1
    [[ "$(git -c safe.directory=/work/repo -C "$N3_REPO" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" == "/git-common" ]] \
        || return 1
    [[ -z "$(git -c safe.directory=/work/repo -C "$N3_REPO" status --porcelain --untracked-files=all 2>/dev/null)" ]] \
        || return 1
}

_n3_relocate_venv() {
    [[ ! -e "$N3_REPO/.venv" && ! -L "$N3_REPO/.venv" ]] || return 1
    cp -a /opt/neq-venv "$N3_REPO/.venv" || return 1
    local expected_python
    local resolved_python
    expected_python="$(readlink -f /opt/neq-venv/bin/python)" || return 1
    resolved_python="$("$N3_REPO/.venv/bin/python" -c \
        'import os, sys; print(os.path.realpath(sys.executable))' 2>/dev/null)" \
        || return 1
    [[ "$resolved_python" == "$expected_python" ]] || return 1
    "$N3_REPO/.venv/bin/python" -c 'import sys; raise SystemExit(0 if sys.prefix.endswith("/.venv") else 1)' \
        >/dev/null 2>&1
}

_n3_capture_runtime_identity() {
    cd "$N3_REPO"
    .venv/bin/python - <<'PY' >/dev/null 2>&1
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys

record = {
    "container_system": platform.system(),
    "container_machine": platform.machine(),
    "container_uname_machine": os.uname().machine,
    "python_version": platform.python_version(),
}
with open("/run/n3/runtime-identity.json", "x", encoding="ascii") as stream:
    json.dump(record, stream, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    stream.write("\n")
    stream.flush()
    os.fsync(stream.fileno())
os.chmod("/run/n3/runtime-identity.json", 0o600)

with open("/opt/image-manifest.json", "r", encoding="ascii") as stream:
    image_manifest = json.load(stream)
if set(image_manifest) != {
    "requirements_lock_sha256",
    "pip_freeze_sha256",
    "dpkg_packages",
}:
    raise SystemExit(1)
requirements_path = "requirements-lock.txt"
requirements_info = os.lstat(requirements_path)
if stat.S_ISLNK(requirements_info.st_mode) or not stat.S_ISREG(requirements_info.st_mode):
    raise SystemExit(1)
with open(requirements_path, "rb") as stream:
    requirements_sha256 = hashlib.sha256(stream.read()).hexdigest()
freeze_result = subprocess.run(
    [sys.executable, "-m", "pip", "freeze"],
    check=False,
    capture_output=True,
    timeout=30,
)
if freeze_result.returncode != 0:
    raise SystemExit(1)
requirements_lock_sha256 = image_manifest.get("requirements_lock_sha256")
pip_freeze_sha256 = image_manifest.get("pip_freeze_sha256")
if (
    not isinstance(requirements_lock_sha256, str)
    or re.fullmatch(r"[0-9a-f]{64}", requirements_lock_sha256) is None
    or requirements_lock_sha256 != requirements_sha256
    or not isinstance(pip_freeze_sha256, str)
    or re.fullmatch(r"[0-9a-f]{64}", pip_freeze_sha256) is None
    or pip_freeze_sha256 != hashlib.sha256(freeze_result.stdout).hexdigest()
):
    raise SystemExit(1)
image_identity = {
    "requirements_lock_sha256": requirements_lock_sha256,
    "pip_freeze_sha256": pip_freeze_sha256,
}
with open("/run/n3/image-identity.json", "x", encoding="ascii") as stream:
    json.dump(image_identity, stream, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    stream.write("\n")
    stream.flush()
    os.fsync(stream.fileno())
os.chmod("/run/n3/image-identity.json", 0o600)
PY
}

_n3_generate_minimal_config() {
    [[ ! -e "$N3_PRIVATE_DIR" && ! -L "$N3_PRIVATE_DIR" ]] || return 1
    mkdir -m 700 "$N3_PRIVATE_DIR" || return 1
    cd "$N3_REPO"
    "$N3_REPO/.venv/bin/python" scripts/n3_linux_leg/make_minimal_config.py \
        --template "$N3_REPO/config_template.py" \
        --secret-file /run/secrets/provider_key \
        --out "$N3_CONFIG_FILE" >/dev/null 2>&1
}

_n3_seed_capture() {
    [[ ! -e "$N3_SEEDED_CONFIG" && ! -L "$N3_SEEDED_CONFIG" ]] || return 1
    N3_SEED_STARTED=1
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python scripts/seed_combat_capture.py \
        --prepare --party 1 --gate g4 --scenario narrator-dialogue-travel \
        --model-route n3-luna --config-source "$N3_CONFIG_FILE" \
        >/dev/null 2>&1
}

_n3_install_companion() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python scripts/n3_linux_leg/install_companion_offline.py \
        --install-root tmp/combat_capture \
        --manifest packaging/opentunnel-v0.6.2.manifest.json \
        --archive /run/secrets/opentunnel-linux-arm64.tar.gz \
        --sums /run/secrets/opentunnel-SHA256SUMS >/dev/null 2>&1
}

_n3_install_player_bundle() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python \
        scripts/n3_linux_leg/install_player_bundle_offline.py install \
        --install-root tmp/combat_capture \
        --registry packaging/player-assets.manifest.json \
        --bundle /run/secrets/neq-player-bundle.tar.gz \
        --sidecar /run/secrets/neq-player-bundle.metadata.json \
        >/dev/null 2>&1
}

_n3_verify_player_bundle() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python \
        scripts/n3_linux_leg/install_player_bundle_offline.py verify-identity \
        --install-root tmp/combat_capture \
        --registry packaging/player-assets.manifest.json \
        --identity-out /run/n3/player-identity.json \
        >/dev/null 2>&1
}

_n3_verify_companion() {
    cd "$N3_REPO"
    .venv/bin/python - <<'PY' >/dev/null 2>&1
import hashlib
import json
import os
import stat
from pathlib import Path
import platform
from web.extensions.opentunnel_sharing.companion import (
    resolve_companion,
    verify_companion_digest,
)
from web.extensions.opentunnel_sharing.service import load_companion_manifest

root = Path("tmp/combat_capture")
runtime_manifest_path = root / "runtime/opentunnel/v0.6.2/manifest.json"
manifest_info = runtime_manifest_path.lstat()
if stat.S_ISLNK(manifest_info.st_mode) or not stat.S_ISREG(manifest_info.st_mode):
    raise SystemExit(1)
with runtime_manifest_path.open("rb") as stream:
    runtime_manifest_bytes = stream.read(8193)
if len(runtime_manifest_bytes) > 8192:
    raise SystemExit(1)
manifest = load_companion_manifest(root)
resolution = resolve_companion(
    root, manifest, system="Linux", machine=platform.machine()
)
if (
    resolution.state != "resolved"
    or resolution.path is None
    or resolution.expected_sha256 is None
    or not verify_companion_digest(resolution.path, resolution.expected_sha256)
):
    raise SystemExit(1)
digest = hashlib.sha256(resolution.path.read_bytes()).hexdigest()
if digest != resolution.expected_sha256:
    raise SystemExit(1)
record = {
    "platform": "linux-arm64",
    "relative_path": resolution.path.relative_to(root).as_posix(),
    "sha256": digest,
    "runtime_manifest_sha256": hashlib.sha256(runtime_manifest_bytes).hexdigest(),
}
with open("/run/n3/companion-identity.json", "x", encoding="ascii") as stream:
    json.dump(record, stream, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    stream.write("\n")
    stream.flush()
    os.fsync(stream.fileno())
os.chmod("/run/n3/companion-identity.json", 0o600)
PY
}

_n3_live_plan() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python scripts/n3_live_lifecycle_gate.py plan \
        > /run/n3/live-plan.json 2>/dev/null || return 1
    .venv/bin/python - /run/n3/live-plan.json <<'PY' >/dev/null 2>&1
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as stream:
    document = json.load(stream)
manifest = document.get("manifest")
if (
    not isinstance(manifest, dict)
    or manifest.get("manifest_id") != "n3-live-lifecycle-v6"
    or document.get("manifest_sha256")
    != "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9"
    or document.get("side_effects") is not False
    or document.get("is_gate_pass") is not False
):
    raise SystemExit(1)
PY
}

_n3_websocket_precheck() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python scripts/n3_live_lifecycle_gate.py \
        precheck-websocket > /run/n3/websocket-precheck.json 2>/dev/null \
        || return 1
    .venv/bin/python - /run/n3/websocket-precheck.json <<'PY' >/dev/null 2>&1
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as stream:
    document = json.load(stream)
if document.get("available") is not True or document.get("side_effects") is not False:
    raise SystemExit(1)
PY
}

_n3_run_preflight() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python scripts/n3_lifecycle_gate.py preflight \
        --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
        > /run/n3/preflight-result.json 2>/dev/null || return 1
    .venv/bin/python - "$N3_RUN_ID" "$N3_SHA" \
        "tmp/router-rollout/v2-network/n3/$N3_RUN_ID/preflight/preflight.json" <<'PY' \
        >/dev/null 2>&1
import json, sys
from pathlib import Path

from scripts import n3_live_lifecycle_gate as live_gate

run_id, sha, path = sys.argv[1:]
report = live_gate.load_preflight_report(Path.cwd(), path, sha)
with open("/run/n3/preflight-result.json", "r", encoding="utf-8") as stream:
    result = json.load(stream)
identity = report.get("identity")
if (
    report.get("run_id") != run_id
    or report.get("preflight_verdict") != "READY_FOR_PRIMARY_REVIEW"
    or report.get("gate_verdict") != "PENDING"
    or report.get("is_gate_pass") is not False
    or report.get("infrastructure_failures") != []
    or report.get("semantic_failures") != []
    or not isinstance(identity, dict)
    or identity.get("git_sha") != sha
    or identity.get("platform") != "linux-arm64"
    or result.get("run_id") != run_id
    or result.get("preflight_verdict") != "READY_FOR_PRIMARY_REVIEW"
    or result.get("manifest_sha256")
    != "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648"
    or result.get("infrastructure_failures") != []
):
    raise SystemExit(1)
PY
}

_n3_preflight_leak_check() {
    cd "$N3_REPO"
    local preflight_dir="tmp/router-rollout/v2-network/n3/$N3_RUN_ID/preflight"
    local leak_status=0
    local result
    local -a scan_targets=(
        --scan "$preflight_dir"
        --scan /run/n3/live-plan.json
        --scan /run/n3/websocket-precheck.json
        --scan /run/n3/preflight-result.json
        --scan /run/n3/runtime-identity.json
        --scan /run/n3/image-identity.json
    )
    if [[ -f /run/n3/companion-identity.json \
        && ! -L /run/n3/companion-identity.json ]]; then
        scan_targets+=(--scan /run/n3/companion-identity.json)
    fi
    if [[ -f /run/n3/player-identity.json \
        && ! -L /run/n3/player-identity.json ]]; then
        scan_targets+=(--scan /run/n3/player-identity.json)
    fi
    .venv/bin/python scripts/n3_linux_leg/leak_check.py \
        --secret-file /run/secrets/provider_key \
        "${scan_targets[@]}" \
        --out /run/n3/preflight-leak-check.json >/dev/null 2>&1 || leak_status=$?
    [[ -f /run/n3/preflight-leak-check.json \
        && ! -L /run/n3/preflight-leak-check.json ]] || return 1
    cp -- /run/n3/preflight-leak-check.json \
        "$N3_OUT_RUN/preflight-leak-check.json" || return 1
    chmod 600 "$N3_OUT_RUN/preflight-leak-check.json" || return 1
    result="$(.venv/bin/python -c \
        'import json; print(json.load(open("/run/n3/preflight-leak-check.json", encoding="utf-8")).get("result", ""))' \
        2>/dev/null)" || return 1
    [[ "$leak_status" == "0" && "$result" == "PASS" ]]
}

_n3_prebooking_handoff() {
    _n3_publish_preflight_snapshot || return 1
    cd "$N3_REPO"
    local protocol="scripts/n3_linux_leg/runner_protocol.py"
    local preflight_dir="$N3_REPO/tmp/router-rollout/v2-network/n3/$N3_RUN_ID/preflight"
    local preflight_report="$preflight_dir/preflight.json"
    .venv/bin/python "$protocol" write-signal \
        --out-dir "$N3_OUT_RUN" --phase prebooking-ready \
        --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
        --preflight-report "$preflight_report" >/dev/null 2>&1 || return 1
    .venv/bin/python "$protocol" wait-signal \
        --out-dir "$N3_CONTROL_DIR" --phase prebooking-approved \
        --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
        --preflight-report "$preflight_report" \
        --timeout-seconds 600 >/dev/null 2>&1
}

_n3_publish_preflight_snapshot() {
    local source_dir="$N3_REPO/tmp/router-rollout/v2-network/n3/$N3_RUN_ID/preflight"
    local snapshot_dir="$N3_OUT_RUN/preflight-scan"
    local file
    [[ -d "$source_dir" && ! -L "$source_dir" ]] || return 1
    [[ -f "$source_dir/preflight.json" && ! -L "$source_dir/preflight.json" ]] \
        || return 1
    [[ ! -e "$snapshot_dir" && ! -L "$snapshot_dir" ]] || return 1
    mkdir -m 700 "$snapshot_dir" || return 1
    mkdir -m 700 "$snapshot_dir/preflight" || return 1
    cp -a "$source_dir/." "$snapshot_dir/preflight/" || return 1
    for file in live-plan.json websocket-precheck.json preflight-result.json \
        runtime-identity.json image-identity.json preflight-leak-check.json; do
        [[ -f "/run/n3/$file" && ! -L "/run/n3/$file" ]] || return 1
        cp -- "/run/n3/$file" "$snapshot_dir/$file" || return 1
        chmod 600 "$snapshot_dir/$file" || return 1
    done
    if [[ "$N3_MODE" == "run" ]]; then
        [[ -f /run/n3/companion-identity.json \
            && ! -L /run/n3/companion-identity.json ]] || return 1
        cp -- /run/n3/companion-identity.json \
            "$snapshot_dir/companion-identity.json" || return 1
        chmod 600 "$snapshot_dir/companion-identity.json" || return 1
        [[ -f /run/n3/player-identity.json \
            && ! -L /run/n3/player-identity.json ]] || return 1
        cp -- /run/n3/player-identity.json \
            "$snapshot_dir/player-identity.json" || return 1
        chmod 600 "$snapshot_dir/player-identity.json" || return 1
    fi
}

_n3_write_lock() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python scripts/n3_linux_leg/write_owner_lock.py \
        --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
        --booking-id "$N3_BOOKING_ID" \
        --authorizing-ruling "$N3_AUTHORIZING_RULING" \
        --window-start "$N3_WINDOW_START" \
        --window-end "$N3_WINDOW_END" \
        --window-hours "$N3_WINDOW_HOURS" \
        --preflight-report "tmp/router-rollout/v2-network/n3/$N3_RUN_ID/preflight/preflight.json" \
        --confirm "$N3_CONFIRM" >/dev/null 2>&1 || return 1
    N3_LOCK_CREATED=1
}

_n3_verify_lock() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python scripts/n3_linux_leg/write_owner_lock.py \
        --verify --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
        --booking-id "$N3_BOOKING_ID" \
        --authorizing-ruling "$N3_AUTHORIZING_RULING" \
        --window-start "$N3_WINDOW_START" \
        --window-end "$N3_WINDOW_END" \
        --window-hours "$N3_WINDOW_HOURS" \
        --preflight-report "tmp/router-rollout/v2-network/n3/$N3_RUN_ID/preflight/preflight.json" \
        --confirm "$N3_CONFIRM" >/dev/null 2>&1
}

_n3_network_handoff() {
    cd "$N3_REPO"
    local protocol="scripts/n3_linux_leg/runner_protocol.py"
    .venv/bin/python "$protocol" write-signal \
        --out-dir "$N3_OUT_RUN" --phase network-ready \
        --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
        --booking-id "$N3_BOOKING_ID" >/dev/null 2>&1 || return 1
    .venv/bin/python "$protocol" wait-signal \
        --out-dir "$N3_CONTROL_DIR" --phase network-attached \
        --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
        --booking-id "$N3_BOOKING_ID" \
        --timeout-seconds 180 >/dev/null 2>&1
}

_n3_run_live_driver() {
    cd "$N3_REPO"
    PYTHONPATH=. .venv/bin/python scripts/n3_live_lifecycle_gate.py run \
        --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
        --booking-id "$N3_BOOKING_ID" \
        --preflight-report "tmp/router-rollout/v2-network/n3/$N3_RUN_ID/preflight/preflight.json" \
        --party-size 1 >/run/n3/live-result.json 2>/dev/null
}

_n3_copy_evidence() {
    local source="$N3_REPO/tmp/router-rollout/v2-network/n3/$N3_RUN_ID"
    [[ -d "$N3_OUT_RUN" && ! -L "$N3_OUT_RUN" ]] || return 1
    if [[ -e "$source" || -L "$source" ]]; then
        [[ -d "$source" && ! -L "$source" ]] || return 1
        cp -a "$source/." "$N3_OUT_RUN/" || return 1
    fi
    if find "$N3_OUT_RUN" -path '*/tmp/combat_capture*' -print -quit | grep -q .; then
        return 1
    fi
}

_n3_finish() {
    N3_EXIT_STATUS=$?
    trap - EXIT TERM INT
    set +e
    local started_at
    local finished_at
    local cleanup_status=0

    started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    if [[ -e "$N3_CONFIG_FILE" || -L "$N3_CONFIG_FILE" ]]; then
        rm -f -- "$N3_CONFIG_FILE" || cleanup_status=1
    fi
    if [[ -d "$N3_PRIVATE_DIR" && ! -L "$N3_PRIVATE_DIR" ]]; then
        rmdir "$N3_PRIVATE_DIR" 2>/dev/null || cleanup_status=1
    fi
    finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    _n3_record_step cleanup_minimal_config "$cleanup_status" "$started_at" "$finished_at" \
        || N3_EXIT_STATUS=1
    (( cleanup_status == 0 )) || N3_CLEANUP_FAILED=1

    started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    cleanup_status=0
    if (( N3_SEED_STARTED == 1 )) && [[ -e "$N3_SEEDED_CONFIG" || -L "$N3_SEEDED_CONFIG" ]]; then
        rm -f -- "$N3_SEEDED_CONFIG" || cleanup_status=1
    fi
    finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    _n3_record_step cleanup_seed_config "$cleanup_status" "$started_at" "$finished_at" \
        || N3_EXIT_STATUS=1
    (( cleanup_status == 0 )) || N3_CLEANUP_FAILED=1

    started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    cleanup_status=0
    if (( N3_LOCK_CREATED == 1 )); then
        cd "$N3_REPO" || cleanup_status=1
        if (( cleanup_status == 0 )); then
            PYTHONPATH=. .venv/bin/python scripts/n3_linux_leg/write_owner_lock.py \
                --release --run-id "$N3_RUN_ID" --sha "$N3_SHA" \
                --booking-id "$N3_BOOKING_ID" \
                --authorizing-ruling "$N3_AUTHORIZING_RULING" \
                --window-start "$N3_WINDOW_START" \
                --window-end "$N3_WINDOW_END" \
                --window-hours "$N3_WINDOW_HOURS" \
                --preflight-report "tmp/router-rollout/v2-network/n3/$N3_RUN_ID/preflight/preflight.json" \
                --confirm "$N3_CONFIRM" >/dev/null 2>&1 || cleanup_status=1
        fi
    fi
    finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    _n3_record_step cleanup_owner_lock "$cleanup_status" "$started_at" "$finished_at" \
        || N3_EXIT_STATUS=1
    (( cleanup_status == 0 )) || N3_CLEANUP_FAILED=1

    started_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    cleanup_status=0
    if [[ -n "$N3_OUT_RUN" && -d "$N3_OUT_RUN" && ! -L "$N3_OUT_RUN" ]]; then
        for identity_file in /run/n3/runtime-identity.json \
            /run/n3/image-identity.json /run/n3/companion-identity.json \
            /run/n3/player-identity.json; do
            if [[ -f "$identity_file" && ! -L "$identity_file" ]]; then
                cp -- "$identity_file" "$N3_OUT_RUN/" || cleanup_status=1
                chmod 600 "$N3_OUT_RUN/$(basename "$identity_file")" \
                    2>/dev/null || cleanup_status=1
            fi
        done
        _n3_copy_evidence || cleanup_status=1
        local preflight_snapshot="$N3_OUT_RUN/preflight-scan"
        if [[ "$N3_MODE" == "run" ]]; then
            if [[ -d "$preflight_snapshot" && ! -L "$preflight_snapshot" ]]; then
                rm -rf -- "$preflight_snapshot" || cleanup_status=1
            else
                cleanup_status=1
            fi
            if [[ -e "$preflight_snapshot" || -L "$preflight_snapshot" ]]; then
                cleanup_status=1
            fi
        fi
        finished_at="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        _n3_record_step evidence_copy "$cleanup_status" "$started_at" "$finished_at" \
            || N3_EXIT_STATUS=1
        printf '\n]\n' >> "$N3_STEPS_FILE" 2>/dev/null || N3_EXIT_STATUS=1
    fi
    (( cleanup_status == 0 )) || N3_CLEANUP_FAILED=1

    if (( N3_CLEANUP_FAILED != 0 )); then
        N3_EXIT_STATUS=1
        N3_FAILURE_REASON="cleanup_failed"
    fi
    if (( N3_EXIT_STATUS == 0 )); then
        printf 'N3 entrypoint: complete\n'
    else
        printf 'N3 entrypoint: %s\n' "$N3_FAILURE_REASON" >&2
    fi
    exit "$N3_EXIT_STATUS"
}

_n3_signal() {
    local status="$1"
    exit "$status"
}

_n3_main() {
    N3_MODE="${NEQ_N3_MODE:-}"
    N3_RUN_ID="${NEQ_N3_RUN_ID:-}"
    N3_SHA="${NEQ_N3_SHA:-}"
    N3_CONFIRM="${NEQ_N3_CONFIRM:-}"
    N3_AUTHORIZING_RULING="${NEQ_N3_AUTHORIZING_RULING:-}"
    N3_WINDOW_START="${NEQ_N3_WINDOW_START:-}"
    N3_WINDOW_END="${NEQ_N3_WINDOW_END:-}"
    N3_WINDOW_HOURS="${NEQ_N3_WINDOW_HOURS:-}"
    N3_GITDIR_REL="${NEQ_N3_GITDIR_REL:-}"
    if ! _n3_valid_mode_and_environment || ! _n3_valid_arguments "$@"; then
        printf 'N3 entrypoint: arguments_invalid\n' >&2
        return 64
    fi
    if [[ "$N3_MODE" == "run" ]]; then
        N3_BOOKING_ID="$2"
    fi
    N3_OUT_RUN="/out/$N3_RUN_ID"
    N3_STEPS_FILE="$N3_OUT_RUN/container-steps.json"
    if ! _n3_check_private_out; then
        printf 'N3 entrypoint: output_path_invalid\n' >&2
        return 64
    fi
    if [[ -e "$N3_STEPS_FILE" || -L "$N3_STEPS_FILE" ]]; then
        printf 'N3 entrypoint: output_exists\n' >&2
        return 64
    fi
    printf '[\n' > "$N3_STEPS_FILE"
    trap _n3_finish EXIT
    trap '_n3_signal 130' INT
    trap '_n3_signal 143' TERM

    _n3_step validation true
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 2; fi
    _n3_step source_checkout _n3_checkout_source
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
    _n3_step venv_relocation _n3_relocate_venv
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
    _n3_step runtime_identity _n3_capture_runtime_identity
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
    _n3_step config_generation _n3_generate_minimal_config
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
    _n3_step capture_seed _n3_seed_capture
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi

    if [[ "$N3_MODE" == "run" ]]; then
        _n3_step companion_install _n3_install_companion
        if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
        _n3_step companion_verify _n3_verify_companion
        if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
        _n3_step player_bundle_install _n3_install_player_bundle
        if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
        _n3_step player_bundle_verify _n3_verify_player_bundle
        if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
    fi

    _n3_step live_plan _n3_live_plan
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
    _n3_step websocket_precheck _n3_websocket_precheck
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
    _n3_step od6_preflight _n3_run_preflight
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
    _n3_step preflight_validation true

    _n3_step preflight_leak_check _n3_preflight_leak_check
    if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi

    if [[ "$N3_MODE" == "run" ]]; then
        _n3_step prebooking_handoff _n3_prebooking_handoff
        if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
        _n3_step owner_lock_write _n3_write_lock
        if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
        _n3_step owner_lock_verify _n3_verify_lock
        if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
        _n3_step network_handoff _n3_network_handoff
        if (( N3_LAST_STEP_STATUS != 0 )); then exit 3; fi
        _n3_step live_driver _n3_run_live_driver
        N3_EXIT_STATUS="$N3_LAST_STEP_STATUS"
        if (( N3_EXIT_STATUS != 0 )); then
            N3_FAILURE_REASON="live_driver_failed"
        fi
        exit "$N3_EXIT_STATUS"
    fi
    N3_EXIT_STATUS=0
    exit 0
}

if [[ "${NEQ_N3_ENTRYPOINT_SOURCE_ONLY:-0}" == "1" ]]; then
    return 0 2>/dev/null || exit 0
fi

_n3_main "$@"
