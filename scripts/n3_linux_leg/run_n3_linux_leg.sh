#!/bin/bash
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

set -euo pipefail
umask 077

run_scratch=""
final_evidence_dir=""
evidence_parent=""
ephemeral_secret_path=""
secret_path=""
container_id=""
container_created=0
host_argv_file=""
container_name=""
git_common_dir=""
gitdir_relative=""
coordination_dir=""
control_dir=""
network_connected=0
container_paused=0
network_pause_verified=0
network_setup_started=0
offline_network_name=""
online_network_name=""
offline_network_id=""
online_network_id=""
offline_network_removed=0
online_network_removed=0
run_networks_removed=0
host_capture_dir=""
preflight_stage_created=0

_n3_usage() {
    cat >&2 <<'EOF'
Usage:
  run_n3_linux_leg.sh build --run-id ID --sha SHA
  run_n3_linux_leg.sh rehearse --run-id ID --sha SHA --image-id ID [limits]
  run_n3_linux_leg.sh run --run-id ID --sha SHA --image-id ID --secret-file FILE \
    --companion-archive FILE --companion-sums FILE \
    --player-bundle FILE --player-bundle-sidecar FILE --booking-id ID \
    --authorizing-ruling RULING --window-start UTC --window-end UTC \
    --window-hours 1..3 --confirm LINUX-N3-ID-SHA12 [limits]
  run_n3_linux_leg.sh verify-evidence --evidence DIR_OR_TAR [--secret-file FILE] \
    [--install-attestation FILE]

Limits: --memory 4g --cpus 2 --work-size 3g --watchdog-seconds 5400
EOF
}

_n3_fail() {
    printf 'FAIL: %s\n' "$1" >&2
    exit "${2:-2}"
}

_n3_valid_id() {
    [[ "$1" =~ ^n3-[a-z0-9][a-z0-9-]{0,36}$ ]]
}

_n3_valid_sha() {
    [[ "$1" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]]
}

_n3_valid_image_id() {
    [[ "$1" =~ ^sha256:[0-9a-f]{64}$ ]]
}

_n3_valid_size() {
    [[ "$1" =~ ^[1-9][0-9]*[mMgG]$ ]]
}

_n3_valid_cpu() {
    [[ "$1" =~ ^[1-9][0-9]*(\.[0-9]+)?$ ]]
}

_n3_work_fits_memory() {
    python3 - "$work_size" "$memory" <<'PY'
import re
import sys

def amount(value):
    match = re.fullmatch(r"([1-9][0-9]*)([mMgG])", value)
    if match is None:
        raise SystemExit(1)
    number = int(match.group(1))
    unit = match.group(2).lower()
    return number * (1024 ** (2 if unit == "m" else 3))

raise SystemExit(0 if amount(sys.argv[1]) < amount(sys.argv[2]) else 1)
PY
}

_n3_is_private_owned_dir() {
    python3 - "$1" <<'PY'
import os
import stat
import sys

try:
    info = os.lstat(sys.argv[1])
except OSError:
    raise SystemExit(1)
if (
    not stat.S_ISDIR(info.st_mode)
    or info.st_uid != os.getuid()
    or stat.S_IMODE(info.st_mode) != 0o700
):
    raise SystemExit(1)
PY
}

_n3_prepare_private_dir() {
    local path="$1"
    if [[ -e "$path" || -L "$path" ]]; then
        _n3_is_private_owned_dir "$path" || _n3_fail "scratch_directory_unsafe"
    else
        mkdir -m 700 "$path" || _n3_fail "scratch_directory_create_failed"
    fi
}

_n3_prepare_evidence_parent() {
    python3 - "$repo_root" <<'PY' || _n3_fail "evidence_parent_unsafe"
import os
import stat
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve(strict=True)
directories = (
    root / "tmp",
    root / "tmp/router-rollout",
    root / "tmp/router-rollout/v2-network",
    root / "tmp/router-rollout/v2-network/n3",
)
for index, directory in enumerate(directories):
    try:
        info = directory.lstat()
    except FileNotFoundError:
        os.mkdir(directory, 0o700)
        info = directory.lstat()
    if (
        stat.S_ISLNK(info.st_mode)
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) & 0o022
    ):
        raise SystemExit(1)
    if index == len(directories) - 1 and stat.S_IMODE(info.st_mode) != 0o700:
        os.chmod(directory, 0o700)
        info = directory.lstat()
        if stat.S_IMODE(info.st_mode) != 0o700:
            raise SystemExit(1)
PY
}

_n3_host_uname() {
    local field="$1"
    if [[ -n "${NEQ_N3_TEST_UNAME:-}" ]]; then
        local marker="$repo_root/tmp/n3-linux-leg-test-mode"
        if [[ ! -f "$marker" || -L "$marker" ]]; then
            _n3_fail "test_uname_override_refused"
        fi
        python3 - "$marker" <<'PY' || _n3_fail "test_uname_override_refused"
import os
import stat
import sys
from pathlib import Path

path = Path(sys.argv[1])
info = path.lstat()
if (
    not stat.S_ISREG(info.st_mode)
    or info.st_uid != os.getuid()
    or stat.S_IMODE(info.st_mode) != 0o600
    or path.read_text(encoding="ascii") != "N3-LINUX-LEG-UNIT-TEST-ONLY\n"
):
    raise SystemExit(1)
PY
        local test_system
        local test_machine
        IFS='|' read -r test_system test_machine <<< "$NEQ_N3_TEST_UNAME"
        case "$field" in
            -s) printf '%s\n' "$test_system" ;;
            -m) printf '%s\n' "$test_machine" ;;
            -r) printf '%s\n' "test-kernel" ;;
            *) _n3_fail "test_uname_field_invalid" ;;
        esac
        return
    fi
    /usr/bin/uname "$field"
}

_n3_record_docker_command() {
    local arg
    printf 'docker' >> "$host_argv_file"
    for arg in "$@"; do
        printf ' %q' "$arg" >> "$host_argv_file"
    done
    printf '\n' >> "$host_argv_file"
}

_n3_docker() {
    _n3_record_docker_command "$@"
    docker "$@"
}

_n3_container_network_name() {
    if [[ "$operation" == "run" ]]; then
        [[ -n "$offline_network_name" ]] || return 1
        printf '%s' "$offline_network_name"
    else
        printf 'none'
    fi
}

_n3_create_run_networks() {
    local output_run="$1"
    local captures="$output_run/host-captures"
    local existing="$captures/networks-before.txt"
    local offline_create="$captures/network-create-offline.txt"
    local online_create="$captures/network-create-online.txt"
    local offline_inspect="$captures/network-inspect-offline.json"
    local online_inspect="$captures/network-inspect-online.json"

    [[ "$operation" == "run" ]] || return 0
    offline_network_name="neq-n3-${run_id}-offline"
    online_network_name="neq-n3-${run_id}-online"
    _n3_docker network ls --filter "label=neq.n3.run=$run_id" \
        --format '{{.Name}}' > "$existing" 2>&1 || return 1
    [[ ! -s "$existing" ]] || return 1
    network_setup_started=1

    _n3_docker network create --driver bridge --internal \
        --label "neq.n3.run=$run_id" --label "neq.n3.role=offline" \
        "$offline_network_name" > "$offline_create" 2>&1 || return 1
    offline_network_id="$(cat "$offline_create")" || return 1
    [[ "$offline_network_id" =~ ^[0-9a-f]{64}$ ]] || return 1
    _n3_docker network inspect "$offline_network_name" \
        > "$offline_inspect" 2>&1 || return 1
    python3 "$script_dir/runner_protocol.py" verify-run-network-inspect \
        --path "$offline_inspect" --run-id "$run_id" --role offline \
        --network-id "$offline_network_id" >/dev/null 2>&1 || return 1

    _n3_docker network create --driver bridge \
        --label "neq.n3.run=$run_id" --label "neq.n3.role=online" \
        "$online_network_name" > "$online_create" 2>&1 || return 1
    online_network_id="$(cat "$online_create")" || return 1
    [[ "$online_network_id" =~ ^[0-9a-f]{64}$ ]] || return 1
    _n3_docker network inspect "$online_network_name" \
        > "$online_inspect" 2>&1 || return 1
    python3 "$script_dir/runner_protocol.py" verify-run-network-inspect \
        --path "$online_inspect" --run-id "$run_id" --role online \
        --network-id "$online_network_id" >/dev/null 2>&1 || return 1
}

