# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free subprocess tests for managed-host signal shutdown."""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from utils.repo_paths import repository_root
from web.extensions.opentunnel_sharing.cleanup import (
    OWNER_RECORD_FILENAME,
    OwnedProcessRecord,
    load_owner_record,
    write_owner_record,
)
from web.extensions.opentunnel_sharing.profile_state import (
    DEFAULT_PROFILE,
    prepare_profile,
)
from web.extensions.opentunnel_sharing import profile_state


ROOT = repository_root()
SIGNAL_HOST_SCRIPT = r"""
import os
import signal
import socket
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from web.extensions.host_shutdown import (
    FORCED_SHUTDOWN_EXIT_CODE,
    INTENTIONAL_SHUTDOWN_EXIT_CODE,
    GracefulShutdownRequested,
    install_host_signal_shutdown,
)
from web.extensions.opentunnel_sharing.cleanup import (
    OwnedProcessRecord,
    clear_owner_record,
    write_owner_record,
)
from web.extensions.opentunnel_sharing.profile_state import prepare_profile

def write_atomic(path, value):
    temporary_path = path.with_name(
        path.name + ".tmp-" + str(os.getpid())
    )
    temporary_path.write_text(value, encoding="ascii")
    os.replace(temporary_path, path)

state_root = Path(os.environ["NEQ_TEST_STATE_ROOT"])
install_root = Path(os.environ["NEQ_TEST_INSTALL_ROOT"])
port_path = Path(os.environ["NEQ_TEST_PORT_FILE"])
cleanup_path = Path(os.environ["NEQ_TEST_CLEANUP_FILE"])
state = prepare_profile(
    state_root,
    install_marker="host-signal-test",
    profile="neq-share",
    create=False,
)
if state.state != "ready" or state.layout is None:
    raise SystemExit(10)
layout = state.layout
binary = (
    install_root
    / "runtime/opentunnel/v0.6.2/opentunnel-linux-arm64/opentunnel"
)
record = OwnedProcessRecord(
    profile="neq-share",
    uid=os.getuid(),
    pid=os.getpid(),
    creation_token="host-process-%d" % os.getpid(),
    exe_path=str(binary.resolve()),
    started_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    generation=1,
)
if os.environ.get("NEQ_TEST_WRITE_OWNER") == "1":
    if not write_owner_record(layout, record):
        raise SystemExit(11)
server = socket.socket()
server.bind(("127.0.0.1", 0))
server.listen(1)
shutdown = install_host_signal_shutdown(
    deadline_seconds=float(os.environ["NEQ_TEST_DEADLINE"])
)
if shutdown is None:
    raise SystemExit(12)
write_atomic(port_path, str(server.getsockname()[1]))
shutdown_requested = False
cleanup_ok = True
try:
    while True:
        time.sleep(0.05)
except GracefulShutdownRequested:
    shutdown_requested = True
finally:
    write_atomic(cleanup_path, "entered")
    if os.environ.get("NEQ_TEST_BLOCK_CLEANUP") == "1":
        threading.Event().wait(5.0)
    server.close()
    if os.environ.get("NEQ_TEST_CLEAR_OWNER") == "1":
        cleanup_ok = clear_owner_record(layout, record)
    shutdown.complete()
if shutdown_requested:
    raise SystemExit(
        INTENTIONAL_SHUTDOWN_EXIT_CODE
        if cleanup_ok
        else FORCED_SHUTDOWN_EXIT_CODE
    )
"""


class HostSignalShutdownTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
        tmp_root.mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="hsg-", dir=tmp_root))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.install_root = self.scratch / "install"
        self.install_root.mkdir(mode=0o700)
        self.state_root = self.scratch / "state"
        self.binary = (
            self.install_root
            / "runtime/opentunnel/v0.6.2/opentunnel-linux-arm64/opentunnel"
        )
        self.binary.parent.mkdir(mode=0o700, parents=True)
        self.binary.write_bytes(b"inert companion")
        self.binary.chmod(0o700)
        with (
            patch.object(profile_state, "_REPOSITORY_ROOT", self.install_root),
            patch.object(profile_state, "_INSTALL_ROOT", self.install_root),
        ):
            state = prepare_profile(
                self.state_root,
                install_marker="host-signal-test",
                profile=DEFAULT_PROFILE,
                create=True,
            )
        self.assertEqual(state.state, "ready")
        assert state.layout is not None
        self.layout = state.layout

    def _record(self, pid: int, token: str) -> OwnedProcessRecord:
        return OwnedProcessRecord(
            profile=DEFAULT_PROFILE,
            uid=os.getuid(),
            pid=pid,
            creation_token=token,
            exe_path=str(self.binary.resolve()),
            started_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            generation=1,
        )

    def _environment(
        self,
        *,
        write_owner: bool = True,
        clear_owner: bool = True,
        block_cleanup: bool = False,
        deadline: float = 6.0,
    ) -> tuple[dict[str, str], Path, Path]:
        port_path = self.scratch / "port"
        cleanup_path = self.scratch / "cleanup"
        environment = os.environ.copy()
        environment.update(
            {
                "PYTHONPATH": str(ROOT),
                "PYTHONDONTWRITEBYTECODE": "1",
                "TMPDIR": os.environ.get("TMPDIR", tempfile.gettempdir()),
                "NEQ_TEST_STATE_ROOT": str(self.state_root),
                "NEQ_TEST_INSTALL_ROOT": str(self.install_root),
                "NEQ_TEST_PORT_FILE": str(port_path),
                "NEQ_TEST_CLEANUP_FILE": str(cleanup_path),
                "NEQ_TEST_WRITE_OWNER": "1" if write_owner else "0",
                "NEQ_TEST_CLEAR_OWNER": "1" if clear_owner else "0",
                "NEQ_TEST_BLOCK_CLEANUP": "1" if block_cleanup else "0",
                "NEQ_TEST_DEADLINE": str(deadline),
            }
        )
        return environment, port_path, cleanup_path

    def _spawn_signal_host(
        self,
        *,
        write_owner: bool = True,
        clear_owner: bool = True,
        block_cleanup: bool = False,
        deadline: float = 6.0,
    ) -> tuple[subprocess.Popen[bytes], Path, Path]:
        environment, port_path, cleanup_path = self._environment(
            write_owner=write_owner,
            clear_owner=clear_owner,
            block_cleanup=block_cleanup,
            deadline=deadline,
        )
        process = subprocess.Popen(
            [sys.executable, "-c", SIGNAL_HOST_SCRIPT],
            cwd=str(ROOT),
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return process, port_path, cleanup_path

    def _wait_for_file(self, path: Path, timeout: float = 5.0) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.is_file():
                try:
                    contents = path.read_text(encoding="ascii")
                except OSError:
                    contents = ""
                if contents:
                    return contents
            if any(
                process.poll() is not None
                for process in getattr(self, "_children", [])
            ):
                break
            time.sleep(0.02)
        self.fail("subprocess_marker_timeout")
        return ""

    def _wait_for_host_port(self, port_path: Path, timeout: float = 5.0) -> int:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if port_path.is_file():
                try:
                    raw_port = port_path.read_text(encoding="ascii").strip()
                    port = int(raw_port)
                except (OSError, ValueError):
                    port = 0
                if 0 < port <= 65535:
                    probe = socket.socket()
                    try:
                        if probe.connect_ex(("127.0.0.1", port)) == 0:
                            return port
                    finally:
                        probe.close()
            time.sleep(0.02)
        self.fail("subprocess_port_timeout")
        return 0

    def test_sigterm_clears_own_record_exits_91_and_frees_port(self) -> None:
        process, port_path, _cleanup_path = self._spawn_signal_host()
        self._children = [process]
        port = self._wait_for_host_port(port_path)

        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(timeout=4.0), 91)
        self.assertEqual(load_owner_record(self.layout).state, "absent")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))

    def test_sigterm_with_foreign_record_leaves_record_untouched(self) -> None:
        foreign = self._record(os.getpid(), "foreign-process-token")
        owner_path = self.layout.state_home / OWNER_RECORD_FILENAME
        self.assertTrue(write_owner_record(self.layout, foreign))
        before = owner_path.read_bytes()
        process, port_path, _cleanup_path = self._spawn_signal_host(
            write_owner=False,
            clear_owner=True,
        )
        self._children = [process]
        self._wait_for_host_port(port_path)

        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(timeout=4.0), 92)
        self.assertEqual(owner_path.read_bytes(), before)
        self.assertEqual(load_owner_record(self.layout).record, foreign)

    def test_sighup_uses_the_same_graceful_path(self) -> None:
        if not hasattr(signal, "SIGHUP"):
            self.skipTest("SIGHUP is unavailable")
        process, port_path, _cleanup_path = self._spawn_signal_host()
        self._children = [process]
        self._wait_for_host_port(port_path)

        process.send_signal(signal.SIGHUP)

        self.assertEqual(process.wait(timeout=4.0), 91)
        self.assertEqual(load_owner_record(self.layout).state, "absent")

    def test_second_signal_forces_immediate_nonzero_exit(self) -> None:
        process, port_path, cleanup_path = self._spawn_signal_host(
            block_cleanup=True,
            deadline=10.0,
        )
        self._children = [process]
        self._wait_for_host_port(port_path)
        process.send_signal(signal.SIGTERM)
        self._wait_for_file(cleanup_path)
        started = time.monotonic()

        process.send_signal(signal.SIGTERM)

        self.assertEqual(process.wait(timeout=2.0), 92)
        self.assertLess(time.monotonic() - started, 1.5)

    def test_watchdog_forces_nonzero_exit_when_cleanup_deadline_expires(self) -> None:
        process, port_path, _cleanup_path = self._spawn_signal_host(
            block_cleanup=True,
            deadline=0.25,
        )
        self._children = [process]
        self._wait_for_host_port(port_path)
        started = time.monotonic()

        process.send_signal(signal.SIGTERM)

        self.assertEqual(process.wait(timeout=2.0), 92)
        self.assertLess(time.monotonic() - started, 1.5)

    def test_sigint_keeps_keyboard_interrupt_behavior(self) -> None:
        marker = self.scratch / "keyboard-interrupt"
        ready = self.scratch / "sigint-ready"
        script = r"""
import os
import signal
import sys
import time
from pathlib import Path
from web.extensions.host_shutdown import install_host_signal_shutdown

def write_atomic(path, value):
    target = Path(path)
    temporary = target.with_name(target.name + ".tmp-" + str(os.getpid()))
    temporary.write_text(value, encoding="ascii")
    os.replace(temporary, target)

before = signal.getsignal(signal.SIGINT)
shutdown = install_host_signal_shutdown()
if shutdown is None or signal.getsignal(signal.SIGINT) is not before:
    raise SystemExit(10)
try:
    write_atomic(sys.argv[1], "ready")
    while True:
        time.sleep(0.05)
except KeyboardInterrupt:
    write_atomic(sys.argv[2], "keyboard")
    shutdown.complete()
    raise SystemExit(130)
"""
        process = subprocess.Popen(
            [sys.executable, "-c", script, str(ready), str(marker)],
            cwd=str(ROOT),
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self._children = [process]
        self._wait_for_file(ready)
        process.send_signal(signal.SIGINT)

        self.assertEqual(process.wait(timeout=3.0), 130)
        self.assertEqual(marker.read_text(encoding="ascii"), "keyboard")

    def test_launcher_forwards_sigterm_and_does_not_restart_fake_child(self) -> None:
        fake_child = self.scratch / "fake_web.py"
        launch_count = self.scratch / "launch-count"
        started_path = self.scratch / "fake-child-started"
        forwarded_path = self.scratch / "fake-child-sigterm"
        fake_child.write_text(
            "import os, signal, time\n"
            "from pathlib import Path\n"
            "count = Path(os.environ['NEQ_FAKE_LAUNCH_COUNT'])\n"
            "with count.open('a', encoding='ascii') as stream:\n"
            "    stream.write('start\\n')\n"
            "def write_atomic(path, value):\n"
            "    target = Path(path)\n"
            "    temporary = target.with_name(target.name + '.tmp-' + str(os.getpid()))\n"
            "    temporary.write_text(value, encoding='ascii')\n"
            "    os.replace(temporary, target)\n"
            "def stop(_signum, _frame):\n"
            "    write_atomic(os.environ['NEQ_FAKE_FORWARDED'], 'sigterm')\n"
            "    raise SystemExit(91)\n"
            "signal.signal(signal.SIGTERM, stop)\n"
            "write_atomic(os.environ['NEQ_FAKE_STARTED'], 'ready')\n"
            "while True:\n"
            "    time.sleep(0.05)\n",
            encoding="ascii",
        )
        fake_root = self.scratch / "fake-root"
        fake_root.mkdir()
        (fake_root / "config.py").write_text("", encoding="ascii")
        launcher_driver = r"""
import sys
from pathlib import Path
from types import SimpleNamespace
import run_web

root = Path(sys.argv[1])
fake_child = Path(sys.argv[2])
run_web.INSTALL_ROOT = root
def resolve(path, root=None):
    base = Path(root) if root is not None else Path(sys.argv[1])
    return fake_child if path == "web/web_interface.py" else base / path
run_web.resolve_repository_path = resolve
sys.modules["config"] = SimpleNamespace(WEB_PORT=8360)
raise SystemExit(run_web.main())
"""
        launcher = subprocess.Popen(
            [
                sys.executable,
                "-c",
                launcher_driver,
                str(fake_root),
                str(fake_child),
            ],
            cwd=str(ROOT),
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NEQ_OPEN_BROWSER": "0",
                "NEQ_FAKE_LAUNCH_COUNT": str(launch_count),
                "NEQ_FAKE_STARTED": str(started_path),
                "NEQ_FAKE_FORWARDED": str(forwarded_path),
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        self._children = [launcher]
        self._wait_for_file(started_path)

        launcher.send_signal(signal.SIGTERM)
        _, stderr = launcher.communicate(timeout=5.0)

        self.assertEqual(launcher.returncode, 91, stderr.decode("utf-8"))
        self.assertEqual(forwarded_path.read_text(encoding="ascii"), "sigterm")
        self.assertEqual(launch_count.read_text(encoding="ascii").splitlines(), ["start"])

    def test_real_flask_socketio_run_unwinds_on_sigterm(self) -> None:
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        script = r"""
import signal
import sys
from web.extensions.host_shutdown import (
    GracefulShutdownRequested,
    install_host_signal_shutdown,
)

before = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP))
import web.web_interface as web
after = (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP))
if before != after:
    raise SystemExit(10)
shutdown = install_host_signal_shutdown()
if shutdown is None:
    raise SystemExit(11)
requested = False
cleanup_ok = True
try:
    web.socketio.run(
        web.app,
        host="127.0.0.1",
        port=int(sys.argv[1]),
        debug=False,
        use_reloader=False,
        allow_unsafe_werkzeug=True,
    )
except GracefulShutdownRequested:
    requested = True
finally:
    cleanup_ok = web._stop_player_dev_listener()
    shutdown.complete()
if not requested:
    raise SystemExit(12)
raise SystemExit(91 if cleanup_ok else 92)
"""
        process = subprocess.Popen(
            [sys.executable, "-c", script, str(port)],
            cwd=str(ROOT),
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NEQ_OPEN_BROWSER": "0",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        self._children = [process]
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if process.poll() is not None:
                _stdout, stderr = process.communicate()
                self.fail("real_socketio_host_exited_early: " + stderr.decode("utf-8"))
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            process.kill()
            process.wait(timeout=2.0)
            self.fail("real_socketio_host_start_timeout")

        process.send_signal(signal.SIGTERM)
        _stdout, stderr = process.communicate(timeout=8.0)

        self.assertEqual(process.returncode, 91, stderr.decode("utf-8"))
        with socket.socket() as probe:
            self.assertNotEqual(
                probe.connect_ex(("127.0.0.1", port)),
                0,
                "host_port_still_listening_after_shutdown",
            )

    def test_signal_during_listener_cleanup_preserves_handle_for_retry(self) -> None:
        script = r"""
from web.extensions.host_shutdown import GracefulShutdownRequested
from web import web_interface

class InterruptOnceListener:
    def __init__(self):
        self.stop_calls = 0
    def stop(self):
        self.stop_calls += 1
        if self.stop_calls == 1:
            raise GracefulShutdownRequested()

previous_listener = web_interface._player_dev_listener
previous_service = web_interface._player_sharing_service
listener = InterruptOnceListener()
web_interface._player_dev_listener = listener
web_interface._player_sharing_service = None
try:
    try:
        web_interface._stop_player_dev_listener()
    except GracefulShutdownRequested:
        pass
    else:
        raise AssertionError("signal_did_not_interrupt_listener_cleanup")
    if web_interface._player_dev_listener is not listener:
        raise AssertionError("listener_handle_not_preserved")
    if not web_interface._stop_player_dev_listener():
        raise AssertionError("listener_cleanup_retry_failed")
    if listener.stop_calls != 2 or web_interface._player_dev_listener is not None:
        raise AssertionError("listener_cleanup_retry_contract_failed")
finally:
    web_interface._player_dev_listener = previous_listener
    web_interface._player_sharing_service = previous_service
"""
        checked = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(ROOT),
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
        )
        self.assertEqual(checked.returncode, 0, checked.stderr.decode("utf-8"))

    def test_import_and_non_main_thread_do_not_install_signal_handlers(self) -> None:
        script = (
            "import signal; before=(signal.getsignal(signal.SIGTERM), "
            "signal.getsignal(signal.SIGHUP)); import web.web_interface; "
            "after=(signal.getsignal(signal.SIGTERM), "
            "signal.getsignal(signal.SIGHUP)); raise SystemExit(0 if before==after else 1)"
        )
        imported = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(ROOT),
            env={
                **os.environ,
                "PYTHONPATH": str(ROOT),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
        )
        self.assertEqual(imported.returncode, 0, imported.stderr.decode("utf-8"))

        from web.extensions.host_shutdown import install_host_signal_shutdown

        before = signal.getsignal(signal.SIGTERM)
        returned: list[object] = []
        thread = threading.Thread(
            target=lambda: returned.append(install_host_signal_shutdown())
        )
        thread.start()
        thread.join(timeout=2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(returned, [None])
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_signal_module_has_no_party_size_dependency(self) -> None:
        import inspect

        from web.extensions.host_shutdown import (
            HOST_SIGNAL_SHUTDOWN_DEADLINE_SECONDS,
            HostSignalShutdown,
        )

        self.assertNotIn("party_size", inspect.signature(HostSignalShutdown).parameters)
        self.assertNotIn("party_size", inspect.signature(HostSignalShutdown.install).parameters)
        self.assertEqual(HOST_SIGNAL_SHUTDOWN_DEADLINE_SECONDS, 6.0)


class ManagedHostLauncherReturnCodeTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp_root = ROOT / "tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        self.scratch = Path(tempfile.mkdtemp(prefix="n3-launcher-", dir=tmp_root))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.local_tmp = self.scratch / "tmp"
        self.local_tmp.mkdir()

    def test_managed_host_launcher_propagates_exit_codes_to_graceful_classifier(
        self,
    ) -> None:
        from scripts import n3_live_lifecycle_gate as gate

        launcher_argv = gate._managed_host_argv(sys.executable)
        self.assertEqual(
            launcher_argv,
            [
                sys.executable,
                "-c",
                "import sys, run_web; sys.exit(run_web.main())",
            ],
        )

        class _FreePortInspector:
            def inspect(self, port: int):
                return gate.preflight_gate.PortObservation(port, "free")

        def run_case(
            label: str, exit_codes: tuple[int, ...]
        ) -> tuple[int, bool, list[str]]:
            install_root = self.scratch / ("launcher-" + label)
            install_root.mkdir()
            shutil.copyfile(ROOT / "run_web.py", install_root / "run_web.py")
            (install_root / "config.py").write_text(
                "WEB_PORT = 8360\n", encoding="ascii"
            )
            utils_dir = install_root / "utils"
            utils_dir.mkdir()
            (utils_dir / "__init__.py").write_text("", encoding="ascii")
            (utils_dir / "repo_paths.py").write_text(
                "from pathlib import Path\n"
                "_ROOT = Path(__file__).resolve().parents[1]\n"
                "def repository_root():\n"
                "    return _ROOT\n"
                "def resolve_repository_path(path, root=None):\n"
                "    return (Path(root) if root is not None else _ROOT) / path\n",
                encoding="ascii",
            )
            web_dir = install_root / "web"
            web_dir.mkdir()
            launch_count = self.scratch / (label + "-launch-count")
            (web_dir / "web_interface.py").write_text(
                "import os\n"
                "from pathlib import Path\n"
                "counter = Path(os.environ['NEQ_TEST_LAUNCH_COUNT'])\n"
                "with counter.open('a', encoding='ascii') as stream:\n"
                "    stream.write('start\\n')\n"
                "codes = [int(value) for value in "
                "os.environ['NEQ_TEST_EXIT_CODES'].split(',')]\n"
                "index = len(counter.read_text(encoding='ascii').splitlines()) - 1\n"
                "raise SystemExit(codes[min(index, len(codes) - 1)])\n",
                encoding="ascii",
            )
            harness = gate.ManagedHostHarness(
                ROOT,
                install_root,
                self.scratch / (label + "-state"),
                "n3-launch-" + label,
                port_inspector=_FreePortInspector(),
                poll_interval=0.02,
            )
            environment = os.environ.copy()
            environment.update(
                {
                    "PYTHONPATH": str(install_root),
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "NEQ_OPEN_BROWSER": "0",
                    "NEQ_TEST_LAUNCH_COUNT": str(launch_count),
                    "NEQ_TEST_EXIT_CODES": ",".join(
                        str(code) for code in exit_codes
                    ),
                    "TMPDIR": str(self.local_tmp),
                }
            )
            process = subprocess.Popen(
                launcher_argv,
                cwd=str(install_root),
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                start_new_session=True,
            )
            harness.process = process
            try:
                graceful = harness._wait_for_graceful_exit(6.0)
                _stdout, stderr = process.communicate(timeout=1.0)
                self.assertEqual(
                    process.returncode,
                    exit_codes[-1],
                    stderr.decode("utf-8"),
                )
            except BaseException:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.communicate(timeout=2.0)
                raise
            starts = launch_count.read_text(encoding="ascii").splitlines()
            return int(process.returncode), graceful, starts

        code_91, graceful_91, starts_91 = run_case("exit-91", (91,))
        self.assertEqual(code_91, 91)
        self.assertTrue(graceful_91)
        self.assertEqual(starts_91, ["start"])

        code_92, graceful_92, starts_92 = run_case("exit-92", (92,))
        self.assertEqual(code_92, 92)
        self.assertFalse(graceful_92)
        self.assertEqual(starts_92, ["start"])

        code_0, graceful_0, starts_0 = run_case("exit-0", (0, 92))
        self.assertEqual(code_0, 92)
        self.assertFalse(graceful_0)
        self.assertEqual(starts_0, ["start", "start"])


if __name__ == "__main__":
    unittest.main()
