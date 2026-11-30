#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

# ============================================================================
# RUN_WEB.PY - WEB INTERFACE LAUNCHER
# ============================================================================
#
# ARCHITECTURE ROLE: User Interface Layer - Web Application Launcher
#
# This launcher script provides the entry point for the web-based user interface,
# coordinating Flask server startup and browser integration for cross-platform
# web-based game access.
#
# KEY RESPONSIBILITIES:
# - Web interface process management and startup coordination
# - Automatic browser launching for seamless user experience
# - Cross-platform compatibility for web server deployment
# - Integration with Flask + SocketIO web interface architecture
# - Error handling and graceful startup failure management
#

"""
Launcher script for the NeverEndingQuest web interface.
This script starts the Flask server and automatically opens the browser.
"""
import subprocess
import sys
import os
import signal
import threading
import time
from pathlib import Path

from utils.repo_paths import repository_root, resolve_repository_path


# TABLETOP MODE: A signalled launcher must supervise one bounded shutdown of
# its server child instead of abandoning it or entering the restart loop.
INSTALL_ROOT = repository_root()
# TABLETOP MODE: Use exit codes distinct from a normal server restart.
LAUNCHER_CHILD_STOP_TIMEOUT_SECONDS = 7.0
INTENTIONAL_SHUTDOWN_EXIT_CODE = 91
FORCED_SHUTDOWN_EXIT_CODE = 92


# TABLETOP MODE: Signal exceptions unwind blocking launcher waits without
# running child cleanup inside the Python signal handler.
class _LauncherSignalRequested(BaseException):
    """Return to the launcher loop so it can stop its owned child."""


