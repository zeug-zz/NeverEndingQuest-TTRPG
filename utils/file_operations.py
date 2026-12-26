#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Atomic file operations module for safe JSON file handling.
Prevents data corruption by using temporary files and atomic renames.
Cross-platform compatible (Windows/Unix).
"""

# ============================================================================
# FILE_OPERATIONS.PY - DATA PERSISTENCE ABSTRACTION LAYER
# ============================================================================
# 
# ARCHITECTURE ROLE: Data Management Layer - Atomic File Operations
# 
# This module implements our "Data Integrity Above All" principle by providing
# atomic file operations with comprehensive error handling, backup mechanisms,
# and cross-platform compatibility for all game data persistence.
# 
# KEY RESPONSIBILITIES:
# - Atomic file read/write operations with locking mechanisms
# - Automatic backup creation and restoration capabilities
# - UTF-8 encoding with special character sanitization
# - Cross-platform file locking (Windows/Unix compatibility)
# - Graceful error handling with detailed logging
# 
# ATOMIC OPERATION STRATEGY:
# 1. Create temporary file with .tmp extension
# 2. Write data to temporary file
# 3. Atomic rename from .tmp to target filename
# 4. Automatic cleanup on failure
# 5. Backup creation before overwriting existing files
# 
# FILE LOCKING MECHANISM:
# - .lock files prevent concurrent modification
# - Automatic stale lock cleanup after timeout
# - Platform-specific locking strategies
# - Graceful degradation when locking fails
# 
# ARCHITECTURAL INTEGRATION:
# - Used by all modules requiring file persistence
# - Integrates with ModulePathManager for path resolution
# - Supports the module-centric file organization
# - Enables reliable state management across the system
# 
# DESIGN PATTERNS:
# - Template Method: Consistent file operation pipeline
# - Strategy Pattern: Platform-specific locking mechanisms
# - Proxy Pattern: Transparent atomic operations
# 
# This module ensures that all file operations maintain data integrity
# even under failure conditions, supporting our reliability requirements.
# ============================================================================

import json
import os
import shutil
import time
import logging
import re
import threading
from contextlib import ExitStack
from typing import Any, Callable, Dict, Optional
from pathlib import Path

from core.managers import after_move  # TABLETOP MODE
from utils.provider_log_safety import configure_provider_log_safety
from utils.toolkit_adaptation_output_safety import is_adaptation_output_active

# Defer the legacy root DEBUG setup until a non-adaptation operation needs it.
# This avoids installing a root handler merely because an adaptation worker
# imported this module.
configure_provider_log_safety()
logger = logging.getLogger(__name__)
_legacy_logging_configured = False
_safe_write_json_guards: list[Callable[[str, Any], Any]] = []
_safe_write_json_guards_lock = threading.RLock()


class SafeWriteRejected(Exception):
    """A canonical state write was rejected before the file was changed."""
_ABSOLUTE_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]|/(?:Users|home|tmp|var|private|opt|etc)/)[^\s]+"
)


def _sanitize_file_operation_message(message: str) -> str:
    """Replace absolute paths while retaining the useful diagnostic text."""
    return _ABSOLUTE_PATH.sub("<path>", message)


def _ensure_legacy_logging() -> None:
    """Retain historical DEBUG diagnostics outside adaptation scopes."""
    global _legacy_logging_configured
    if _legacy_logging_configured or is_adaptation_output_active():
        return
    logging.basicConfig(level=logging.DEBUG)
    _legacy_logging_configured = True


def _file_operation_log(level: int, legacy_message: str, code: str) -> None:
    """Use legacy detail outside adaptation and a path-free code inside it."""
    if is_adaptation_output_active():
        logger.log(level, "FILE_OPERATION_EVENT code=%s", code)
    else:
        logger.log(level, _sanitize_file_operation_message(legacy_message))

class FileLockError(Exception):
    """Raised when unable to acquire file lock"""
    pass


def _is_valid_filepath(filepath: Any) -> bool:
    """Return True when ``filepath`` is acceptable as a file path argument.

    Accepts:

    * :class:`str` values that are NOT serialized JSON-like payloads
      (i.e. they do not start with ``{`` or ``[`` while also parsing as
      a JSON object or array).
    * :class:`os.PathLike` values (e.g. :class:`pathlib.Path`).

    Rejects:

    * ``None``.
    * Non-path payloads such as ``dict``, ``list``, ``tuple``, ``set``,
      ``int``, ``float``, ``bool``, ``bytes``, and any other non-str /
      non-PathLike object.
    * Strings that look like serialized JSON dict / list payloads
      (e.g. ``"{...}"`` or ``"[...]"`` that parse to a dict / list).
      These are rejected because they almost always indicate a payload
      was accidentally passed where a file path was expected. Allowing
      them through causes ``str(filepath)`` to produce oversized lock /
      temp file names that can exceed filesystem path limits and
      trigger ``[Errno 63] File name too long``.
    """
    if filepath is None:
        return False
    if isinstance(filepath, os.PathLike):
        return True
    if isinstance(filepath, str):
        stripped = filepath.lstrip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                parsed = json.loads(filepath)
            except (TypeError, ValueError):
                # Not parseable JSON; treat the string as a literal path.
                return True
            if isinstance(parsed, (dict, list)):
                return False
        return True
    return False


class AtomicFileWriter:
    """Handles atomic file writing with automatic backups and locking"""
    
    def __init__(self, max_retries: int = 3, retry_delay: float = 0.1):
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.lock_files = {}
    
    def acquire_lock(self, filepath: str, timeout: float = 5.0, *, try_once: bool = False) -> Optional[int]:
        """Acquire exclusive lock on file for writing using lock files"""
        _ensure_legacy_logging()
        lock_path = f"{filepath}.lock"
        start_time = time.time()
        
        while try_once or time.time() - start_time < timeout:
            try:
                # Try to create lock file exclusively
                # Using low-level os.open for cross-platform exclusive creation
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                # Write PID to lock file for debugging
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                self.lock_files[filepath] = lock_path
                _file_operation_log(logging.DEBUG, "Acquired lock for <path>", "lock_acquired")
                return 1  # Return non-None to indicate success
            except FileExistsError:
                if try_once:
                    return None
                # Lock file exists, check if it's stale
                if os.path.exists(lock_path):
                    try:
                        # Check if lock file is old (stale)
                        lock_age = time.time() - os.path.getmtime(lock_path)
                        if lock_age > 60:  # Lock older than 60 seconds is considered stale
                            _file_operation_log(
                                logging.WARNING,
                                "Removing stale lock file: <path>",
                                "stale_lock_removed",
                            )
                            try:
                                os.unlink(lock_path)
                            except:
                                pass
                    except:
                        pass
                # Wait and retry
                time.sleep(self.retry_delay)
            except Exception as e:
                _file_operation_log(
                    logging.ERROR,
                    f"Error acquiring lock for {filepath}: {e}",
                    "lock_acquire_error",
                )
                raise
        
        if is_adaptation_output_active():
            raise FileLockError(f"Could not acquire file lock within {timeout} seconds")
        raise FileLockError(f"Could not acquire lock for {filepath} within {timeout} seconds")
    
    def release_lock(self, filepath: str):
        """Release file lock"""
        _ensure_legacy_logging()
        if filepath in self.lock_files:
            lock_path = self.lock_files[filepath]
            try:
                if os.path.exists(lock_path):
                    os.unlink(lock_path)
                del self.lock_files[filepath]
                _file_operation_log(logging.DEBUG, "Released lock for <path>", "lock_released")
            except Exception as e:
                _file_operation_log(
                    logging.ERROR,
                    f"Error releasing lock for {filepath}: {e}",
                    "lock_release_error",
                )
    
    def create_backup(self, filepath: str) -> Optional[str]:
        """Create backup of existing file."""
        _ensure_legacy_logging()
        if not os.path.exists(filepath):
            return None

        backup_path = f"{filepath}.bak"
        try:
            shutil.copy2(filepath, backup_path)
            _file_operation_log(logging.DEBUG, "Created backup: <path>", "backup_created")
            return backup_path
        except Exception as e:
            _file_operation_log(
                logging.ERROR,
                f"Error creating backup for {filepath}: {e}",
                "backup_create_error",
            )
            raise

    def _atomic_replace(self, temp_path: str, filepath: str) -> None:
        """Replace target file atomically, retrying transient Windows lock errors."""
        _ensure_legacy_logging()
        last_error = None
        for attempt in range(self.max_retries):
            try:
                os.replace(temp_path, filepath)
                return
            except PermissionError as e:
                last_error = e
                _file_operation_log(
                    logging.WARNING,
                    f"Atomic replace blocked for {filepath} (attempt {attempt + 1}/{self.max_retries}): {e}",
                    "atomic_replace_retry",
                )
                if attempt >= self.max_retries - 1:
                    raise
                time.sleep(self.retry_delay)
        if last_error:
            raise last_error

    @after_move.guarded  # TABLETOP MODE
    def write_json(self, filepath: str, data: Any,
                   create_backup: bool = True, acquire_lock: bool = True,
                   json_kwargs: Optional[Dict[str, Any]] = None,
                   data_transformer: Optional[Callable[[str, Any, Any, bool], Any]] = None,
                   data_commit_callback: Optional[Callable[[str, Any, Any], None]] = None,
                   try_lock_once: bool = False,
                   ) -> bool:
        """
        Atomically write JSON data to file with optional backup and locking.

        Args:
            filepath: Path to the JSON file
            data: JSON-serializable payload to write
            create_backup: Whether to create a backup before writing
            acquire_lock: Whether to use file locking
            json_kwargs: Optional kwargs forwarded to json.dump
            data_commit_callback: Optional callback after atomic replacement

        Returns:
            True if successful, False otherwise
        """
        if not _is_valid_filepath(filepath):
            logger.error(
                "Refusing to write JSON: filepath argument is not a valid path "
                "(type=%s). This usually means a payload was passed where a file "
                "path was expected.",
                type(filepath).__name__,
            )
            return False
        _ensure_legacy_logging()
        filepath = str(filepath)  # Handle Path objects
        submitted_data = data
        temp_path = f"{filepath}.tmp"
        backup_path = None
        lock_acquired = False
        
        try:
            # Acquire lock if requested
            if acquire_lock:
                _file_operation_log(
                    logging.DEBUG, "Attempting to acquire lock for <path>", "lock_acquire_started"
                )
                if try_lock_once:
                    if self.acquire_lock(filepath, try_once=True) is None:
                        return False
                else:
                    self.acquire_lock(filepath)
                lock_acquired = True
                _file_operation_log(
                    logging.DEBUG, "Lock acquired successfully", "lock_acquire_succeeded"
                )

            # TABLETOP MODE: Canonical party writes rebase or reject while the
            # atomic file lock is held, closing the read/merge/write race.
            if data_transformer is not None:
                current_exists = os.path.exists(filepath)
                current_data = self.read_json(filepath) if current_exists else None
                data = data_transformer(
                    filepath, data, current_data, current_exists
                )

            dump_kwargs = {
                'indent': 2,
                'ensure_ascii': False,
            }
            if json_kwargs:
                dump_kwargs.update(json_kwargs)

            # TABLETOP MODE: Encode the transformed payload once
            # before backups or temporary-file creation can mutate the path.
            serialized_json = json.dumps(data, **dump_kwargs) + '\n'
            
            # Create backup if requested and file exists
            if create_backup and os.path.exists(filepath):
                backup_path = self.create_backup(filepath)
            
            # Ensure directory exists
            dir_path = os.path.dirname(filepath)
            if dir_path:  # Only create directory if dirname is not empty
                os.makedirs(dir_path, exist_ok=True)

            # Write to temporary file
            with open(temp_path, 'w', encoding='utf-8') as f:
                f.write(serialized_json)
                f.flush()
                # Force write to disk
                try:
                    os.fsync(f.fileno())
                except Exception:
                    # fsync might not work on all systems, that's OK
                    pass

            # Atomic replace with Windows-safe retry behavior.
            self._atomic_replace(temp_path, filepath)
            if data_commit_callback is not None:
                # TABLETOP MODE: Publish the exact transformed payload only
                # after replacement succeeds and before releasing the file lock.
                data_commit_callback(filepath, submitted_data, data)
            # Suppress success messages - only log errors
            # logger.info(f"Successfully wrote {filepath}")
            
            return True
            
        except SafeWriteRejected as e:
            _file_operation_log(
                logging.WARNING,
                f"Rejected JSON write for {filepath}: {e}",
                "write_rejected",
            )

            if os.path.exists(temp_path):
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass

            return False
        except Exception as e:
            _file_operation_log(logging.ERROR, f"Error writing {filepath}: {e}", "write_error")
            
            # Clean up temp file if it exists
            if os.path.exists(temp_path):
                try:
                    os.unlink(temp_path)
                except:
                    pass
            
            # Restore backup if write failed
            if backup_path and os.path.exists(backup_path):
                try:
                    shutil.copy2(backup_path, filepath)
                    _file_operation_log(logging.INFO, f"Restored backup for {filepath}", "backup_restored")
                except Exception as restore_error:
                    _file_operation_log(
                        logging.ERROR,
                        f"Failed to restore backup: {restore_error}",
                        "backup_restore_error",
                    )
            
            return False
            
        finally:
            # Always release lock
            if lock_acquired:
                self.release_lock(filepath)
    
    def read_json(self, filepath: str, acquire_lock: bool = False) -> Optional[Dict[str, Any]]:
        """
        Safely read JSON file with optional locking.
        
        Args:
            filepath: Path to the JSON file
            acquire_lock: Whether to use file locking for read
            
        Returns:
            Dictionary containing JSON data, or None if error
        """
        _ensure_legacy_logging()
        filepath = str(filepath)
        lock_acquired = False
        
        try:
            # Acquire lock if requested (usually not needed for reads)
            if acquire_lock:
                self.acquire_lock(filepath)
                lock_acquired = True
            
            if not os.path.exists(filepath):
                _file_operation_log(logging.WARNING, f"File not found: {filepath}", "file_not_found")
                return None
            
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
                # Suppress success messages - only log errors
                # logger.debug(f"Successfully read {filepath}")
                return data
                
        except json.JSONDecodeError as e:
            _file_operation_log(logging.ERROR, f"Invalid JSON in {filepath}: {e}", "invalid_json")
            return None
        except Exception as e:
            _file_operation_log(logging.ERROR, f"Error reading {filepath}: {e}", "read_error")
            return None
        finally:
            if lock_acquired:
                self.release_lock(filepath)
    
    def cleanup_lock_files(self):
        """Clean up any remaining lock files (call on exit)"""
        for filepath in list(self.lock_files.keys()):
            self.release_lock(filepath)

# Global instance for convenience
atomic_writer = AtomicFileWriter()

# Convenience functions
def safe_write_json(filepath: str, data: Any,
                   create_backup: bool = True, acquire_lock: bool = True,
                   json_kwargs: Optional[Dict[str, Any]] = None,
                   _party_tracker_snapshot_targets: Optional[tuple[Any, ...]] = None,
                   _mint_character_id: bool = False,
                   _life_transition_context: str = "gameplay",
                   _delivered_life_transitions: Optional[frozenset[str]] = None,
                   ) -> bool:
    """Atomically write JSON data after entering any registered write guards."""
    # TABLETOP MODE: Load the domain guard even when a legacy standalone writer
    # reaches this common persistence boundary before the host runtime imports it.
    data_transformer = None
    data_commit_callback = None
    appended_transition = False
    canonical_party_tracker = False
    try:
        is_party_tracker_path = (
            _is_valid_filepath(filepath)
            and Path(filepath).name == "party_tracker.json"
        )
    except (OSError, TypeError, ValueError):
        is_party_tracker_path = False
    if is_party_tracker_path:
        from utils import pc_manager as _pc_manager

        canonical_party_tracker = _pc_manager.is_canonical_party_tracker_path(filepath)
        if canonical_party_tracker:
            data_transformer = _pc_manager.prepare_canonical_party_tracker_write
            # A caller cannot disable serialization for canonical party state.
            acquire_lock = True

            def refresh_party_snapshots(
                committed_path: str,
                submitted_data: Any,
                committed_data: Any,
            ) -> None:
                # TABLETOP MODE: Only tagged reads of this canonical path are
                # eligible for lifecycle refresh; plain dictionaries stay fail-closed.
                targets = (submitted_data,) + tuple(
                    _party_tracker_snapshot_targets or ()
                )
                seen_targets = set()
                for target in targets:
                    target_id = id(target)
                    if target_id in seen_targets:
                        continue
                    seen_targets.add(target_id)
                    _pc_manager.refresh_canonical_party_tracker_snapshot(
                        committed_path, target, committed_data
                    )

            data_commit_callback = refresh_party_snapshots

    # TABLETOP MODE: Protect live sheet identity under the same lock as the write.
    # Authored sources, backups and save snapshots are not live owner records.
    is_character_path = (
        _is_valid_filepath(filepath)
        and Path(filepath).suffix == ".json"
        and Path(os.path.abspath(filepath)).parent == Path.cwd() / "characters"
    )
    if is_character_path:
        from utils.character_state_hygiene import LIFE_TRANSITIONS_FIELD
        from utils.pc_manager import prepare_canonical_character_write

        def data_transformer(path: str, submitted: Any, current: Any, exists: bool) -> Any:
            nonlocal appended_transition
            updated = prepare_canonical_character_write(
                submitted, current, exists, _mint_character_id,
                _life_transition_context, _delivered_life_transitions,
            )
            if (
                isinstance(current, dict) and not _mint_character_id
                and _delivered_life_transitions is None
                and _life_transition_context != "reset"
            ):
                # Only a newly appended record replaces the history object.
                appended_transition = updated.get(LIFE_TRANSITIONS_FIELD) is not current.get(LIFE_TRANSITIONS_FIELD)
            return updated

        acquire_lock = True
    elif _mint_character_id or _delivered_life_transitions is not None:
        return False

    with _safe_write_json_guards_lock:
        guards = tuple(_safe_write_json_guards)
    with ExitStack() as guard_stack:
        for guard in guards:
            guard_stack.enter_context(guard(filepath, data))
        written = atomic_writer.write_json(
            filepath,
            data,
            create_backup,
            acquire_lock,
            json_kwargs,
            data_transformer=data_transformer,
            data_commit_callback=data_commit_callback,
            try_lock_once=_delivered_life_transitions is not None,
        )
    # TABLETOP MODE: Deliver only after successful replacement and guard/lock
    # release. An interrupted post-commit hook leaves the durable sheet for startup.
    if written and appended_transition:
        try:
            from core.memory.life_transition_delivery import deliver_life_transitions

            deliver_life_transitions(sheet_path=Path(os.path.abspath(filepath)))
        except Exception as exc:
            _file_operation_log(
                logging.WARNING, f"Life transition delivery deferred ({type(exc).__name__})",
                "life_transition_delivery",
            )
    return written


def register_safe_write_json_guard(guard: Callable[[str, Any], Any]) -> None:
    """Register a context-manager guard around atomic JSON writes.

    Guards are injected by domain owners; the party-tracker owner is loaded
    lazily only when a legacy writer targets a party-tracker filename.
    """
    if not callable(guard):
        raise TypeError("safe_write_json guard must be callable")
    with _safe_write_json_guards_lock:
        if guard not in _safe_write_json_guards:
            _safe_write_json_guards.append(guard)

def safe_read_json(filepath: str, acquire_lock: bool = False) -> Optional[Dict[str, Any]]:
    """Safely read JSON; canonical party snapshots retain their read baseline."""
    data = atomic_writer.read_json(filepath, acquire_lock)
    try:
        is_party_tracker_path = (
            _is_valid_filepath(filepath)
            and Path(filepath).name == "party_tracker.json"
        )
    except (OSError, TypeError, ValueError):
        is_party_tracker_path = False
    if is_party_tracker_path:
        from utils import pc_manager as _pc_manager

        if _pc_manager.is_canonical_party_tracker_path(filepath):
            return _pc_manager.tag_party_tracker_snapshot(filepath, data)
    return data

def cleanup_locks():
    """Clean up any remaining lock files"""
    atomic_writer.cleanup_lock_files()

# Example usage and migration guide
if __name__ == "__main__":
    # Test atomic write
    test_data = {"test": "data", "number": 42}
    
    print("Testing atomic file operations...")
    
    # Write test
    if safe_write_json("test_atomic.json", test_data):
        print("[OK] Write successful")
    else:
        print("[ERROR] Write failed")
    
    # Read test
    read_data = safe_read_json("test_atomic.json")
    if read_data == test_data:
        print("[OK] Read successful")
    else:
        print("[ERROR] Read failed")
    
    # Cleanup test file
    if os.path.exists("test_atomic.json"):
        os.unlink("test_atomic.json")
    if os.path.exists("test_atomic.json.bak"):
        os.unlink("test_atomic.json.bak")
    
    print("\nMigration guide:")
    print("Replace:")
    print('  with open("file.json", "w") as f:')
    print('      json.dump(data, f, indent=2)')
    print("\nWith:")
    print('  safe_write_json("file.json", data)')
    print("\nOr import and use:")
    print('  from utils.file_operations import safe_write_json, safe_read_json')