_n3_verify_initial_run_network() {
    local inspect_file="$1"
    python3 "$script_dir/runner_protocol.py" verify-network-inspect \
        --path "$inspect_file" --phase initial --run-id "$run_id" \
        --offline-id "$offline_network_id" --online-id "$online_network_id" \
        >/dev/null 2>&1
}

_n3_remove_run_networks() {
    local captures="$1"
    local require_pair="$2"
    local listed="$captures/networks-by-run-label-before-remove.txt"
    local after="$captures/networks-by-run-label-after-remove.txt"
    local offline_inspect="$captures/network-inspect-offline-before-remove.json"
    local online_inspect="$captures/network-inspect-online-before-remove.json"
    local offline_absent="$captures/network-ls-offline-after-remove.txt"
    local online_absent="$captures/network-ls-online-after-remove.txt"
    local network_name
    local offline_seen=0
    local online_seen=0

    _n3_docker network ls --filter "label=neq.n3.run=$run_id" \
        --format '{{.Name}}' > "$listed" 2>&1 || return 1
    while IFS= read -r network_name || [[ -n "$network_name" ]]; do
        [[ -n "$network_name" ]] || return 1
        case "$network_name" in
            "$offline_network_name")
                (( offline_seen == 0 )) || return 1
                offline_seen=1
                _n3_docker network inspect "$network_name" \
                    > "$offline_inspect" 2>&1 || return 1
                python3 "$script_dir/runner_protocol.py" \
                    verify-run-network-inspect --path "$offline_inspect" \
                    --run-id "$run_id" --role offline \
                    --network-id "$offline_network_id" >/dev/null 2>&1 \
                    || return 1
                _n3_docker network rm "$network_name" \
                    > "$captures/network-remove-offline.txt" 2>&1 || return 1
                ;;
            "$online_network_name")
                (( online_seen == 0 )) || return 1
                online_seen=1
                _n3_docker network inspect "$network_name" \
                    > "$online_inspect" 2>&1 || return 1
                python3 "$script_dir/runner_protocol.py" \
                    verify-run-network-inspect --path "$online_inspect" \
                    --run-id "$run_id" --role online \
                    --network-id "$online_network_id" >/dev/null 2>&1 \
                    || return 1
                _n3_docker network rm "$network_name" \
                    > "$captures/network-remove-online.txt" 2>&1 || return 1
                ;;
            *)
                return 1
                ;;
        esac
    done < "$listed"
    if [[ "$require_pair" == "1" ]]; then
        (( offline_seen == 1 && online_seen == 1 )) || return 1
    fi

    _n3_docker network ls --filter "label=neq.n3.run=$run_id" \
        --format '{{.Name}}' > "$after" 2>&1 || return 1
    [[ ! -s "$after" ]] || return 1
    _n3_docker network ls --filter "name=^${offline_network_name}$" \
        --format '{{.Name}}' > "$offline_absent" 2>&1 || return 1
    [[ ! -s "$offline_absent" ]] || return 1
    _n3_docker network ls --filter "name=^${online_network_name}$" \
        --format '{{.Name}}' > "$online_absent" 2>&1 || return 1
    [[ ! -s "$online_absent" ]] || return 1
    offline_network_removed=1
    online_network_removed=1
    run_networks_removed=1
    network_setup_started=0
}

_n3_host_cleanup() {
    local status=$?
    local cleanup_failed=0
    trap - EXIT INT TERM
    set +e
    if (( container_created == 1 )) && [[ -n "$container_id" ]]; then
        _n3_abort_handoff >/dev/null 2>&1 || cleanup_failed=1
        if [[ -n "$host_argv_file" ]]; then
            _n3_docker stop --time 30 "$container_id" >/dev/null 2>&1
            if (( $? != 0 )); then
                _n3_docker kill "$container_id" >/dev/null 2>&1
            fi
            if _n3_docker rm -v "$container_id" >/dev/null 2>&1; then
                container_created=0
            else
                cleanup_failed=1
            fi
        else
            docker stop --time 30 "$container_id" >/dev/null 2>&1
            if (( $? != 0 )); then
                docker kill "$container_id" >/dev/null 2>&1
            fi
            if docker rm -v "$container_id" >/dev/null 2>&1; then
                container_created=0
            else
                cleanup_failed=1
            fi
        fi
    fi
    if (( network_setup_started == 1 && container_created == 0 )); then
        if [[ -n "$host_capture_dir" ]]; then
            _n3_remove_run_networks "$host_capture_dir" 0 || cleanup_failed=1
        else
            cleanup_failed=1
        fi
    elif (( network_setup_started == 1 )); then
        cleanup_failed=1
    fi
    if [[ -n "$ephemeral_secret_path" && "$container_created" == "0" ]]; then
        if [[ -f "$ephemeral_secret_path" && ! -L "$ephemeral_secret_path" ]]; then
            rm -f -- "$ephemeral_secret_path" || cleanup_failed=1
        fi
        if [[ -e "$ephemeral_secret_path" || -L "$ephemeral_secret_path" ]]; then
            cleanup_failed=1
        fi
    fi
    if (( preflight_stage_created == 1 )); then
        _n3_remove_preflight_stage || cleanup_failed=1
    fi
    if [[ -n "$run_scratch" && -e "$run_scratch" \
        && "$container_created" == "0" ]]; then
        if _n3_is_private_owned_dir "$run_scratch"; then
            rm -rf -- "$run_scratch" || cleanup_failed=1
        else
            cleanup_failed=1
        fi
        if [[ -e "$run_scratch" || -L "$run_scratch" ]]; then
            cleanup_failed=1
        fi
    fi
    if [[ "$container_created" != "0" ]]; then
        cleanup_failed=1
    fi
    if (( cleanup_failed != 0 )); then
        printf 'FAIL: runner_cleanup_failed\n' >&2
        if (( status == 0 )); then
            status=3
        fi
    fi
    exit "$status"
}

trap _n3_host_cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

_n3_git() {
    git -c "safe.directory=$repo_root" -C "$repo_root" "$@"
}

_n3_validate_workspace() {
    local head
    local status
    head="$(_n3_git rev-parse --verify HEAD 2>/dev/null)" \
        || _n3_fail "git_head_unavailable"
    [[ "$head" == "$sha" ]] || _n3_fail "sha_mismatch"
    status="$(_n3_git status --porcelain --untracked-files=all 2>/dev/null)" \
        || _n3_fail "git_status_unavailable"
    [[ -z "$status" ]] || _n3_fail "worktree_dirty"
}

_n3_validate_secret_file() {
    python3 - "$secret_file" "$repo_root" <<'PY'
import os
import stat
import sys
from pathlib import Path

candidate = Path(sys.argv[1]).expanduser()
root = Path(sys.argv[2]).resolve(strict=True)
try:
    before = candidate.lstat()
    real = candidate.resolve(strict=True)
except (OSError, RuntimeError, ValueError):
    raise SystemExit(1)
if (
    stat.S_ISLNK(before.st_mode)
    or not stat.S_ISREG(before.st_mode)
    or before.st_uid != os.getuid()
    or stat.S_IMODE(before.st_mode) != 0o600
    or before.st_size <= 0
    or real == root
):
    raise SystemExit(1)
try:
    real.relative_to(root)
except ValueError:
    pass
else:
    raise SystemExit(1)
if "," in str(real) or "\n" in str(real) or "\r" in str(real):
    raise SystemExit(1)
print(real)
PY
}

_n3_validate_private_input() {
    python3 - "$1" "${2:-0}" "${3:-}" <<'PY'
import os
import stat
import sys
from pathlib import Path

candidate = Path(sys.argv[1]).expanduser()
require_absolute = sys.argv[2] == "1"
try:
    checkout = Path(sys.argv[3]).resolve(strict=True)
    before = candidate.lstat()
    real = candidate.resolve(strict=True)
except (OSError, RuntimeError, ValueError):
    raise SystemExit(1)
try:
    real.relative_to(checkout)
except ValueError:
    pass
else:
    raise SystemExit(1)
if (
    (require_absolute and not candidate.is_absolute())
    or
    stat.S_ISLNK(before.st_mode)
    or not stat.S_ISREG(before.st_mode)
    or before.st_uid != os.getuid()
    or stat.S_IMODE(before.st_mode) != 0o600
    or before.st_size <= 0
    or "," in str(real)
    or "\n" in str(real)
    or "\r" in str(real)
):
    raise SystemExit(1)
print(real)
PY
}