# TABLETOP MODE: Keep launcher signal state local to one main() invocation.
class _LauncherSignalState:
    def __init__(self) -> None:
        self.previous_handlers: dict[int, object] = {}
        self.requested = False
        self.repeated = False

    def install(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        selected_signals = [signal.SIGTERM]
        if hasattr(signal, "SIGHUP"):
            selected_signals.append(signal.SIGHUP)
        for selected_signal in selected_signals:
            self.previous_handlers[selected_signal] = signal.signal(
                selected_signal, self.handle
            )

    def handle(self, _signum: int, _frame: object) -> None:
        if self.requested:
            self.repeated = True
            return
        self.requested = True
        raise _LauncherSignalRequested()

    def restore(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        for selected_signal, previous_handler in self.previous_handlers.items():
            signal.signal(selected_signal, previous_handler)
        self.previous_handlers.clear()


# TABLETOP MODE: The launcher signals only the Popen child it created.
def _stop_launcher_child(
    child: subprocess.Popen[bytes], signal_state: _LauncherSignalState
) -> int:
    """Forward launcher shutdown to only its child and enforce a fixed bound."""
    forced = signal_state.repeated
    try:
        if child.poll() is None:
            child.send_signal(signal.SIGTERM)
    except ProcessLookupError:
        pass
    except OSError:
        forced = True

    if signal_state.repeated:
        forced = True
    try:
        return_code = child.wait(timeout=LAUNCHER_CHILD_STOP_TIMEOUT_SECONDS)
    except _LauncherSignalRequested:
        forced = True
        try:
            child.kill()
        except OSError:
            pass
        try:
            child.wait(timeout=1.0)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return FORCED_SHUTDOWN_EXIT_CODE
    except subprocess.TimeoutExpired:
        forced = True
        try:
            child.kill()
        except OSError:
            pass
        try:
            child.wait(timeout=1.0)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return FORCED_SHUTDOWN_EXIT_CODE
    except OSError:
        try:
            child.kill()
        except OSError:
            pass
        try:
            child.wait(timeout=1.0)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return FORCED_SHUTDOWN_EXIT_CODE

    if (
        not forced
        and not signal_state.repeated
        and return_code == INTENTIONAL_SHUTDOWN_EXIT_CODE
    ):
        return INTENTIONAL_SHUTDOWN_EXIT_CODE
    return FORCED_SHUTDOWN_EXIT_CODE


# TABLETOP MODE: Install forwarding handlers only while main() is running.
def main() -> int:
    """Install launcher-only shutdown handlers around the managed child loop."""
    signal_state = _LauncherSignalState()
    signal_state.install()
    try:
        try:
            return _main(signal_state)
        except _LauncherSignalRequested:
            return (
                FORCED_SHUTDOWN_EXIT_CODE
                if signal_state.repeated
                else INTENTIONAL_SHUTDOWN_EXIT_CODE
            )
    finally:
        signal_state.restore()


def create_default_party_tracker():
    """Create a default party_tracker.json if it doesn't exist"""
    tracker_path = resolve_repository_path('party_tracker.json', root=INSTALL_ROOT)
    if not tracker_path.exists():
        try:
            from utils import pc_manager

            if not pc_manager.is_canonical_party_tracker_path(tracker_path):
                raise ValueError("Resolved tracker path is not the canonical party tracker")
            # TABLETOP MODE: Bootstrap the canonical party file through its revision-aware writer.
            if pc_manager.replace_party_tracker_data({}) is None:
                raise OSError("Canonical party tracker bootstrap failed")
            print("[INFO] Created default party_tracker.json for first-time setup")
            return True
        except Exception as e:
            print(f"[ERROR] Could not create party_tracker.json: {e}")
            return False
    return True

# TABLETOP MODE: Keep ordinary child restart behavior separate from signal
# forwarding so a signal can never be interpreted as a restart request.
def _main(signal_state: _LauncherSignalState) -> int:
    import shutil
    
    # Check if config.py exists first
    config_path = resolve_repository_path('config.py', root=INSTALL_ROOT)
    if not config_path.exists():
        print("[D20] Welcome to NeverEndingQuest! [D20]")
        print("\nFirst-time setup detected...")
        
        try:
            # Copy config_template.py to config.py
            shutil.copy(
                resolve_repository_path('config_template.py', root=INSTALL_ROOT),
                config_path,
            )
            print("\n[PASS] Created config.py from template")
            print("\n" + "="*60)
            print("IMPORTANT: OpenAI API Key Required")
            print("="*60)
            print("\n1. Open config.py in a text editor")
            print("2. Find the line: OPENAI_API_KEY = \"your_openai_api_key_here\"")
            print("3. Replace \"your_openai_api_key_here\" with your actual OpenAI API key")
            print("4. Save the file and run the game again")
            print("\nGet your API key at: https://platform.openai.com/api-keys")
            print("\n" + "="*60)
            input("\nPress Enter to exit...")
            return
        except Exception as e:
            print(f"[ERROR] Failed to create config.py: {e}")
            print("Please manually copy config_template.py to config.py")
            input("\nPress Enter to exit...")
            return
    
    # DISABLED FOR DEBUGGING - Create default party_tracker.json if it doesn't exist
    # if not create_default_party_tracker():
    #     print("[WARNING] Could not create party_tracker.json - some features may not work")
    
    # Initialize all required directories
    required_dirs = [
        "modules/conversation_history",
        "modules/campaign_archives", 
        "modules/campaign_summaries",
        "modules/backups",
        "modules/logs",
        "save_games",
        "characters",
        "combat_logs"
    ]
    
    for dir_path in required_dirs:
        resolve_repository_path(dir_path, root=INSTALL_ROOT).mkdir(parents=True, exist_ok=True)
    
    print("Launching NeverEndingQuest Web Interface...")
    try:
        sys.path.insert(0, str(INSTALL_ROOT))
        import config
        port = getattr(config, 'WEB_PORT', 8357)
    except ImportError:
        port = 8357  # Default port if config doesn't exist yet
    print(f"The browser should open automatically. If not, navigate to http://localhost:{port}")
    
    # Run the web interface with restart capability
    # TABLETOP MODE: One-shot browser open per launcher session to prevent duplicate tabs on restart
    # Honor an explicit headless launch request; otherwise retain the normal
    # first-run browser launch. Restarts continue to suppress duplicate tabs.
    open_browser_flag = os.environ.get("NEQ_OPEN_BROWSER", "1").strip().lower()
    should_open_browser = open_browser_flag not in ("0", "false", "no", "off")
    while True:
        try:
            # Prepare environment for child process
            # First spawn: open browser; subsequent restarts: skip browser open
            child_env = os.environ.copy()
            # TABLETOP MODE: Absolute script paths do not add INSTALL_ROOT to
            # the child import path; preserve any caller-provided entries.
            existing_pythonpath = child_env.get("PYTHONPATH", "")
            child_env["PYTHONPATH"] = os.pathsep.join(
                entry for entry in (str(INSTALL_ROOT), existing_pythonpath) if entry
            )
            child_env["NEQ_OPEN_BROWSER"] = "1" if should_open_browser else "0"
            
            # TABLETOP MODE: Retain the child handle so launcher signals can
            # forward shutdown and wait without orphaning the managed server.
            child = subprocess.Popen(
                [sys.executable, str(resolve_repository_path('web/web_interface.py', root=INSTALL_ROOT))],
                env=child_env,
                cwd=str(INSTALL_ROOT),
            )
            try:
                return_code = child.wait()
            except _LauncherSignalRequested:
                return _stop_launcher_child(child, signal_state)
            
            # Check if it was a planned restart (exit code 0)
            if return_code == 0:
                print("\n[RESTART] Server shutdown detected. Restarting in 2 seconds...")
                time.sleep(2)
                print("[RESTART] Starting server again...")
                should_open_browser = False  # Skip browser open on restart
                continue
            elif return_code == INTENTIONAL_SHUTDOWN_EXIT_CODE:
                # TABLETOP MODE: Intentional GUI shutdown
                print("\n[SHUTDOWN] User initiated exit. Shutting down NeverEndingQuest Web Interface...")
                return INTENTIONAL_SHUTDOWN_EXIT_CODE
            else:
                # Non-zero exit code means an error occurred
                print(f"\n[ERROR] Server exited with code {return_code}")
                return return_code if return_code > 0 else 1
                
        except KeyboardInterrupt:
            print("\nShutting down NeverEndingQuest Web Interface...")
            return 0
        except Exception as e:
            print(f"Error: {e}")
            return 1

if __name__ == "__main__":
    # Check for updates before starting
    try:
        from utils.version_checker import (
            check_for_updates,
            resolve_update_target,
        )
        status, local_ver, remote_ver, message = check_for_updates(
            silent=True, repo_path=str(INSTALL_ROOT)
        )
        target = resolve_update_target(repo_path=str(INSTALL_ROOT)) or {}
        target_owner_repo = target.get('owner_repo', 'origin-unresolved')
        target_branch = target.get('branch', 'main')

        print(f"\nNeverEndingQuest v{local_ver}")
        print(f"Update channel: {target_owner_repo}@{target_branch}")

        if status == 'update_available':
            print(f"\n{'='*60}")
            print(f"  FORK UPDATE AVAILABLE: v{local_ver} -> v{remote_ver}")
            print(f"{'='*60}")
            print("\nA new fork-channel version is available.")
            print("\nTo update:")
            print("  1. Close the game")
            print(f"  2. Run: git pull --ff-only origin {target_branch}")
            print("  3. Run: pip install -r requirements.txt (or venv\\Scripts\\activate then pip install)")
            print("  4. Restart the game")
            print()
            input("Press Enter to continue with current version...")
        elif status == 'unknown':
            print(f"[VERSION_CHECK] {message}")

    except Exception as e:
        print(f"[VERSION_CHECK] Could not check for updates: {e}")

    raise SystemExit(main())
