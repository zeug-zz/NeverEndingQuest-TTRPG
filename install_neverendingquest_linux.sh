#!/bin/bash
# ============================================================================
# NeverEndingQuest-TTRPG - Linux Git Installer
# Usage (after download): bash install_neverendingquest_linux.sh
# ============================================================================

set -u

REPO_OWNER="zeug-zz"
REPO_NAME="NeverEndingQuest-TTRPG"
REPO_BRANCH="main"
REPO_URL="https://github.com/${REPO_OWNER}/${REPO_NAME}.git"

INSTALL_NETWORK_SHARING=0
for arg in "$@"; do
    case "${arg}" in
        --install-network-sharing)
            if [ "${INSTALL_NETWORK_SHARING}" -ne 0 ]; then
                printf "[ERROR] Duplicate --install-network-sharing argument.\n" >&2
                exit 2
            fi
            INSTALL_NETWORK_SHARING=1
            ;;
        *)
            printf "[ERROR] Unknown or unexpected installer argument. Usage: install_neverendingquest_linux.sh [--install-network-sharing]\n" >&2
            exit 2
            ;;
    esac
done

if [ "${INSTALL_NETWORK_SHARING}" -eq 1 ]; then
    INSTALL_PLATFORM="$(uname -s 2>/dev/null)" || {
        printf "[ERROR] Network sharing installation requires Linux arm64; no installation changes were made.\n" >&2
        exit 1
    }
    INSTALL_ARCH="$(uname -m 2>/dev/null)" || {
        printf "[ERROR] Network sharing installation requires Linux arm64; no installation changes were made.\n" >&2
        exit 1
    }
    if [ "${INSTALL_PLATFORM}" != "Linux" ] || {
        [ "${INSTALL_ARCH}" != "arm64" ] && [ "${INSTALL_ARCH}" != "aarch64" ]
    }; then
        printf "[ERROR] Network sharing installation is supported only on Linux arm64; no installation changes were made.\n" >&2
        exit 1
    fi
fi

if [ -z "${HOME:-}" ]; then
    printf "[ERROR] HOME must be set before installation.\n" >&2
    exit 1
fi

INSTALL_DIR="${HOME}/${REPO_NAME}"
TMP_BASE="${TMPDIR:-${HOME}/.cache}"
TMP_DIR=""

fail() {
    printf "[ERROR] %s\n" "$1" >&2
    exit 1
}

warn() {
    printf "[WARNING] %s\n" "$1"
}

ok() {
    printf "[OK] %s\n" "$1"
}

cleanup() {
    if [ -n "${TMP_DIR}" ]; then
        rm -rf "${TMP_DIR}"
    fi
}

require_command() {
    local cmd="$1"
    local install_hint="$2"

    if ! command -v "${cmd}" >/dev/null 2>&1; then
        fail "${cmd} not found. ${install_hint}"
    fi
}

check_python_version() {
    local py_cmd="$1"
    "${py_cmd}" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)' || return 1
    return 0
}

install_or_update_repo() {
    if [ -d "${INSTALL_DIR}/.git" ]; then
        ok "Existing Git install detected at ${INSTALL_DIR}"

        if [ -n "$(git -C "${INSTALL_DIR}" status --porcelain)" ]; then
            warn "Local changes detected. Skipping git pull to avoid overwriting files."
            warn "You can update later with: cd \"${INSTALL_DIR}\" && git pull --ff-only origin ${REPO_BRANCH}"
            return 0
        fi

        printf "\nUpdating existing installation...\n"
        git -C "${INSTALL_DIR}" fetch origin "${REPO_BRANCH}" || warn "Fetch failed. Continuing with local version."
        git -C "${INSTALL_DIR}" pull --ff-only origin "${REPO_BRANCH}" || fail "Git pull failed. Run manually in ${INSTALL_DIR}."
        ok "Repository updated"
        return 0
    fi

    if [ -d "${INSTALL_DIR}" ]; then
        local backup_dir
        backup_dir="${INSTALL_DIR}-backup-$(date +%Y%m%d-%H%M%S)"
        warn "Non-git directory exists at install location."
        warn "Moving existing folder to: ${backup_dir}"
        mv "${INSTALL_DIR}" "${backup_dir}" || fail "Could not move existing install directory."
    fi

    printf "\nCloning repository...\n"
    git clone --branch "${REPO_BRANCH}" "${REPO_URL}" "${INSTALL_DIR}" || fail "Git clone failed."
    ok "Repository cloned to ${INSTALL_DIR}"
}