_n3_prepare_git_mount() {
    local common_value
    local gitdir_value
    common_value="$(_n3_git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" \
        || _n3_fail "git_common_dir_unavailable"
    gitdir_value="$(_n3_git rev-parse --absolute-git-dir 2>/dev/null)" \
        || _n3_fail "git_worktree_dir_unavailable"
    local result
    result="$(python3 - "$common_value" "$gitdir_value" <<'PY'
import os
import stat
import sys
from pathlib import Path

common = Path(sys.argv[1])
gitdir = Path(sys.argv[2])
try:
    common_real = common.resolve(strict=True)
    gitdir_real = gitdir.resolve(strict=True)
    common_info = common_real.lstat()
    gitdir_info = gitdir_real.lstat()
    relative = gitdir_real.relative_to(common_real)
except (OSError, RuntimeError, ValueError):
    raise SystemExit(1)
if (
    common.is_symlink()
    or gitdir.is_symlink()
    or not stat.S_ISDIR(common_info.st_mode)
    or not stat.S_ISDIR(gitdir_info.st_mode)
    or common_info.st_uid != os.getuid()
    or gitdir_info.st_uid != os.getuid()
):
    raise SystemExit(1)
relative_text = relative.as_posix() or "."
if (
    any(part in {"", ".", ".."} for part in relative.parts)
    or any(character in str(common_real) for character in ",|\n\r")
    or any(character in relative_text for character in ",|\n\r")
):
    raise SystemExit(1)
coordination = common_real / "neq-coordination"
try:
    info = coordination.lstat()
except FileNotFoundError:
    os.mkdir(coordination, 0o700)
    info = coordination.lstat()
if (
    stat.S_ISLNK(info.st_mode)
    or not stat.S_ISDIR(info.st_mode)
    or info.st_uid != os.getuid()
    or stat.S_IMODE(info.st_mode) != 0o700
):
    raise SystemExit(1)
print(str(common_real) + "|" + relative_text + "|" + str(coordination))
PY
    )" || _n3_fail "git_coordination_mount_invalid"
    IFS='|' read -r git_common_dir gitdir_relative coordination_dir <<< "$result"
    [[ -n "$git_common_dir" && -n "$gitdir_relative" && -n "$coordination_dir" ]] \
        || _n3_fail "git_coordination_mount_invalid"
}

_n3_make_source_snapshot() {
    local source_dir="$1"
    mkdir -m 700 "$source_dir" || return 1
    git init --bare --quiet "$source_dir/repository.git" >/dev/null 2>&1 || return 1
    git -c "safe.directory=$repo_root" \
        --git-dir="$source_dir/repository.git" fetch --quiet --depth=1 \
        --no-tags --no-recurse-submodules "$repo_root" "$sha" \
        >/dev/null 2>&1 || return 1
    git --git-dir="$source_dir/repository.git" update-ref \
        refs/heads/n3-source "$sha" >/dev/null 2>&1 || return 1
    git --git-dir="$source_dir/repository.git" symbolic-ref HEAD \
        refs/heads/n3-source >/dev/null 2>&1 || return 1
    [[ "$(git --git-dir="$source_dir/repository.git" rev-parse HEAD 2>/dev/null)" == "$sha" ]] \
        || return 1
    if [[ -n "$(git --git-dir="$source_dir/repository.git" ls-tree -r --name-only "$sha" -- config.py 2>/dev/null)" ]]; then
        return 1
    fi
}

_n3_read_docker_info() {
    local output="$1"
    _n3_docker info --format '{{.OperatingSystem}}|{{.Architecture}}|{{.KernelVersion}}' \
        > "$output" 2>/dev/null || return 1
    IFS='|' read -r docker_os docker_arch docker_kernel < "$output" || return 1
    [[ -n "$docker_os" && -n "$docker_arch" && -n "$docker_kernel" ]]
}

_n3_native_linux_host() {
    [[ "$host_system" == "Linux" ]] || _n3_fail "native_linux_host_required"
    [[ "$host_machine" == "aarch64" || "$host_machine" == "arm64" ]] \
        || _n3_fail "native_linux_arm64_required"
    [[ "$docker_arch" == "aarch64" || "$docker_arch" == "arm64" ]] \
        || _n3_fail "docker_architecture_mismatch"
    [[ "$docker_kernel" == "$host_kernel" ]] \
        || _n3_fail "docker_kernel_not_native"
    if [[ "$docker_os" =~ [Dd]ocker[[:space:]]+[Dd]esktop|[Cc]olima|[Oo]rb[Ss]tack|[Ll]ima|[Ww][Ss][Ll]|[Qq][Ee][Mm][Uu]|[Pp]odman ]]; then
        _n3_fail "docker_non_native_runtime"
    fi
}

_n3_check_image() {
    local output="$1"
    _n3_docker image inspect \
        --format '{{.Id}}|{{.Os}}|{{.Architecture}}' "$image_id" \
        > "$output" 2>/dev/null || return 1
    IFS='|' read -r actual_id image_os image_arch < "$output" || return 1
    _n3_valid_image_id "$actual_id" || return 1
    [[ "$actual_id" == "$image_id" && "$image_os" == "linux" && "$image_arch" == "arm64" ]]
}

_n3_read_recorded_image_id() {
    local image_record="$repo_root/tmp/n3-linux-leg/$sha12/image-id.txt"
    [[ -f "$image_record" && ! -L "$image_record" ]] || _n3_fail "built_image_id_missing"
    python3 - "$image_record" "$image_id" <<'PY' || _n3_fail "image_id_mismatch"
import os
import stat
import sys
from pathlib import Path

path = Path(sys.argv[1])
info = path.lstat()
value = path.read_text(encoding="ascii").strip()
if (
    not stat.S_ISREG(info.st_mode)
    or info.st_uid != os.getuid()
    or stat.S_IMODE(info.st_mode) != 0o600
    or value != sys.argv[2]
):
    raise SystemExit(1)
PY
}

_n3_write_image_id() {
    local parent="$repo_root/tmp/n3-linux-leg/$sha12"
    _n3_prepare_private_dir "$parent"
    local temporary="$parent/image-id.txt.tmp.$$"
    printf '%s\n' "$image_id" > "$temporary"
    chmod 600 "$temporary"
    mv -f -- "$temporary" "$parent/image-id.txt"
}

_n3_create_dummy_secret() {
    local path="$1"
    python3 - "$path" <<'PY'
import os
import secrets
import string
import sys

alphabet = string.ascii_letters + string.digits
secret = "sk-or-v1-" + "".join(secrets.choice(alphabet) for _ in range(40))
descriptor = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(descriptor, "w", encoding="ascii") as stream:
    stream.write(secret)
    stream.flush()
    os.fsync(stream.fileno())
PY
}

_n3_stage_secret() {
    local parent="$run_scratch/secret"
    mkdir -m 700 "$parent" || return 1
    secret_path="$parent/provider_key"
    ephemeral_secret_path="$secret_path"
    python3 "$script_dir/runner_protocol.py" stage-secret \
        --source "$secret_file" --destination "$secret_path" \
        >/dev/null 2>&1
}

_n3_capture_metadata() {
    local image_info="$1"
    if ! _n3_check_image "$image_info"; then
        return 1
    fi
}

_n3_protocol() {
    python3 "$script_dir/runner_protocol.py" "$@" >/dev/null 2>&1
}

_n3_scan_output() {
    local output_run="$1"
    local report="$2"
    local retained="$3"
    local extra_scan="${4:-}"
    local scan_status=0
    local -a scan_command=(
        python3 "$script_dir/leak_check.py"
        --secret-file "$secret_path" \
        --scan "$output_run" \
        --scan "$control_dir"
    )
    if [[ -n "$extra_scan" ]]; then
        scan_command+=(--scan "$extra_scan")
    fi
    scan_command+=(--out "$report")
    "${scan_command[@]}" >/dev/null 2>&1 || scan_status=$?
    if [[ -f "$report" && ! -L "$report" ]]; then
        cp -- "$report" "$output_run/host-captures/$retained" || return 1
        chmod 600 "$output_run/host-captures/$retained" || return 1
    else
        return 1
    fi
    (( scan_status == 0 ))
}

_n3_approve_prebooking() {
    local output_run="$1"
    local report="$run_scratch/prebooking-leak-check.json"
    local preflight_report="$output_run/preflight-scan/preflight/preflight.json"
    local host_preflight_report="$run_scratch/preflight-report.json"
    _n3_protocol copy-private \
        --source "$preflight_report" --destination "$host_preflight_report" \
        || return 1
    _n3_protocol verify-signal \
        --out-dir "$output_run" --phase prebooking-ready \
        --run-id "$run_id" --sha "$sha" \
        --preflight-report "$host_preflight_report" || return 1
    [[ ! -e "$coordination_dir/live-window.lock" \
        && ! -L "$coordination_dir/live-window.lock" ]] || return 1
    _n3_scan_output "$output_run" "$report" "prebooking-leak-check.json" \
        "$host_preflight_report" \
        || return 1
    [[ ! -e "$coordination_dir/live-window.lock" \
        && ! -L "$coordination_dir/live-window.lock" ]] || return 1
    _n3_protocol write-signal \
        --out-dir "$control_dir" --phase prebooking-approved \
        --run-id "$run_id" --sha "$sha" \
        --preflight-report "$host_preflight_report"
}

_n3_stage_host_preflight() {
    local output_run="$1"
    local source="$run_scratch/preflight-report.json"
    [[ -f "$output_run/preflight-scan/preflight/preflight.json" \
        && ! -L "$output_run/preflight-scan/preflight/preflight.json" ]] || return 1
    [[ -f "$source" && ! -L "$source" ]] || return 1
    [[ ! -e "$final_evidence_dir" && ! -L "$final_evidence_dir" ]] || return 1
    mkdir -m 700 "$final_evidence_dir" || return 1
    preflight_stage_created=1
    mkdir -m 700 "$final_evidence_dir/preflight" || return 1
    python3 "$script_dir/runner_protocol.py" copy-private \
        --source "$source" \
        --destination "$final_evidence_dir/preflight/preflight.json" \
        >/dev/null 2>&1
}

_n3_remove_preflight_stage() {
    (( preflight_stage_created == 1 )) || return 0
    if [[ -d "$final_evidence_dir" && ! -L "$final_evidence_dir" ]] \
        && _n3_is_private_owned_dir "$final_evidence_dir"; then
        if [[ -d "$final_evidence_dir/preflight" \
            && ! -L "$final_evidence_dir/preflight" ]]; then
            if [[ -f "$final_evidence_dir/preflight/preflight.json" \
                && ! -L "$final_evidence_dir/preflight/preflight.json" ]]; then
                rm -f -- "$final_evidence_dir/preflight/preflight.json" || return 1
            fi
            rmdir "$final_evidence_dir/preflight" || return 1
        fi
        rmdir "$final_evidence_dir" || return 1
    elif [[ -e "$final_evidence_dir" || -L "$final_evidence_dir" ]]; then
        return 1
    fi
    [[ ! -e "$final_evidence_dir" && ! -L "$final_evidence_dir" ]] || return 1
    preflight_stage_created=0
}

_n3_verify_host_owner_lock() {
    local output_run="$1"
    local preflight_report="$run_scratch/preflight-report.json"
    local verify_status=0
    _n3_protocol verify-signal \
        --out-dir "$output_run" --phase prebooking-ready \
        --run-id "$run_id" --sha "$sha" \
        --preflight-report "$preflight_report" || return 1
    _n3_protocol verify-signal \
        --out-dir "$control_dir" --phase prebooking-approved \
        --run-id "$run_id" --sha "$sha" \
        --preflight-report "$preflight_report" || return 1
    _n3_stage_host_preflight "$output_run" || return 1
    (
        cd "$repo_root" || exit 1
        PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1 .venv/bin/python \
            scripts/n3_linux_leg/write_owner_lock.py \
            --verify-lock-record --root "$repo_root" \
            --run-id "$run_id" --sha "$sha" \
            --booking-id "$booking_id" \
            --authorizing-ruling "$authorizing_ruling" \
            --window-start "$window_start" --window-end "$window_end" \
            --window-hours "$window_hours" \
            --preflight-report \
            "tmp/router-rollout/v2-network/n3/$run_id/preflight/preflight.json" \
            --confirm "$confirm" >/dev/null 2>&1
    ) || verify_status=$?
    _n3_remove_preflight_stage || verify_status=1
    (( verify_status == 0 ))
}

_n3_attach_live_network() {
    local output_run="$1"
    local connected_inspect="$output_run/host-captures/container-inspect-with-both-networks.json"
    local online_only_inspect="$output_run/host-captures/container-inspect-online-only.json"
    local report="$run_scratch/pre-live-leak-check.json"
    _n3_protocol verify-signal \
        --out-dir "$output_run" --phase network-ready \
        --run-id "$run_id" --sha "$sha" --booking-id "$booking_id" \
        || return 1
    _n3_verify_host_owner_lock "$output_run" || return 1
    _n3_docker pause "$container_id" >/dev/null 2>&1 || return 1
    container_paused=1
    _n3_docker network connect "$online_network_name" "$container_id" \
        > "$output_run/host-captures/network-connect-online.txt" 2>&1 || return 1
    network_connected=1
    _n3_docker inspect "$container_id" > "$connected_inspect" 2>&1 || return 1
    python3 "$script_dir/runner_protocol.py" verify-network-inspect \
        --path "$connected_inspect" --phase connected --run-id "$run_id" \
        --offline-id "$offline_network_id" --online-id "$online_network_id" \
        >/dev/null 2>&1 || return 1
    _n3_docker network disconnect "$offline_network_name" "$container_id" \
        > "$output_run/host-captures/network-disconnect-offline.txt" \
        2>&1 || return 1
    _n3_docker inspect "$container_id" > "$online_only_inspect" 2>&1 \
        || return 1
    python3 "$script_dir/runner_protocol.py" verify-network-inspect \
        --path "$online_only_inspect" --phase online-only --run-id "$run_id" \
        --offline-id "$offline_network_id" --online-id "$online_network_id" \
        >/dev/null 2>&1 || return 1
    _n3_scan_output "$output_run" "$report" "pre-live-leak-check.json" \
        "$run_scratch/preflight-report.json" \
        || return 1
    _n3_protocol write-signal \
        --out-dir "$control_dir" --phase network-attached \
        --run-id "$run_id" --sha "$sha" --booking-id "$booking_id" \
        || return 1
    _n3_docker unpause "$container_id" >/dev/null 2>&1 || return 1
    container_paused=0
    network_pause_verified=1
}

_n3_copy_control_evidence() {
    local phase
    for phase in prebooking-approved network-attached; do
        local source="$control_dir/$phase.json"
        if [[ -e "$source" || -L "$source" ]]; then
            python3 "$script_dir/runner_protocol.py" copy-private \
                --source "$source" --destination "$output_run/$phase.json" \
                >/dev/null 2>&1 || return 1
        fi
    done
}

_n3_verify_runner_handoffs() {
    local output_run="$1"
    local preflight_report="$output_run/preflight/preflight.json"
    local phase
    for phase in prebooking-ready prebooking-approved; do
        _n3_protocol verify-signal \
            --out-dir "$output_run" --phase "$phase" \
            --run-id "$run_id" --sha "$sha" \
            --preflight-report "$preflight_report" || return 1
    done
    _n3_protocol verify-signal \
        --out-dir "$output_run" --phase network-ready \
        --run-id "$run_id" --sha "$sha" --booking-id "$booking_id" \
        || return 1
    _n3_protocol verify-signal \
        --out-dir "$output_run" --phase network-attached \
        --run-id "$run_id" --sha "$sha" --booking-id "$booking_id"
}

_n3_abort_handoff() {
    if (( network_connected == 1 )); then
        if _n3_docker network disconnect "$online_network_name" "$container_id" \
            >/dev/null 2>&1; then
            network_connected=0
        else
            _n3_docker kill "$container_id" >/dev/null 2>&1 || true
            return 1
        fi
    fi
    if (( container_paused == 1 )); then
        _n3_docker unpause "$container_id" >/dev/null 2>&1 || return 1
        container_paused=0
    fi
}