setup_python_environment() {
    local py_cmd="$1"
    local venv_python="${INSTALL_DIR}/.venv/bin/python"

    printf "\nSetting up Python virtual environment...\n"
    if [ ! -d "${INSTALL_DIR}/.venv" ]; then
        "${py_cmd}" -m venv "${INSTALL_DIR}/.venv" || fail "Failed to create virtual environment."
        ok "Virtual environment created"
    else
        ok "Virtual environment already exists"
    fi

    "${venv_python}" -m pip install --upgrade pip || fail "Failed to upgrade pip."
    "${venv_python}" -m pip install -r "${INSTALL_DIR}/requirements.txt" || fail "Failed to install requirements."
    ok "Dependencies installed"
}

setup_runtime_files() {
    printf "\nConfiguring runtime files...\n"

    if [ ! -f "${INSTALL_DIR}/config.py" ]; then
        cp "${INSTALL_DIR}/config_template.py" "${INSTALL_DIR}/config.py" || fail "Could not create config.py"
        ok "Created config.py from template"
    else
        ok "config.py already exists"
    fi

    if [ ! -f "${INSTALL_DIR}/party_tracker.json" ]; then
        printf "{}\n" > "${INSTALL_DIR}/party_tracker.json" || fail "Could not create party_tracker.json"
        ok "Created party_tracker.json"
    else
        ok "party_tracker.json already exists"
    fi
}

install_network_sharing_components() {
    if [ "${INSTALL_NETWORK_SHARING}" -eq 0 ]; then
        return 0
    fi

    printf "\nInstalling optional network-sharing components...\n"
    if ! (
        cd "${INSTALL_DIR}" &&
            "${INSTALL_DIR}/.venv/bin/python" \
                -m scripts.network_packaging.network_sharing_installer \
                --install-root "${INSTALL_DIR}" \
                --install
    ); then
        printf "[ERROR] Network sharing NOT installed; local play remains available.\n" >&2
        exit 1
    fi
    ok "Network-sharing components installed"
}

main() {
    printf "\n========================================\n"
    printf "  NeverEndingQuest-TTRPG Installation\n"
    printf "========================================\n\n"
    printf "Installing from: github.com/%s/%s\n" "${REPO_OWNER}" "${REPO_NAME}"
    printf "Install location: %s\n" "${INSTALL_DIR}"

    printf "\nStep 1: Checking prerequisites...\n"
    require_command git "Install Git from https://git-scm.com/download/linux"
    require_command python3 "Python 3.9+ is required."
    check_python_version python3 || fail "Python 3.9+ is required."

    if [ ! -d "${TMP_BASE}" ]; then
        mkdir -p "${TMP_BASE}" || fail "Could not create installer scratch base."
    fi
    if ! TMP_DIR="$(mktemp -d "${TMP_BASE%/}/neq-linux-installer.XXXXXX")"; then
        fail "Could not create installer scratch directory."
    fi
    trap cleanup EXIT

    printf "\nStep 2: Installing repository...\n"
    install_or_update_repo

    printf "\nStep 3: Installing dependencies...\n"
    setup_python_environment python3

    printf "\nStep 4: Finalizing runtime setup...\n"
    setup_runtime_files
    install_network_sharing_components

    printf "\n========================================\n"
    printf "  Installation Complete\n"
    printf "========================================\n\n"
    printf "Game folder: %s\n" "${INSTALL_DIR}"
    printf "Start local play with: cd \"%s\" && .venv/bin/python run_web.py\n" "${INSTALL_DIR}"
    printf "Game URL: http://localhost:8357\n\n"
}

main