_n3_quarantine() {
    local source_dir="$1"
    local reason="$2"
    local timestamp
    timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
    local quarantine="$evidence_parent/$run_id.QUARANTINED-$timestamp"
    if [[ -e "$quarantine" || -L "$quarantine" ]]; then
        _n3_fail "quarantine_path_exists" 3
    fi
    printf '{"result":"FAIL","reason":"%s","closed_reasons":["%s"]}\n' \
        "$reason" "$reason" > "$source_dir/leak-check.json"
    chmod 600 "$source_dir/leak-check.json"
    mv -- "$source_dir" "$quarantine" || _n3_fail "quarantine_failed" 3
    if [[ "$host_capture_dir" == "$source_dir/host-captures" ]]; then
        host_capture_dir="$quarantine/host-captures"
    fi
    printf 'FAIL: %s\n' "$reason" >&2
    exit 3
}

_n3_run_container() {
    local mode="$1"
    local booking_id="$2"
    container_name="neq-n3-linux-$run_id"
    local source_snapshot="$run_scratch/source/repository.git"
    local out_dir="$run_scratch/out"
    local output_run="$out_dir/$run_id"
    local host_uid
    local host_gid
    local create_output="$run_scratch/container-id.txt"
    local inspect_file="$output_run/host-captures/container-inspect.json"
    local logs_file="$output_run/host-captures/container.log"
    local image_info="$output_run/host-captures/image-inspect-before.txt"
    local wait_file="$run_scratch/wait-code.txt"
    local wait_result="$run_scratch/wait-result.txt"
    local wait_temp="$run_scratch/wait-result.tmp"
    local docker_status=125
    local container_status=125
    local watchdog_hit=0
    local capture_failed=0
    local postcheck_failed=0
    local container_removed=0
    local image_unchanged=0
    local image_after="$output_run/host-captures/image-inspect-after.txt"
    local ps_file="$output_run/host-captures/container-postcheck.txt"
    local history_file="$output_run/host-captures/image-history.txt"
    local history_after="$output_run/host-captures/image-history-after.txt"
    local image_json_before="$output_run/host-captures/image-inspect-before.json"
    local image_json_after="$output_run/host-captures/image-inspect-after.json"
    local docker_info_file="$output_run/host-captures/docker-info.txt"
    local initial_network
    local wait_pid=""
    local elapsed_start
    local wait_rc
    local status_value
    local gate_failure=""
    local prebooking_approved=0
    local network_handoff_done=0
    local pre_start_leak_scan=0

    host_uid="$(id -u)" || _n3_fail "host_uid_unavailable"
    host_gid="$(id -g)" || _n3_fail "host_gid_unavailable"
    [[ "$host_uid" =~ ^[0-9]+$ && "$host_gid" =~ ^[0-9]+$ ]] \
        || _n3_fail "host_identity_invalid"

    mkdir -m 700 "$run_scratch/out" || _n3_fail "evidence_staging_create_failed"
    mkdir -m 700 "$output_run" || _n3_fail "evidence_staging_create_failed"
    mkdir -m 700 "$output_run/host-captures" \
        || _n3_fail "evidence_staging_create_failed"
    host_argv_file="$output_run/host-captures/host-argv.txt"
    host_capture_dir="$output_run/host-captures"
    : > "$host_argv_file"
    chmod 600 "$host_argv_file"

    if ! _n3_capture_metadata "$image_info"; then
        capture_failed=1
    fi
    _n3_docker info --format '{{.OperatingSystem}}|{{.Architecture}}|{{.KernelVersion}}' \
        > "$docker_info_file" 2>/dev/null || capture_failed=1
    _n3_docker image inspect "$image_id" > "$image_json_before" 2>&1 \
        || capture_failed=1
    _n3_docker history --no-trunc "$image_id" > "$history_file" 2>&1 \
        || capture_failed=1
    if (( capture_failed == 0 )); then
        IFS='|' read -r docker_os docker_arch docker_kernel < "$docker_info_file" \
            || capture_failed=1
    fi
    if [[ "$mode" == "run" ]]; then
        _n3_native_linux_host
    fi

    _n3_prepare_git_mount

    if ! _n3_make_source_snapshot "$run_scratch/source"; then
        _n3_fail "source_snapshot_failed"
    fi

    if [[ "$mode" == "run" ]]; then
        _n3_create_run_networks "$output_run" \
            || _n3_fail "run_network_setup_failed"
    fi
    initial_network="$(_n3_container_network_name)" \
        || _n3_fail "container_network_selection_failed"

    local -a create_command=(
        create
        --name "$container_name" \
        --label "neq.n3.run=$run_id" \
        --platform linux/arm64 \
        --init \
        --read-only \
        --cap-drop=ALL \
        --security-opt=no-new-privileges \
        --pids-limit 512 \
        --memory "$memory" \
        --cpus "$cpus" \
        --user "$host_uid:$host_gid" \
        --network "$initial_network" \
        --tmpfs "/work:rw,exec,nosuid,nodev,mode=0700,uid=$host_uid,gid=$host_gid,size=$work_size" \
        --tmpfs "/run/n3:rw,mode=0700,uid=$host_uid,gid=$host_gid,size=8m,nosuid,nodev" \
        --mount "type=bind,source=$source_snapshot,target=/src,readonly" \
        --mount "type=bind,source=$git_common_dir,target=/git-common,readonly" \
        --mount "type=bind,source=$coordination_dir,target=/git-common/neq-coordination" \
        --mount "type=bind,source=$secret_path,target=/run/secrets/provider_key,readonly" \
        --mount "type=bind,source=$out_dir,target=/out" \
        --mount "type=bind,source=$output_run/host-captures,target=/out/$run_id/host-captures,readonly" \
        --mount "type=bind,source=$control_dir,target=/run/n3-control,readonly" \
        --env "NEQ_N3_MODE=$mode" \
        --env "NEQ_N3_RUN_ID=$run_id" \
        --env "NEQ_N3_SHA=$sha" \
        --env "NEQ_N3_CONFIRM=$confirm" \
        --env "NEQ_N3_GITDIR_REL=$gitdir_relative" \
        --env "NEQ_N3_AUTHORIZING_RULING=$authorizing_ruling" \
        --env "NEQ_N3_WINDOW_START=$window_start" \
        --env "NEQ_N3_WINDOW_END=$window_end" \
        --env "NEQ_N3_WINDOW_HOURS=$window_hours" \
        --env "GIT_OPTIONAL_LOCKS=0" \
        --env "GIT_WORK_TREE=/work/repo" \
        --env "HOME=/work/home" \
        --env "TMPDIR=/work/tmp" \
        --env "XDG_CACHE_HOME=/run/n3" \
        --env "NEQ_OPEN_BROWSER=0" \
        --env "PYTHONDONTWRITEBYTECODE=1" \
    )
    if [[ "$mode" == "run" ]]; then
        create_command+=(
            --mount "type=bind,source=$companion_archive,target=/run/secrets/opentunnel-linux-arm64.tar.gz,readonly"
            --mount "type=bind,source=$companion_sums,target=/run/secrets/opentunnel-SHA256SUMS,readonly"
            --mount "type=bind,source=$player_bundle,target=/run/secrets/neq-player-bundle.tar.gz,readonly"
            --mount "type=bind,source=$player_bundle_sidecar,target=/run/secrets/neq-player-bundle.metadata.json,readonly"
        )
    fi
    create_command+=("$image_id")
    if [[ "$mode" == "run" ]]; then
        create_command+=(--booking-id "$booking_id")
    fi
    if ! _n3_docker "${create_command[@]}" > "$create_output" 2>/dev/null; then
        capture_failed=1
        _n3_quarantine "$output_run" "container_create_failed"
    fi
    container_id="$(cat "$create_output")"
    container_created=1
    [[ "$container_id" =~ ^[A-Za-z0-9]+$ ]] || _n3_quarantine "$output_run" "container_id_invalid"

    _n3_docker inspect "$container_id" > "$inspect_file" 2>&1 \
        || capture_failed=1
    if (( capture_failed == 0 )); then
        if [[ "$mode" == "run" ]]; then
            _n3_verify_initial_run_network "$inspect_file" || capture_failed=1
        else
            python3 "$script_dir/runner_protocol.py" verify-network-inspect \
                --path "$inspect_file" --phase rehearse-none \
                >/dev/null 2>&1 || capture_failed=1
        fi
    fi
    if (( capture_failed == 0 )); then
        if ! _n3_scan_output "$output_run" \
            "$run_scratch/pre-start-leak-check.json" \
            "pre-start-leak-check.json"; then
            _n3_quarantine "$output_run" "prebooking_leak_check_failed"
        fi
        pre_start_leak_scan=1
    fi
    if _n3_docker start "$container_id" >/dev/null 2>&1; then
        _n3_record_docker_command wait "$container_id"
        (
            set +e
            docker wait "$container_id" > "$wait_file" 2>/dev/null
            wait_rc=$?
            status_value=255
            if (( wait_rc == 0 )); then
                IFS= read -r status_value < "$wait_file" || status_value=255
                [[ "$status_value" =~ ^[0-9]{1,3}$ ]] || status_value=255
            fi
            printf '%s %s\n' "$wait_rc" "$status_value" > "$wait_temp"
            mv -f -- "$wait_temp" "$wait_result"
        ) &
        wait_pid=$!
        elapsed_start="$SECONDS"
        while [[ ! -f "$wait_result" ]]; do
            if [[ "$mode" == "run" && "$prebooking_approved" == "0" \
                && ( -e "$output_run/prebooking-ready.json" \
                    || -L "$output_run/prebooking-ready.json" ) ]]; then
                if ! _n3_approve_prebooking "$output_run"; then
                    gate_failure="prebooking_gate_failed"
                    if ! _n3_docker stop --time 30 "$container_id" \
                        >/dev/null 2>&1; then
                        _n3_docker kill "$container_id" >/dev/null 2>&1 || true
                    fi
                    break
                fi
                prebooking_approved=1
            fi
            if [[ "$mode" == "run" && "$network_handoff_done" == "0" \
                && ( -e "$output_run/network-ready.json" \
                    || -L "$output_run/network-ready.json" ) ]]; then
                if ! _n3_attach_live_network "$output_run"; then
                    gate_failure="network_handoff_failed"
                    _n3_abort_handoff || true
                    if ! _n3_docker stop --time 30 "$container_id" \
                        >/dev/null 2>&1; then
                        _n3_docker kill "$container_id" >/dev/null 2>&1 || true
                    fi
                    break
                fi
                network_handoff_done=1
            fi
            if (( SECONDS - elapsed_start >= watchdog_seconds )); then
                watchdog_hit=1
                if ! _n3_docker stop --time 30 "$container_id" >/dev/null 2>&1; then
                    _n3_docker kill "$container_id" >/dev/null 2>&1 || true
                fi
                break
            fi
            sleep 0.2
        done
        if [[ -n "$wait_pid" ]]; then
            wait "$wait_pid" || true
        fi
        if [[ -f "$wait_result" ]]; then
            read -r docker_status container_status < "$wait_result" || true
            [[ "$docker_status" =~ ^[0-9]+$ ]] || docker_status=1
            [[ "$container_status" =~ ^[0-9]{1,3}$ ]] || container_status=255
        else
            docker_status=1
            container_status=124
        fi
    else
        docker_status=1
        container_status=125
        postcheck_failed=1
    fi

    _n3_docker logs "$container_id" > "$logs_file" 2>&1 || capture_failed=1
    _n3_docker image inspect \
        --format '{{.Id}}|{{.Os}}|{{.Architecture}}' "$image_id" \
        > "$image_after" 2>&1 || capture_failed=1
    _n3_docker image inspect "$image_id" > "$image_json_after" 2>&1 \
        || capture_failed=1
    _n3_docker history --no-trunc "$image_id" \
        > "$history_after" 2>&1 || capture_failed=1
    if [[ -f "$history_file" && -f "$history_after" ]]; then
        cmp -s "$history_file" "$history_after" || postcheck_failed=1
    else
        postcheck_failed=1
    fi
    if [[ -f "$image_json_before" && -f "$image_json_after" ]]; then
        cmp -s "$image_json_before" "$image_json_after" || postcheck_failed=1
    else
        postcheck_failed=1
    fi
    if _n3_docker rm -v "$container_id" > "$output_run/host-captures/container-rm.txt" \
        2>&1; then
        container_created=0
    else
        postcheck_failed=1
    fi
    if [[ "$mode" == "run" && "$container_created" == "0" ]]; then
        _n3_remove_run_networks "$output_run/host-captures" 1 \
            || postcheck_failed=1
    fi
    _n3_docker ps -a --filter "name=^${container_name}$" --format '{{.ID}}' \
        > "$ps_file" 2>&1 || postcheck_failed=1
    if [[ -s "$ps_file" ]]; then
        postcheck_failed=1
    else
        container_removed=1
    fi
    if [[ -s "$image_after" ]]; then
        IFS='|' read -r actual_id image_os image_arch < "$image_after" || postcheck_failed=1
        if [[ "$actual_id" != "$image_id" || "$image_os" != "linux" || "$image_arch" != "arm64" ]]; then
            postcheck_failed=1
        else
            image_unchanged=1
        fi
    else
        postcheck_failed=1
    fi
    if (( watchdog_hit == 1 )); then
        postcheck_failed=1
    fi
    local owner_lock_cleared=0
    if [[ ! -e "$coordination_dir/live-window.lock" \
        && ! -L "$coordination_dir/live-window.lock" ]]; then
        owner_lock_cleared=1
    else
        postcheck_failed=1
    fi

    {
        printf 'container_exit_status=%s\n' "$container_status"
        printf 'docker_wait_status=%s\n' "$docker_status"
        printf 'watchdog_hit=%s\n' "$watchdog_hit"
        printf 'container_removed=%s\n' "$container_removed"
        printf 'image_id_unchanged=%s\n' "$image_unchanged"
        printf 'owner_lock_cleared=%s\n' "$owner_lock_cleared"
        printf 'pre_start_leak_scan=%s\n' "$pre_start_leak_scan"
        printf 'prebooking_leak_scan=%s\n' "$prebooking_approved"
        printf 'pre_live_leak_scan=%s\n' "$network_handoff_done"
        printf 'live_network_attached_after_lock=%s\n' "$network_connected"
        printf 'network_handoff_paused=%s\n' "$network_pause_verified"
        if [[ "$mode" == "run" ]]; then
            printf 'offline_network_removed=%s\n' "$offline_network_removed"
            printf 'online_network_removed=%s\n' "$online_network_removed"
            printf 'run_networks_removed=%s\n' "$run_networks_removed"
        else
            printf 'offline_network_removed=not_applicable\n'
            printf 'online_network_removed=not_applicable\n'
            printf 'run_networks_removed=not_applicable\n'
        fi
        printf 'host_uname_s=%s\n' "$host_system"
        printf 'host_uname_m=%s\n' "$host_machine"
        printf 'container_platform=linux/arm64\n'
        printf 'docker_architecture=%s\n' "${docker_arch:-unknown}"
        printf 'docker_operating_system=%s\n' "${docker_os:-unknown}"
        printf 'image_id=%s\n' "$image_id"
        printf 'completed_at_utc=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        printf 'postcheck_reason=%s\n' "$([[ "$postcheck_failed" == 0 ]] && printf clean || printf host_postcheck_failed)"
    } > "$output_run/host-postcheck.txt"
    chmod 600 "$output_run/host-postcheck.txt"

    if [[ "$mode" == "rehearse" ]]; then
        python3 "$script_dir/evidence_tools.py" write-rehearsal \
            --out "$output_run/rehearsal.json" \
            --host-uname-m "$host_machine" \
            --docker-architecture "${docker_arch:-unknown}" \
            --docker-operating-system "${docker_os:-unknown}" \
            --image-id "$image_id" >/dev/null 2>&1 \
            || capture_failed=1
    fi

    if (( container_removed == 1 && container_created == 0 )); then
        _n3_copy_control_evidence || capture_failed=1
    fi
    if [[ "$mode" == "run" ]] && (( capture_failed == 0 )); then
        _n3_verify_runner_handoffs "$output_run" || capture_failed=1
    fi
    if (( capture_failed != 0 )); then
        _n3_quarantine "$output_run" "host_capture_failed"
    fi

    local leak_report="$run_scratch/leak-check.json"
    if ! python3 "$script_dir/leak_check.py" \
        --secret-file "$secret_path" \
        --scan "$output_run" \
        --out "$leak_report" >/dev/null 2>&1; then
        if [[ -f "$leak_report" && ! -L "$leak_report" ]]; then
            cp -- "$leak_report" "$output_run/leak-check.json" || true
        fi
        _n3_quarantine "$output_run" "leak_check_failed"
    fi
    cp -- "$leak_report" "$output_run/leak-check.json" \
        || _n3_quarantine "$output_run" "leak_report_copy_failed"
    chmod 600 "$output_run/leak-check.json"

    if (( postcheck_failed != 0 )); then
        _n3_write_closed_leak_report "$output_run" "host_postcheck_failed"
        _n3_quarantine "$output_run" "host_postcheck_failed"
    fi
    if [[ -n "$gate_failure" ]]; then
        _n3_write_closed_leak_report "$output_run" "$gate_failure"
        _n3_quarantine "$output_run" "$gate_failure"
    fi
    if (( container_removed != 1 || container_created != 0 )); then
        _n3_quarantine "$output_run" "secret_cleanup_container_not_removed"
    fi
    if [[ -e "$ephemeral_secret_path" || -L "$ephemeral_secret_path" ]]; then
        if [[ -f "$ephemeral_secret_path" && ! -L "$ephemeral_secret_path" ]]; then
            rm -f -- "$ephemeral_secret_path" \
                || _n3_quarantine "$output_run" "secret_cleanup_failed"
        else
            _n3_quarantine "$output_run" "secret_cleanup_failed"
        fi
    fi
    [[ ! -e "$ephemeral_secret_path" && ! -L "$ephemeral_secret_path" ]] \
        || _n3_quarantine "$output_run" "secret_cleanup_failed"
    printf 'secret_input_removed=1\n' >> "$output_run/host-postcheck.txt" \
        || _n3_quarantine "$output_run" "host_postcheck_write_failed"

    python3 "$script_dir/evidence_tools.py" write-sums \
        --directory "$output_run" >/dev/null 2>&1 \
        || _n3_quarantine "$output_run" "checksums_write_failed"
    mv -- "$output_run" "$final_evidence_dir" \
        || _n3_fail "evidence_finalize_failed" 3
    local archive="$evidence_parent/$run_id.tar"
    local archive_sha="$archive.sha256"
    tar -cf "$archive" -C "$evidence_parent" "$run_id" \
        >/dev/null 2>&1 || _n3_fail "archive_write_failed" 3
    chmod 600 "$archive"
    python3 - "$archive" "$archive_sha" <<'PY'
import hashlib
import os
import sys
from pathlib import Path

source = Path(sys.argv[1])
digest = hashlib.sha256()
with source.open("rb") as stream:
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
target = Path(sys.argv[2])
descriptor = os.open(
    target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600
)
with os.fdopen(descriptor, "w", encoding="ascii") as stream:
    stream.write(digest.hexdigest() + "  " + source.name + "\n")
    stream.flush()
    os.fsync(stream.fileno())
PY
    printf 'Return these two files:\n'
    printf '%s\n' "${final_evidence_dir#"$repo_root/"}"
    printf '%s\n' "${archive#"$repo_root/"}"
    printf '%s\n' "${archive_sha#"$repo_root/"}"

    if (( watchdog_hit != 0 )); then
        exit 124
    fi
    if (( container_status != 0 )); then
        exit "$container_status"
    fi
    if (( docker_status != 0 )); then
        exit 2
    fi
}

_n3_write_closed_leak_report() {
    local directory="$1"
    local reason="$2"
    case "$reason" in
        host_capture_failed|host_postcheck_failed|leak_report_copy_failed|checksums_write_failed)
            ;;
        *)
            reason="internal_error"
            ;;
    esac
    printf '{"result":"FAIL","reason":"%s","closed_reasons":["%s"]}\n' \
        "$reason" "$reason" > "$directory/leak-check.json"
    chmod 600 "$directory/leak-check.json"
}

_n3_build_image() {
    local build_root="$1"
    local context="$build_root/context"
    local image_tag="neq-n3-linux-runner:$sha12"
    mkdir -m 700 "$context" || _n3_fail "build_context_create_failed"
    mkdir -p "$context/scripts/n3_linux_leg"
    cp -- "$repo_root/scripts/n3_linux_leg/Dockerfile" "$context/Dockerfile"
    cp -- "$repo_root/scripts/n3_linux_leg/Dockerfile.dockerignore" \
        "$context/Dockerfile.dockerignore"
    cp -- "$repo_root/requirements-lock.txt" "$context/requirements-lock.txt"
    cp -- "$repo_root/scripts/n3_linux_leg/container_entrypoint.sh" \
        "$context/scripts/n3_linux_leg/container_entrypoint.sh"
    local -a context_files=(
        "$context/Dockerfile"
        "$context/Dockerfile.dockerignore"
        "$context/requirements-lock.txt"
        "$context/scripts/n3_linux_leg/container_entrypoint.sh"
    )
    local file
    for file in "${context_files[@]}"; do
        [[ -f "$file" && ! -L "$file" ]] || _n3_fail "build_context_invalid"
    done
    if ! _n3_docker build --platform linux/arm64 --pull \
        -f "$context/Dockerfile" -t "$image_tag" "$context" \
        > "$build_root/build.log" 2>&1; then
        _n3_fail "docker_build_failed"
    fi
    local inspect_file="$build_root/image-inspect.txt"
    _n3_docker image inspect \
        --format '{{.Id}}|{{.Os}}|{{.Architecture}}' "$image_tag" \
        > "$inspect_file" 2>/dev/null || _n3_fail "image_inspect_failed"
    IFS='|' read -r actual_id image_os image_arch < "$inspect_file" \
        || _n3_fail "image_inspect_invalid"
    image_id="$actual_id"
    _n3_valid_image_id "$image_id" || _n3_fail "image_id_invalid"
    [[ "$actual_id" == "$image_id" && "$image_os" == "linux" && "$image_arch" == "arm64" ]] \
        || _n3_fail "image_platform_mismatch"
    _n3_write_image_id
    printf '%s\n' "$image_id"
}

_n3_verify_evidence() {
    local evidence="$1"
    local verify_secret="${2:-}"
    local install_attestation="${3:-}"
    local -a command=(python3 "$script_dir/evidence_tools.py" verify-evidence --evidence "$evidence")
    if [[ -n "$verify_secret" ]]; then
        command+=(--secret-file "$verify_secret")
    fi
    if [[ -n "$install_attestation" ]]; then
        command+=(--install-attestation "$install_attestation")
    fi
    "${command[@]}"
}

if (( $# < 1 )); then
    _n3_usage
    exit 2
fi
operation="$1"
shift

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "$script_dir/../.." && pwd)"
if [[ "$operation" == "verify-evidence" ]]; then
    evidence=""
    secret_file=""
    install_attestation=""
    while (( $# > 0 )); do
        case "$1" in
            --evidence)
                (( $# >= 2 )) || _n3_fail "arguments_invalid"
                evidence="$2"
                shift 2
                ;;
            --secret-file)
                (( $# >= 2 )) || _n3_fail "arguments_invalid"
                secret_file="$2"
                shift 2
                ;;
            --install-attestation)
                (( $# >= 2 )) || _n3_fail "arguments_invalid"
                install_attestation="$2"
                shift 2
                ;;
            *)
                _n3_fail "arguments_invalid"
                ;;
        esac
    done
    [[ -n "$evidence" ]] || _n3_fail "arguments_invalid"
    _n3_verify_evidence "$evidence" "$secret_file" "$install_attestation"
    exit $?
fi

if [[ "$operation" != "build" && "$operation" != "rehearse" && "$operation" != "run" ]]; then
    _n3_usage
    exit 2
fi

run_id=""
sha=""
image_id=""
secret_file=""
companion_archive=""
companion_sums=""
player_bundle=""
player_bundle_sidecar=""
booking_id=""
confirm=""
authorizing_ruling=""
window_start=""
window_end=""
window_hours=""
memory="4g"
cpus="2"
work_size="3g"
watchdog_seconds="5400"
while (( $# > 0 )); do
    case "$1" in
        --run-id|--sha|--image-id|--secret-file|--companion-archive|\
        --companion-sums|--player-bundle|--player-bundle-sidecar|\
        --booking-id|--confirm|--authorizing-ruling|\
        --window-start|--window-end|--window-hours|\
        --memory|--cpus|--work-size|--watchdog-seconds)
            (( $# >= 2 )) || _n3_fail "arguments_invalid"
            value="$2"
            case "$1" in
                --run-id) run_id="$value" ;;
                --sha) sha="$value" ;;
                --image-id) image_id="$value" ;;
                --secret-file) secret_file="$value" ;;
                --companion-archive) companion_archive="$value" ;;
                --companion-sums) companion_sums="$value" ;;
                --player-bundle) player_bundle="$value" ;;
                --player-bundle-sidecar) player_bundle_sidecar="$value" ;;
                --booking-id) booking_id="$value" ;;
                --confirm) confirm="$value" ;;
                --authorizing-ruling) authorizing_ruling="$value" ;;
                --window-start) window_start="$value" ;;
                --window-end) window_end="$value" ;;
                --window-hours) window_hours="$value" ;;
                --memory) memory="$value" ;;
                --cpus) cpus="$value" ;;
                --work-size) work_size="$value" ;;
                --watchdog-seconds) watchdog_seconds="$value" ;;
            esac
            shift 2
            ;;
        *)
            _n3_fail "arguments_invalid"
            ;;
    esac
done

_n3_valid_id "$run_id" || _n3_fail "run_id_invalid"
_n3_valid_sha "$sha" || _n3_fail "sha_invalid"
_n3_valid_size "$memory" || _n3_fail "memory_limit_invalid"
_n3_valid_size "$work_size" || _n3_fail "work_size_invalid"
_n3_valid_cpu "$cpus" || _n3_fail "cpu_limit_invalid"
_n3_work_fits_memory || _n3_fail "work_size_exceeds_memory"
[[ "$watchdog_seconds" =~ ^[1-9][0-9]{0,4}$ ]] \
    || _n3_fail "watchdog_invalid"
(( watchdog_seconds <= 86400 )) || _n3_fail "watchdog_invalid"
sha12="${sha:0:12}"
_n3_validate_workspace

if ! command -v docker >/dev/null 2>&1; then
    _n3_fail "docker_unavailable"
fi
if [[ ! -d "$repo_root/tmp" || -L "$repo_root/tmp" ]]; then
    _n3_fail "project_tmp_unavailable"
fi
_n3_prepare_private_dir "$repo_root/tmp/n3-linux-leg"
_n3_prepare_private_dir "$repo_root/tmp/n3-linux-leg/$sha12"

final_evidence_dir="$repo_root/tmp/router-rollout/v2-network/n3/$run_id"
evidence_parent="$repo_root/tmp/router-rollout/v2-network/n3"
if [[ "$operation" != "build" ]]; then
    _n3_prepare_evidence_parent
    if [[ -e "$final_evidence_dir" || -L "$final_evidence_dir" \
        || -e "$final_evidence_dir.tar" || -L "$final_evidence_dir.tar" \
        || -e "$final_evidence_dir.tar.sha256" || -L "$final_evidence_dir.tar.sha256" ]]; then
        _n3_fail "evidence_already_exists"
    fi
fi

if [[ "$operation" == "build" ]]; then
    build_scratch="$repo_root/tmp/n3-linux-leg/$sha12/build-$run_id"
    _n3_prepare_private_dir "$build_scratch"
    build_log="$build_scratch/host-argv.txt"
    : > "$build_log"
    chmod 600 "$build_log"
    host_argv_file="$build_log"
    build_id="$(_n3_build_image "$build_scratch")"
    rm -rf -- "$build_scratch/context"
    printf '%s\n' "$build_id"
    exit 0
fi

if [[ "$operation" == "run" ]]; then
    [[ -n "$image_id" && -n "$secret_file" && -n "$booking_id" && -n "$confirm" \
        && -n "$authorizing_ruling" && -n "$window_start" && -n "$window_end" \
        && -n "$window_hours" && -n "$companion_archive" && -n "$companion_sums" \
        && -n "$player_bundle" && -n "$player_bundle_sidecar" ]] \
        || _n3_fail "arguments_invalid"
    _n3_valid_image_id "$image_id" || _n3_fail "image_id_invalid"
    [[ "$booking_id" =~ ^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$ ]] \
        || _n3_fail "booking_id_invalid"
    [[ "$window_start" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ \
        && "$window_end" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$ \
        && "$window_hours" =~ ^[1-3]$ ]] || _n3_fail "booking_window_invalid"
    python3 - "$authorizing_ruling" <<'PY' || _n3_fail "authorizing_ruling_invalid"
import sys

value = sys.argv[1]
if not value or len(value) > 256 or any(not " " <= char <= "~" for char in value):
    raise SystemExit(1)
PY
    [[ "$confirm" == "LINUX-N3-${run_id}-${sha12}" ]] \
        || _n3_fail "confirmation_mismatch"
    secret_file="$(_n3_validate_secret_file)" || _n3_fail "secret_file_invalid"
    companion_archive="$(_n3_validate_private_input "$companion_archive" 1 "$repo_root")" \
        || _n3_fail "companion_archive_invalid"
    companion_sums="$(_n3_validate_private_input "$companion_sums" 1 "$repo_root")" \
        || _n3_fail "companion_sums_invalid"
    player_bundle="$(_n3_validate_private_input "$player_bundle" 1 "$repo_root")" \
        || _n3_fail "player_bundle_invalid"
    player_bundle_sidecar="$(_n3_validate_private_input "$player_bundle_sidecar" 1 "$repo_root")" \
        || _n3_fail "player_bundle_sidecar_invalid"
elif [[ "$operation" == "rehearse" ]]; then
    [[ -n "$image_id" ]] || _n3_fail "arguments_invalid"
    _n3_valid_image_id "$image_id" || _n3_fail "image_id_invalid"
    [[ -z "$secret_file" && -z "$booking_id" && -z "$confirm" \
        && -z "$authorizing_ruling" && -z "$window_start" && -z "$window_end" \
        && -z "$window_hours" && -z "$companion_archive" \
        && -z "$companion_sums" && -z "$player_bundle" \
        && -z "$player_bundle_sidecar" ]] || _n3_fail "arguments_invalid"
    confirm=""
else
    _n3_fail "operation_invalid"
fi
_n3_read_recorded_image_id

host_system="$(_n3_host_uname -s)" || _n3_fail "host_uname_unavailable"
host_machine="$(_n3_host_uname -m)" || _n3_fail "host_uname_unavailable"
host_kernel="$(_n3_host_uname -r)" || _n3_fail "host_uname_unavailable"

run_scratch_candidate="$repo_root/tmp/n3-linux-leg/$sha12/$run_id"
[[ ! -e "$run_scratch_candidate" && ! -L "$run_scratch_candidate" ]] \
    || _n3_fail "run_scratch_already_exists"
mkdir -m 700 "$run_scratch_candidate" || _n3_fail "run_scratch_create_failed"
run_scratch="$run_scratch_candidate"
control_dir="$run_scratch/control"
mkdir -m 700 "$control_dir" || _n3_fail "control_directory_create_failed"
if [[ "$operation" == "rehearse" ]]; then
    mkdir -m 700 "$run_scratch/secret" || _n3_fail "secret_scratch_create_failed"
    secret_path="$run_scratch/secret/provider_key"
    ephemeral_secret_path="$secret_path"
    _n3_create_dummy_secret "$secret_path" || _n3_fail "dummy_secret_create_failed"
else
    _n3_stage_secret || _n3_fail "secret_file_invalid"
fi

docker_os=""
docker_arch=""
docker_kernel=""
host_argv_file="$run_scratch/host-argv.bootstrap.txt"
: > "$host_argv_file"
chmod 600 "$host_argv_file"

if [[ "$operation" == "build" ]]; then
    _n3_fail "internal_operation_error"
fi

_n3_run_container "$operation" "$booking_id"
