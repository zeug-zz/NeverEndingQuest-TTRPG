# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Provider-free safety tests for the Firelight G1 disposable corpus helper."""

from __future__ import annotations

import builtins
import contextlib
import hashlib
import io
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Callable
from unittest import mock

from scripts import firelight_g1_offline_spike as spike


def _hash_tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _guard_protected_input_reads(
    opener: Callable[..., Any],
    protected_roots: tuple[Path, ...],
) -> Callable[..., Any]:
    def guarded_open(path: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            candidate_value = os.fspath(path)
        except TypeError:
            candidate_value = None
        if isinstance(candidate_value, bytes):
            candidate_value = os.fsdecode(candidate_value)
        if isinstance(candidate_value, str):
            candidate = Path(os.path.abspath(candidate_value))
            for protected_root in protected_roots:
                try:
                    candidate.relative_to(protected_root)
                except ValueError:
                    continue
                raise AssertionError(
                    "test attempted to access protected input: %s" % candidate
                )
        return opener(path, *args, **kwargs)

    return guarded_open


def _write_synthetic_baseline_bundle(
    source_root: Path, source_id: str, party_size: int
) -> None:
    """Create a hash-pinned approved-ID fixture without using real FR-12 data."""
    if spike.BASELINE_IDS.get(party_size) != source_id:
        raise ValueError("synthetic baseline fixture must use an approved source ID")
    source_root.mkdir(parents=True, exist_ok=False)
    party_names = spike.seed_combat_capture._party_names(party_size)
    records: dict[str, Any] = {
        "party_tracker.json": {"partyMembers": party_names},
    }
    projected_characters: dict[str, Any] = {}
    for name in party_names:
        character_path = "characters/%s.json" % name.lower().replace(" ", "_")
        character = {
            "character_type": "player",
            "type": "player",
            "currency": {"gold": 0},
            "experience_points": 0,
            "inventory": [],
            "resource_state": {},
        }
        records[character_path] = character
        projected_characters[character_path] = {
            key: character[key]
            for key in (
                "currency",
                "experience_points",
                "inventory",
                "resource_state",
            )
        }
    snapshot = {
        "records": records,
        "mechanical_projection": {
            "partyMembers": party_names,
            "characters": projected_characters,
        },
    }

    before_path = "snapshots/before-run.json"
    after_path = "snapshots/after-run.json"
    step_paths = []
    spike._write_json(source_root / before_path, snapshot)
    for step_number in range(1, 6):
        before_step = "snapshots/step-%02d-before.json" % step_number
        after_step = "snapshots/step-%02d-after.json" % step_number
        spike._write_json(source_root / before_step, snapshot)
        spike._write_json(source_root / after_step, snapshot)
        step_paths.extend((before_step, after_step))
    spike._write_json(source_root / after_path, snapshot)

    checks_path = "checks.json"
    spike._write_json(source_root / checks_path, {
        "checks": [{
            "id": "synthetic-baseline-integrity",
            "required": True,
            "status": "PASS",
        }],
    })
    trace_path = "trace.jsonl"
    spike._write_text(
        source_root / trace_path,
        json.dumps({"event_type": "synthetic_baseline_fixture"}) + "\n",
    )
    artifacts = {
        "before_snapshot": before_path,
        "after_snapshot": after_path,
        "step_snapshots": step_paths,
        "checks": checks_path,
        "trace": trace_path,
    }
    spike._write_json(source_root / "manifest.json", {
        "schema_version": 1,
        "source_id": source_id,
        "party_size": party_size,
        "artifacts": artifacts,
        "artifact_sha256": spike._file_hashes(source_root),
    })


def _write_synthetic_engine_bundle(
    build_root: Path, *, matching: bool
) -> tuple[Path, str]:
    """Create a non-executable placeholder with checksum/build provenance."""
    build_dir = build_root / "build"
    release_dir = build_root / "release"
    source_dir = build_root / "source"
    build_dir.mkdir(parents=True, exist_ok=True)
    release_dir.mkdir(parents=True, exist_ok=True)
    engine_name = "firelight-apply-" + spike._host_platform().replace("/", "-")
    engine_path = build_dir / engine_name
    engine_bytes = b"provider-free-test-binary-placeholder"
    engine_path.write_bytes(engine_bytes)
    actual_hash = hashlib.sha256(engine_bytes).hexdigest()
    expected_hash = actual_hash if matching else "0" * 64
    sums_path = release_dir / "SHA256SUMS"
    sums_path.write_text(
        "%s  %s\n" % (expected_hash, engine_name), encoding="ascii"
    )
    sums_hash = hashlib.sha256(sums_path.read_bytes()).hexdigest()
    build_record = {
        "platform": spike._host_platform(),
        "source_commit": spike.FIRELIGHT_COMMIT,
        "outputs": [{
            "name": engine_name,
            "expected_sha256": expected_hash,
            "actual_sha256": actual_hash if matching else expected_hash,
            "comparison": "MATCH",
        }],
    }
    spike._write_json(build_dir / "build-record.json", build_record)
    for relative_path in (
        "docs/CHARACTER_STATS.md",
        "docs/GRAMMAR.md",
        "docs/ITEM_CATALOG.md",
        "docs/LIVE_STATE.md",
        "docs/TIMED_EFFECTS.md",
        "docs/WORLD_MAP.md",
        "examples/srd-stats/world.nql",
    ):
        fixture_path = source_dir / relative_path
        fixture_path.parent.mkdir(parents=True, exist_ok=True)
        fixture_path.write_text(
            "Synthetic test evidence for %s.\n" % relative_path,
            encoding="utf-8",
        )
    return engine_path, sums_hash


class FirelightG1OfflineSpikeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        spike.SPIKE_ROOT.mkdir(parents=True, exist_ok=True)
        cls.test_root = Path(tempfile.mkdtemp(prefix="test-g1-", dir=str(spike.SPIKE_ROOT)))
        cls.baseline_source_root = cls.test_root / "synthetic-baselines"
        cls.engine_source_root = cls.test_root / "synthetic-firelight-source"
        cls.original_protected_roots = (
            Path(spike.PROJECT_ROOT / "tmp" / "baseline-inputs"),
            Path(spike.PROJECT_ROOT / "tmp" / "firelight-src"),
        )
        cls._patchers = [
            mock.patch.object(
                spike, "BASELINE_SOURCE_ROOT", cls.baseline_source_root
            ),
            mock.patch.object(
                spike, "FIRELIGHT_SOURCE_ROOT", cls.engine_source_root
            ),
        ]
        for patcher in cls._patchers:
            patcher.start()
        for party_size, source_id in sorted(spike.BASELINE_IDS.items()):
            _write_synthetic_baseline_bundle(
                cls.baseline_source_root / source_id,
                source_id,
                party_size,
            )
        cls.engine_path, cls.engine_sums_hash = _write_synthetic_engine_bundle(
            cls.engine_source_root / "g1-class-fixture", matching=True
        )
        cls._patchers.append(mock.patch.object(
            spike, "RELEASE_SHA256SUMS_SHA256", cls.engine_sums_hash
        ))
        cls._patchers[-1].start()
        cls._protected_input_guard_patchers = [
            mock.patch.object(
                Path,
                "open",
                new=_guard_protected_input_reads(
                    Path.open, cls.original_protected_roots
                ),
            ),
            mock.patch.object(
                builtins,
                "open",
                new=_guard_protected_input_reads(
                    builtins.open, cls.original_protected_roots
                ),
            ),
            mock.patch.object(
                io,
                "open",
                new=_guard_protected_input_reads(
                    io.open, cls.original_protected_roots
                ),
            ),
            mock.patch.object(
                os,
                "open",
                new=_guard_protected_input_reads(
                    os.open, cls.original_protected_roots
                ),
            ),
        ]
        for patcher in cls._protected_input_guard_patchers:
            patcher.start()
        cls.corpus_root = cls.test_root / "corpus"
        cls.module_before = _hash_tree(spike.CAPTURE_ARENA_SOURCE)
        cls.p1_before = _hash_tree(
            cls.baseline_source_root / spike.BASELINE_IDS[1]
        )
        cls.p4_before = _hash_tree(
            cls.baseline_source_root / spike.BASELINE_IDS[4]
        )
        cls.manifest = spike.prepare_corpus(cls.corpus_root)

    @classmethod
    def tearDownClass(cls) -> None:
        resolved = spike._contained_path(cls.test_root, spike.SPIKE_ROOT)
        shutil.rmtree(resolved)
        for patcher in reversed(cls._protected_input_guard_patchers):
            patcher.stop()
        for patcher in reversed(cls._patchers):
            patcher.stop()

    def test_corpus_records_party_shapes_stress_count_and_local_paths(self) -> None:
        manifest = spike.verify_corpus(self.corpus_root)
        self.assertEqual([row["party_size"] for row in manifest["party_shapes"]], [1, 4])
        self.assertEqual(manifest["stress_world"]["item_count"], 10000)
        self.assertEqual(manifest["seed_source"]["seed_profile_id"], "g4/narrator-dialogue-travel")
        self.assertEqual(
            [row["source_id"] for row in manifest["baseline_sources"]],
            ["fr12-narr-p1-06", "fr12-narr-p4-06"],
        )
        for relative_path in manifest["artifact_sha256"]:
            path = spike._manifest_path(self.corpus_root, relative_path)
            self.assertTrue(path.is_file())
            self.assertIn(self.corpus_root.resolve(), path.parents)

    def test_fixture_route_durations_are_only_in_disposable_worlds(self) -> None:
        for shape in self.manifest["party_shapes"]:
            source_path = spike._manifest_path(self.corpus_root, shape["world_source"])
            source = source_path.read_text(encoding="utf-8")
            route_ticks = spike._ROUTE_TICKS_PATTERN.findall(source)
            self.assertEqual(len(route_ticks), 3)
            self.assertTrue(all(int(value) == spike.FIXTURE_ROUTE_TICKS for value in route_ticks))
        authored_map = spike.CAPTURE_ARENA_SOURCE / "map_CTR001.json"
        self.assertNotIn('"ticks"', authored_map.read_text(encoding="utf-8"))

    def test_preparation_does_not_mutate_capture_or_baseline_inputs(self) -> None:
        self.assertEqual(_hash_tree(spike.CAPTURE_ARENA_SOURCE), self.module_before)
        self.assertEqual(
            _hash_tree(self.baseline_source_root / spike.BASELINE_IDS[1]),
            self.p1_before,
        )
        self.assertEqual(
            _hash_tree(self.baseline_source_root / spike.BASELINE_IDS[4]),
            self.p4_before,
        )

    def test_suite_guard_rejects_real_baseline_and_engine_input_reads(self) -> None:
        self.assertEqual(spike.BASELINE_SOURCE_ROOT, self.baseline_source_root)
        self.assertEqual(spike.FIRELIGHT_SOURCE_ROOT, self.engine_source_root)
        for root in self.original_protected_roots:
            forbidden_file = root / "guard-must-reject-before-open"
            open_attempts = (
                lambda: forbidden_file.open("rb"),
                lambda: builtins.open(forbidden_file, "rb"),
                lambda: io.open(forbidden_file, "rb"),
                lambda: os.open(forbidden_file, os.O_RDONLY),
            )
            for open_attempt in open_attempts:
                with self.subTest(root=root, opener=open_attempt):
                    with self.assertRaisesRegex(
                        AssertionError, "attempted to access protected input"
                    ):
                        open_attempt()

    def _copy_capture_source(
        self, directory_name: str, *, include_backup: bool
    ) -> Path:
        source_root = self.test_root / directory_name
        shutil.copytree(spike.CAPTURE_ARENA_SOURCE, source_root)
        areas_dir = source_root / "areas"
        live_path = areas_dir / "CTR001.json"
        hidden_live_path = areas_dir / "CTR001.json.off"
        backup_path = areas_dir / "CTR001_BU.json"
        if live_path.exists():
            live_path.unlink()
        if hidden_live_path.exists():
            hidden_live_path.unlink()
        if not include_backup and backup_path.exists():
            backup_path.unlink()
        return source_root

    def test_prepare_hydrates_backup_only_copy_and_records_hashes(self) -> None:
        repository_source = spike.CAPTURE_ARENA_SOURCE
        repository_before = _hash_tree(repository_source)
        source_copy = self._copy_capture_source(
            "capture-source-only-backup",
            include_backup=True,
        )
        source_before = spike._tree_sha256(source_copy)
        source_live = source_copy / "areas" / "CTR001.json"
        source_backup = source_copy / "areas" / "CTR001_BU.json"
        self.assertFalse(source_live.exists())
        self.assertTrue(source_backup.is_file())

        run_root = self.test_root / "hydrated-corpus"
        with mock.patch.object(spike, "CAPTURE_ARENA_SOURCE", source_copy):
            manifest = spike.prepare_corpus(run_root)
            verified = spike.verify_corpus(run_root)

        self.assertEqual(_hash_tree(repository_source), repository_before)
        self.assertEqual(spike._tree_sha256(source_copy), source_before)
        hydrations = manifest["capture_arena_area_hydrations"]
        self.assertEqual(
            {record["capture_copy"] for record in hydrations},
            {"capture-arena-p1", "capture-arena-p4"},
        )
        self.assertEqual(verified["capture_arena_area_hydrations"], hydrations)
        for record in hydrations:
            with self.subTest(capture_copy=record["capture_copy"]):
                self.assertTrue(record["hydrated"])
                backup_path = spike._manifest_path(run_root, record["backup_path"])
                live_path = spike._manifest_path(run_root, record["live_path"])
                self.assertEqual(
                    spike._sha256(backup_path), record["backup_sha256"]
                )
                self.assertEqual(spike._sha256(live_path), record["live_sha256"])
                self.assertEqual(record["backup_sha256"], record["live_sha256"])
                live_area_files = [
                    path for path in live_path.parent.glob("*.json")
                    if path.is_file() and not path.name.endswith("_BU.json")
                ]
                self.assertEqual(live_area_files, [live_path])

    def test_prepare_without_live_area_or_backup_still_fails(self) -> None:
        repository_source = spike.CAPTURE_ARENA_SOURCE
        repository_before = _hash_tree(repository_source)
        source_copy = self._copy_capture_source(
            "capture-source-without-area",
            include_backup=False,
        )
        self.assertFalse((source_copy / "areas" / "CTR001.json").exists())
        self.assertFalse((source_copy / "areas" / "CTR001_BU.json").exists())

        run_root = self.test_root / "missing-area-corpus"
        try:
            with mock.patch.object(spike, "CAPTURE_ARENA_SOURCE", source_copy):
                with self.assertRaisesRegex(
                    ValueError,
                    "Capture Arena fixture must have exactly one live area file",
                ):
                    spike.prepare_corpus(run_root)
        finally:
            if run_root.exists():
                shutil.rmtree(spike._contained_path(run_root, spike.SPIKE_ROOT))
        self.assertEqual(_hash_tree(repository_source), repository_before)

    def test_corpus_artifact_checksum_mismatch_is_rejected(self) -> None:
        world_path = spike._manifest_path(
            self.corpus_root, self.manifest["party_shapes"][0]["world_source"]
        )
        original = world_path.read_bytes()
        world_path.write_bytes(original + b"# tampered\n")
        try:
            with self.assertRaisesRegex(ValueError, "artifact checksum mismatch"):
                spike.verify_corpus(self.corpus_root)
        finally:
            world_path.write_bytes(original)

    def test_measurement_method_remains_unfrozen_and_future_paths_are_stubs(self) -> None:
        manifest = spike.verify_corpus(self.corpus_root)
        self.assertEqual(manifest["measurement_status"], "NOT_STARTED")
        self.assertEqual(manifest["sampling_method"]["status"], "NOT_FIXED_BY_RULING")
        self.assertIsNone(manifest["sampling_method"]["sample_count"])
        self.assertIsNone(manifest["sampling_method"]["warmup_count"])
        with self.assertRaisesRegex(ValueError, "frozen-method.json"):
            spike.verify_corpus_for_measurement(self.corpus_root)
        with self.assertRaisesRegex(ValueError, "frozen-method.json"):
            spike.measure_corpus(self.corpus_root, self.corpus_root / "missing-engine")
        with self.assertRaisesRegex(ValueError, "outside its approved root"):
            spike.replay_session(self.corpus_root, self.corpus_root)

    def _fake_gap_engine_info(self) -> dict[str, Any]:
        return spike._verified_engine(self.engine_path)

    def _write_gap_report_with_failed_probes(self, run_root: Path) -> dict[str, Any]:
        engine_info = self._fake_gap_engine_info()
        with (
            mock.patch.object(
                spike,
                "_verified_smoke_engine",
                return_value=(engine_info, None),
            ),
            mock.patch.object(
                spike.subprocess,
                "run",
                side_effect=OSError("simulated offline probe failure"),
            ),
        ):
            return spike.report_gaps(run_root)

    def _measure_synthetic_corpus(
        self, run_root: Path, *, budget_miss: bool
    ) -> dict[str, Any]:
        engine_info = {
            "engine_name": self.engine_path.name,
            "engine_path": self.engine_path,
            "engine_sha256": "a" * 64,
            "release_sha256sums_sha256": "b" * 64,
            "source_commit": spike.FIRELIGHT_COMMIT,
            "platform": spike._host_platform(),
        }
        manifest = spike.verify_corpus(run_root)
        stress_world = manifest["stress_world"]["world_source"]

        def measured_observation(
            _root: Path,
            _engine_info: dict[str, Any],
            world_name: str,
            project_world: Callable[[], tuple[str, int]],
        ) -> dict[str, Any]:
            world_source, item_count = project_world()
            if budget_miss and world_name == stress_world:
                timings = {
                    "projection": 10_000_000,
                    "process_call": 53_810_000,
                    "writeback_document": 30_090_000,
                    "total": 100_000_000,
                }
            else:
                timings = {
                    "projection": 10_000_000,
                    "process_call": 20_000_000,
                    "writeback_document": 5_000_000,
                    "total": 35_000_000,
                }
            source_bytes = world_source.encode("utf-8")
            return {
                "timings_ns": timings,
                "item_count": item_count,
                "world_source_size_utf8_bytes": len(source_bytes),
                "world_source_sha256": hashlib.sha256(source_bytes).hexdigest(),
            }

        with (
            mock.patch.object(spike, "_verified_engine", return_value=engine_info),
            mock.patch.object(
                spike,
                "_staged_engine_for_run",
                return_value=contextlib.nullcontext(engine_info),
            ),
            mock.patch.object(
                spike, "_run_measured_call", side_effect=measured_observation
            ),
        ):
            return spike.measure_corpus(run_root, self.engine_path)

    def _prepare_measured_report_run(
        self, run_id: str, *, budget_miss: bool
    ) -> tuple[Path, dict[str, Any], bytes]:
        run_root = self._copy_run(run_id)
        for party_size in (1, 4):
            spike.replay_session(
                run_root,
                spike.BASELINE_SOURCE_ROOT / spike.BASELINE_IDS[party_size],
            )
        self._write_gap_report_with_failed_probes(run_root)
        gap_report_bytes = (run_root / "gap-report.json").read_bytes()
        spike.freeze_method(run_root, sample_count=2, warmup_count=1)
        measurement = self._measure_synthetic_corpus(
            run_root, budget_miss=budget_miss
        )
        self.assertEqual((run_root / "gap-report.json").read_bytes(), gap_report_bytes)
        return run_root, measurement, gap_report_bytes

    def _rewrite_gap_report_snapshot(
        self,
        run_root: Path,
        mutate: Callable[[dict[str, Any]], None],
    ) -> None:
        report_path = run_root / "gap-report.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        mutate(report)
        spike._write_json(report_path, report)

        manifest_path = run_root / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        report_sha256 = spike._sha256(report_path)
        manifest["artifact_sha256"]["gap-report.json"] = report_sha256
        manifest["gap_report"]["sha256"] = report_sha256
        spike._write_json(manifest_path, manifest)

    def _run_local_engine_bundle(self, run_root: Path) -> tuple[Path, str]:
        engine_name = "firelight-apply-" + spike._host_platform().replace("/", "-")
        staged_root = run_root / "build" / "test-verified-build"
        build_dir = staged_root / "build"
        release_dir = staged_root / "release"
        build_dir.mkdir(parents=True, exist_ok=True)
        release_dir.mkdir(parents=True, exist_ok=True)
        engine_path = build_dir / engine_name
        engine_bytes = b"verified-run-local-engine-placeholder"
        engine_path.write_bytes(engine_bytes)
        engine_hash = hashlib.sha256(engine_bytes).hexdigest()
        sums_path = release_dir / "SHA256SUMS"
        sums_path.write_text(
            "%s  %s\n" % (engine_hash, engine_name), encoding="ascii"
        )
        sums_hash = hashlib.sha256(sums_path.read_bytes()).hexdigest()
        (build_dir / "build-record.json").write_text(
            json.dumps({
                "platform": spike._host_platform(),
                "source_commit": spike.FIRELIGHT_COMMIT,
                "outputs": [{
                    "name": engine_name,
                    "expected_sha256": engine_hash,
                    "actual_sha256": engine_hash,
                    "comparison": "MATCH",
                }],
            }),
            encoding="utf-8",
        )
        return engine_path, sums_hash

    @staticmethod
    def _completed_gap_probe(response: dict[str, Any]) -> Any:
        return spike.subprocess.CompletedProcess(
            ["verified-firelight-apply"],
            0,
            stdout=json.dumps(response, separators=(",", ":")),
            stderr="",
        )

    def test_item_parser_preserves_representative_json_literals(self) -> None:
        world_source = (
            'item "item:test/plain" named "Plain coin" { '
            'owner "char:alice"; quantity 2; }\n'
            'item "item:test/quoted-\\"id" named "Gold \\\\ coin" { '
            'owner "char:ali\\"ce"; quantity 3; }\n'
            'item "item:test/incomplete" named "Not parsed" { owner "char:x"; }\n'
        )

        self.assertEqual(spike._count_items(world_source), 3)
        declarations = spike._item_declarations(world_source)
        self.assertEqual(declarations["item:test/plain"]["name"], "Plain coin")
        self.assertEqual(declarations["item:test/plain"]["quantity"], 2)
        self.assertEqual(
            declarations['item:test/quoted-"id'],
            {
                "name": "Gold \\ coin",
                "owner_id": 'char:ali"ce',
                "quantity": 3,
            },
        )
        self.assertEqual(
            declarations["item:test/incomplete"]["quantity"], 1
        )

    def test_item_parser_handles_adversarial_50k_lines_in_linear_time(self) -> None:
        long_item_id = ("\\" * 24000) + "x"
        long_valid_line = (
            'item "%s" named "Long item" { %s owner "char:test"; quantity 7; }\n'
            % (long_item_id, "p" * 26000)
        )
        long_invalid_line = 'item "' + ("\\" * 50000) + "\n"
        self.assertGreaterEqual(len(long_valid_line), 50000)

        started = time.perf_counter()
        self.assertEqual(
            spike._count_items(long_valid_line + long_invalid_line), 1
        )
        declarations = spike._item_declarations(long_valid_line + long_invalid_line)
        elapsed = time.perf_counter() - started

        self.assertEqual(len(declarations), 1)
        self.assertEqual(
            declarations[next(iter(declarations))]["quantity"], 7
        )
        self.assertLess(elapsed, 2.0)

    def test_run_engine_accepts_verified_run_local_engine(self) -> None:
        run_root = self._copy_run("run-engine-accepted")
        engine_path, sums_hash = self._run_local_engine_bundle(run_root)
        completed = spike.subprocess.CompletedProcess(
            [str(engine_path.resolve())], 0, stdout="{}", stderr=""
        )
        with (
            mock.patch.object(
                spike, "RELEASE_SHA256SUMS_SHA256", sums_hash
            ),
            mock.patch.object(
                spike.subprocess, "run", return_value=completed
            ) as run_engine,
        ):
            result = spike._run_engine(
                [str(engine_path)],
                run_root,
                input_text="{}",
                timeout=90,
            )

        self.assertIs(result, completed)
        self.assertEqual(
            run_engine.call_args.args[0], [str(engine_path.resolve())]
        )
        self.assertEqual(run_engine.call_args.kwargs["shell"], False)
        self.assertEqual(run_engine.call_args.kwargs["timeout"], 90)
        self.assertEqual(run_engine.call_args.kwargs["cwd"], str(run_root.resolve()))
        self.assertEqual(
            set(run_engine.call_args.kwargs["env"]),
            {"HOME", "TMPDIR", "LANG", "LC_ALL"},
        )

    def test_run_engine_rejects_string_argv_and_unknown_commands_or_flags(self) -> None:
        run_root = self._copy_run("run-engine-argv")
        with self.assertRaisesRegex(TypeError, "must be a list"):
            spike._run_engine(
                "engine --bad", run_root, input_text="{}"
            )
        with self.assertRaisesRegex(ValueError, "unapproved subcommand"):
            spike._run_engine(
                ["/not/used", "unknown"], run_root, input_text="{}"
            )
        with self.assertRaisesRegex(ValueError, "unapproved flag"):
            spike._run_engine(
                ["/not/used", "--unknown"], run_root, input_text="{}"
            )

    def test_run_engine_rejects_nul_arguments(self) -> None:
        run_root = self._copy_run("run-engine-nul")
        with self.assertRaisesRegex(ValueError, "NUL or newline"):
            spike._run_engine(
                ["/not/used", "bad\0argument"], run_root, input_text="{}"
            )

    def test_run_engine_rejects_symlink_and_outside_run_build_paths(self) -> None:
        run_root = self._copy_run("run-engine-paths")
        engine_path, sums_hash = self._run_local_engine_bundle(run_root)
        symlink_path = engine_path.parent / "firelight-apply-linked"
        symlink_path.symlink_to(engine_path)
        with mock.patch.object(
            spike, "RELEASE_SHA256SUMS_SHA256", sums_hash
        ):
            with self.assertRaisesRegex(ValueError, "not be a symlink"):
                spike._run_engine(
                    [str(symlink_path)], run_root, input_text="{}"
                )
            with self.assertRaisesRegex(ValueError, "outside its approved root"):
                spike._run_engine(
                    [str(spike.PROJECT_ROOT / "scripts" / "check_ascii_compliance.py")],
                    run_root,
                    input_text="{}",
                )

    def test_run_engine_rejects_call_time_engine_hash_mismatch(self) -> None:
        run_root = self._copy_run("run-engine-hash")
        engine_path, sums_hash = self._run_local_engine_bundle(run_root)
        original_sha256 = spike._sha256

        def mismatched_sha256(path: Path) -> str:
            if path == engine_path.resolve():
                return "0" * 64
            return original_sha256(path)

        with (
            mock.patch.object(
                spike, "RELEASE_SHA256SUMS_SHA256", sums_hash
            ),
            mock.patch.object(
                spike, "_sha256", side_effect=mismatched_sha256
            ),
        ):
            with self.assertRaisesRegex(ValueError, "checksum"):
                spike._run_engine(
                    [str(engine_path)], run_root, input_text="{}"
                )

    def test_checksum_mismatch_blocks_run_local_engine_staging_before_copy(
        self,
    ) -> None:
        run_root = self._copy_run("run-engine-stage-checksum")
        engine_path, sums_hash = self._fake_engine_bundle(matching=False)
        run_build = run_root / "build"
        self.assertFalse(run_build.exists())

        with (
            mock.patch.object(
                spike, "FIRELIGHT_SOURCE_ROOT", engine_path.parents[2]
            ),
            mock.patch.object(spike, "RELEASE_SHA256SUMS_SHA256", sums_hash),
        ):
            with self.assertRaisesRegex(ValueError, "checksum"):
                with spike._staged_engine_for_run(
                    {"engine_path": engine_path}, run_root
                ):
                    self.fail("mismatched engine reached the staging context")

        self.assertFalse(run_build.exists())

    def test_run_local_engine_staging_uses_and_cleans_an_isolated_copy(self) -> None:
        run_root = self._copy_run("run-engine-stage-isolation")
        engine_path, sums_hash = self._fake_engine_bundle(matching=True)
        source_root = engine_path.parents[2]
        source_before = _hash_tree(source_root)

        with (
            mock.patch.object(
                spike, "FIRELIGHT_SOURCE_ROOT", source_root
            ),
            mock.patch.object(spike, "RELEASE_SHA256SUMS_SHA256", sums_hash),
        ):
            engine_info = spike._verified_engine(engine_path)
            with spike._staged_engine_for_run(engine_info, run_root) as staged:
                staged_path = Path(staged["engine_path"])
                self.assertNotEqual(staged_path, engine_path.resolve())
                staged_parts = staged_path.relative_to(
                    run_root / "build"
                ).parts
                self.assertTrue(staged_parts[0].startswith(".firelight-build-"))
                self.assertEqual(staged_parts[1], "build")
                self.assertEqual(
                    spike._sha256(staged_path), engine_info["engine_sha256"]
                )
                self.assertEqual(_hash_tree(source_root), source_before)

        self.assertEqual(_hash_tree(source_root), source_before)
        self.assertEqual(list((run_root / "build").iterdir()), [])

    def test_gap_report_cli_records_evidence_probe_states_and_is_write_once(
        self,
    ) -> None:
        run_root = self._copy_run("gap-report-success")
        for party_size in (1, 4):
            spike.replay_session(
                run_root,
                spike.BASELINE_SOURCE_ROOT / spike.BASELINE_IDS[party_size],
            )
        engine_info = self._fake_gap_engine_info()
        responses = [
            {"ok": True, "phase": "ready", "checkpoint": {"revision": 0}},
            {
                "ok": True,
                "phase": "ready",
                "map": [{
                    "clock": {"unit": "second", "tick": 32400},
                    "destinations": [{
                        "to": {"id": "loc:capture_arena/CA02"},
                        "ticks": 300,
                    }],
                }],
            },
            {
                "ok": False,
                "phase": "compile",
                "diagnostics": [{
                    "code": "E_PARSE",
                    "actual": "rest",
                }],
            },
            {
                "ok": True,
                "phase": "ready",
                "explain": [{
                    "stat": "proficiency",
                    "base": 0,
                    "effective": 2,
                    "recipe": {"base": 0, "terms": []},
                }],
            },
            {
                "ok": True,
                "phase": "executed",
                "receipt": {"events": []},
                "live_state": {
                    "clock": {"unit": "second", "tick": 32401},
                    "requests": [{"id": "g0-clock-probe"}],
                },
            },
            {
                "ok": True,
                "phase": "executed",
                "historical": True,
                "live_state": {"clock": {"unit": "second", "tick": 32401}},
            },
            {
                "ok": True,
                "phase": "executed",
                "receipt": {"events": []},
                "live_state": {"requests": []},
            },
            {
                "ok": False,
                "phase": "compile",
                "diagnostics": [{"code": "E_DUPLICATE"}],
            },
        ]
        completed = [
            self._completed_gap_probe(response) for response in responses
        ]
        relative_run = run_root.relative_to(spike.PROJECT_ROOT).as_posix()
        output = io.StringIO()
        with (
            mock.patch.object(
                spike, "_verified_smoke_engine", return_value=(engine_info, None)
            ),
            mock.patch.object(
                spike.subprocess, "run", side_effect=completed
            ) as run_engine,
            contextlib.redirect_stdout(output),
        ):
            status = spike.main(["--report", "--run-dir", relative_run])

        report_path = run_root / "gap-report.json"
        report_bytes = report_path.read_bytes()
        report = json.loads(report_bytes)
        self.assertEqual(status, 0)
        self.assertIn("[REPORT] G0 gap matrix written", output.getvalue())
        self.assertEqual(report["gate_status"], "PENDING")
        self.assertEqual(
            {gap["id"] for gap in report["gaps"]},
            set(spike._G0_GAP_IDS),
        )
        self.assertTrue(all(
            gap["disposition"] in spike._G0_GAP_DISPOSITIONS
            and gap["evidence"]
            and all(
                spike._project_file(item["path"]).is_file()
                and len(item["sha256"]) == 64
                for item in gap["evidence"]
            )
            for gap in report["gaps"]
        ))
        self.assertEqual(report["replay_basis"]["paired_step_snapshots"], 10)
        self.assertEqual(report["replay_basis"]["observed_change_count"], 0)
        self.assertEqual(report["replay_basis"]["replayed_change_count"], 0)
        self.assertEqual(report["measurement_status"]["status"], "NOT_STARTED")
        self.assertFalse(report["frozen_method_status"]["frozen"])
        self.assertEqual(
            report["frozen_method_status"]["status"], "NOT_FIXED_BY_RULING"
        )
        self.assertEqual(report["owner_review_status"]["status"], "PENDING")
        self.assertFalse(report["owner_review_status"]["reviewed"])
        self.assertEqual(
            report["probes"]["fixture_route_duration"]["observation"]["ticks"],
            300,
        )
        self.assertEqual(
            report["probes"]["generic_rest_action"]["status"], "passed"
        )
        self.assertEqual(
            report["probes"]["clock_live_state_retry"]["observation"][
                "retry_receipt_present"
            ],
            False,
        )
        self.assertEqual(
            report["probes"]["item_only_live_state_retry"]["observation"][
                "retry_diagnostic_code"
            ],
            "E_DUPLICATE",
        )
        self.assertEqual(report["probe_failures"], [])
        self.assertEqual(run_engine.call_count, 8)
        self.assertEqual(
            set(run_engine.call_args.kwargs["env"]),
            {"HOME", "TMPDIR", "LANG", "LC_ALL"},
        )
        self.assertEqual(
            run_engine.call_args.kwargs["cwd"], str(run_root.resolve())
        )
        verified = spike.verify_corpus(run_root)
        self.assertEqual(
            verified["gap_report"]["sha256"],
            hashlib.sha256(report_bytes).hexdigest(),
        )
        with self.assertRaisesRegex(FileExistsError, "overwrite"):
            spike.report_gaps(run_root)
        self.assertEqual(report_path.read_bytes(), report_bytes)
        self.assertEqual(run_engine.call_count, 8)

    def test_gap_report_records_mocked_probe_failures_conservatively(self) -> None:
        run_root = self._copy_run("gap-report-probe-failure")
        engine_info = self._fake_gap_engine_info()
        with (
            mock.patch.object(
                spike, "_verified_smoke_engine", return_value=(engine_info, None)
            ),
            mock.patch.object(
                spike.subprocess,
                "run",
                side_effect=OSError("simulated offline probe failure"),
            ) as run_engine,
        ):
            report = spike.report_gaps(run_root)

        self.assertEqual(run_engine.call_count, 6)
        self.assertEqual(len(report["probe_failures"]), 6)
        self.assertTrue(all(
            probe["status"] == "failed"
            for probe in report["probes"].values()
        ))
        self.assertTrue(all(
            failure["error_type"] == "OSError"
            and "simulated offline probe failure" in failure["error"]
            for failure in report["probe_failures"]
        ))
        self.assertEqual(
            next(
                gap["disposition"] for gap in report["gaps"]
                if gap["id"] == "missing_rest_scheduler"
            ),
            "unresolved",
        )
        self.assertEqual(
            report["owner_review_status"],
            {
                "status": "PENDING",
                "reviewed": False,
                "verdict": None,
                "owner_only_task": "4.2",
            },
        )
        self.assertEqual(spike.verify_corpus(run_root)["gap_report"]["status"], "PENDING")

    def test_gap_report_snapshot_remains_valid_after_method_freeze(self) -> None:
        run_root = self._copy_run("gap-report-before-freeze")
        self._write_gap_report_with_failed_probes(run_root)
        report_path = run_root / "gap-report.json"
        report_bytes = report_path.read_bytes()
        report = json.loads(report_bytes)
        self.assertEqual(
            report["frozen_method_status"]["status"], "NOT_FIXED_BY_RULING"
        )

        spike.freeze_method(run_root, sample_count=200, warmup_count=20)

        self.assertEqual(report_path.read_bytes(), report_bytes)
        verified = spike.verify_corpus(run_root)
        self.assertEqual(verified["sampling_method"]["status"], "FROZEN")
        self.assertEqual(
            verified["gap_report"]["sha256"], hashlib.sha256(report_bytes).hexdigest()
        )

    def test_gap_report_created_after_freeze_pins_frozen_method(self) -> None:
        run_root = self._copy_run("gap-report-after-freeze")
        spike.freeze_method(run_root, sample_count=200, warmup_count=20)

        report = self._write_gap_report_with_failed_probes(run_root)

        self.assertEqual(report["frozen_method_status"]["status"], "FROZEN")
        self.assertEqual(report["frozen_method_status"]["sample_count"], 200)
        self.assertEqual(report["frozen_method_status"]["warmup_count"], 20)
        self.assertEqual(spike.verify_corpus(run_root)["sampling_method"]["status"], "FROZEN")

    def test_measurement_verification_accepts_pre_freeze_gap_report_snapshot(self) -> None:
        run_root = self._copy_run("measurement-after-gap-report-freeze")
        self._write_gap_report_with_failed_probes(run_root)
        spike.freeze_method(run_root, sample_count=200, warmup_count=20)

        manifest = spike.verify_corpus_for_measurement(run_root)

        self.assertEqual(manifest["sampling_method"]["status"], "FROZEN")
        self.assertEqual(manifest["measurement_status"], "NOT_STARTED")

    def test_gap_report_cannot_claim_frozen_method_before_manifest_freeze(self) -> None:
        run_root = self._copy_run("gap-report-false-frozen-claim")
        self._write_gap_report_with_failed_probes(run_root)

        def claim_frozen(report: dict[str, Any]) -> None:
            report["frozen_method_status"].update({
                "status": "FROZEN",
                "frozen": True,
                "sample_count": 200,
                "warmup_count": 20,
                "path": "frozen-method.json",
                "sha256": "0" * 64,
            })

        self._rewrite_gap_report_snapshot(run_root, claim_frozen)
        with self.assertRaisesRegex(
            ValueError, "gap report frozen-method status differs"
        ):
            spike.verify_corpus(run_root)

    def test_gap_report_frozen_method_sample_count_must_match_manifest(self) -> None:
        run_root = self._copy_run("gap-report-wrong-frozen-sample-count")
        spike.freeze_method(run_root, sample_count=200, warmup_count=20)
        self._write_gap_report_with_failed_probes(run_root)

        self._rewrite_gap_report_snapshot(
            run_root,
            lambda report: report["frozen_method_status"].__setitem__(
                "sample_count", 201
            ),
        )
        with self.assertRaisesRegex(
            ValueError, "gap report frozen-method status differs"
        ):
            spike.verify_corpus(run_root)

    def test_gap_report_cannot_claim_measurement_when_manifest_is_not_started(
        self,
    ) -> None:
        run_root = self._copy_run("gap-report-false-measurement-claim")
        self._write_gap_report_with_failed_probes(run_root)

        def claim_measurement(report: dict[str, Any]) -> None:
            report["measurement_status"].update({
                "status": "BUDGET_MISS",
                "report_path": "measurement-report.json",
            })

        self._rewrite_gap_report_snapshot(run_root, claim_measurement)
        with self.assertRaisesRegex(
            ValueError, "gap report measurement status differs"
        ):
            spike.verify_corpus(run_root)

    def _copy_run(self, run_id: str) -> Path:
        run_root = self.test_root / run_id
        shutil.copytree(self.corpus_root, run_root)
        manifest_path = run_root / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["run_id"] = run_id
        spike._write_json(manifest_path, manifest)
        return run_root

    def _make_synthetic_replay_baseline(self, run_root: Path) -> Path:
        source_id = spike.BASELINE_IDS[1]
        source_root = self.test_root / "synthetic-replay-baselines" / source_id
        source_root.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(spike.BASELINE_SOURCE_ROOT / source_id, source_root)

        source_manifest_path = source_root / "manifest.json"
        source_manifest = json.loads(source_manifest_path.read_text(encoding="utf-8"))
        artifacts = source_manifest["artifacts"]
        step_paths = artifacts["step_snapshots"]
        self.assertGreaterEqual(len(step_paths), 4)
        before_snapshot = json.loads(
            (source_root / step_paths[0]).read_text(encoding="utf-8")
        )
        party_name = before_snapshot["records"]["party_tracker.json"]["partyMembers"][0]
        character_path = "characters/%s.json" % party_name.lower().replace(" ", "_")
        item_row = {
            "item_id": "item:synthetic-replay/coin-purse",
            "item_name": "Recorded Coin Purse",
            "quantity": 1,
        }

        def apply_observed_change(relative_path: str) -> None:
            snapshot_path = source_root / relative_path
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            record = snapshot["records"][character_path]
            projected = snapshot["mechanical_projection"]["characters"][character_path]
            record["currency"]["gold"] = 1
            projected["currency"]["gold"] = 1
            record["experience_points"] = 10
            projected["experience_points"] = 10
            record["inventory"] = [dict(item_row)]
            spike._write_json(snapshot_path, snapshot)

        # The first action changes inventory, gold, and XP; later snapshots preserve it.
        for relative_path in step_paths[1:]:
            apply_observed_change(relative_path)
        apply_observed_change(artifacts["after_snapshot"])

        source_manifest["artifact_sha256"] = spike._file_hashes(source_root)
        spike._write_json(source_manifest_path, source_manifest)

        corpus_manifest_path = run_root / "manifest.json"
        corpus_manifest = json.loads(
            corpus_manifest_path.read_text(encoding="utf-8")
        )
        baseline_entry = next(
            entry for entry in corpus_manifest["baseline_sources"]
            if entry["source_id"] == source_id
        )
        copy_root = spike._manifest_path(run_root, baseline_entry["copy_root"])
        shutil.rmtree(copy_root)
        shutil.copytree(source_root, copy_root)
        copied_manifest_path = copy_root / "manifest.json"
        baseline_entry["manifest_sha256"] = spike._sha256(copied_manifest_path)
        baseline_entry["artifact_sha256"] = source_manifest["artifact_sha256"]
        corpus_manifest["artifact_sha256"] = spike._file_hashes(run_root)
        spike._write_json(corpus_manifest_path, corpus_manifest)
        spike.verify_corpus(run_root)
        return source_root

    def test_replay_no_changes_records_real_bundle_provenance_and_is_write_once(
        self,
    ) -> None:
        run_root = self._copy_run("replay-no-changes")
        session_paths = [
            spike.BASELINE_SOURCE_ROOT / spike.BASELINE_IDS[1],
            spike.BASELINE_SOURCE_ROOT / spike.BASELINE_IDS[4],
        ]
        relative_run = run_root.relative_to(spike.PROJECT_ROOT).as_posix()
        relative_sessions = [
            path.relative_to(spike.PROJECT_ROOT).as_posix()
            for path in session_paths
        ]
        output = io.StringIO()
        with (
            contextlib.redirect_stdout(output),
            mock.patch.object(spike.subprocess, "run") as run_engine,
        ):
            status = spike.main([
                "--replay",
                "--run-dir",
                relative_run,
                "--session",
                relative_sessions[0],
                "--session",
                relative_sessions[1],
            ])
        self.assertEqual(status, 0)
        self.assertEqual(output.getvalue().count("[PASS] replay source="), 2)
        run_engine.assert_not_called()

        total_step_pairs = 0
        for session_path in session_paths:
            source_id = session_path.name
            report_path = run_root / "replay_reports" / ("%s.json" % source_id)
            report_bytes = report_path.read_bytes()
            report = json.loads(report_bytes)
            source_manifest = json.loads(
                (session_path / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(report["status"], "NO_REPLAYABLE_CHANGES")
            self.assertEqual(report["message"], spike._NO_REPLAYABLE_CHANGES)
            self.assertEqual(report["observed_change_count"], 0)
            self.assertEqual(report["replayed_change_count"], 0)
            self.assertEqual(
                report["source_manifest_sha256"],
                spike._sha256(session_path / "manifest.json"),
            )
            self.assertEqual(
                report["source_artifact_sha256"],
                source_manifest["artifact_sha256"],
            )
            self.assertIn(
                report["snapshot_paths"][0],
                report["read_artifact_sha256"],
            )
            self.assertTrue(report["source_artifact_sha256"])
            total_step_pairs += (len(report["snapshot_paths"]) - 2) // 2

            repeated = spike.replay_session(run_root, session_path)
            self.assertEqual(repeated, report)
            self.assertEqual(report_path.read_bytes(), report_bytes)

        self.assertEqual(total_step_pairs, 10)
        verified = spike.verify_corpus(run_root)
        self.assertEqual(
            set(verified["replay_reports"]),
            {path.name for path in session_paths},
        )

    def test_replay_rejects_unapproved_and_symlink_session_paths(self) -> None:
        run_root = self._copy_run("replay-path-safety")
        outside_session = self.test_root / "not-an-approved-baseline"
        with self.assertRaisesRegex(ValueError, "outside its approved root"):
            spike.replay_session(run_root, outside_session)

        temporary_source_root = self.test_root / "temporary-source-root"
        temporary_source_root.mkdir()
        linked_session = temporary_source_root / spike.BASELINE_IDS[1]
        linked_session.symlink_to(
            spike.BASELINE_SOURCE_ROOT / spike.BASELINE_IDS[1],
            target_is_directory=True,
        )
        with mock.patch.object(
            spike, "BASELINE_SOURCE_ROOT", temporary_source_root
        ):
            with self.assertRaisesRegex(ValueError, "symlinked path"):
                spike.replay_session(run_root, linked_session)

    def test_replay_applies_synthetic_inventory_and_coin_changes_with_mock_engine(
        self,
    ) -> None:
        run_root = self._copy_run("replay-synthetic")
        source_root = self._make_synthetic_replay_baseline(run_root)
        source_tree_before = _hash_tree(source_root)
        engine_path, sums_hash = self._fake_engine_bundle(matching=True)
        fake_response = json.dumps({
            "ok": True,
            "phase": "executed",
            "revision": 1,
            "checkpoint": {"revision": 1},
            "receipt": {
                "events": [
                    {"operation": 0, "kind": "resource_healed"},
                    {"operation": 1, "kind": "resource_healed"},
                    {"operation": 2, "kind": "item_created"},
                ],
            },
        })
        completed = spike.subprocess.CompletedProcess(
            [str(engine_path)], 0, stdout=fake_response, stderr=""
        )
        with (
            mock.patch.object(spike, "BASELINE_SOURCE_ROOT", source_root.parent),
            mock.patch.object(
                spike, "FIRELIGHT_SOURCE_ROOT", engine_path.parents[2]
            ),
            mock.patch.object(spike, "RELEASE_SHA256SUMS_SHA256", sums_hash),
            mock.patch.object(
                spike.subprocess, "run", return_value=completed
            ) as run_engine,
        ):
            report = spike.replay_session(run_root, source_root, engine_path)
            report_path = (
                run_root / "replay_reports" / ("%s.json" % source_root.name)
            )
            written_report_bytes = report_path.read_bytes()
            repeated_report = spike.replay_session(
                run_root, source_root, engine_path
            )

        self.assertEqual(report["status"], "COMPLETE")
        self.assertEqual(report["observed_change_count"], 3)
        self.assertEqual(report["replayed_change_count"], 3)
        self.assertEqual(
            {change["kind"] for change in report["replayed_changes"]},
            {"inventory", "resource"},
        )
        self.assertEqual(report["source_artifact_sha256"], json.loads(
            (source_root / "manifest.json").read_text(encoding="utf-8")
        )["artifact_sha256"])
        self.assertEqual(repeated_report, report)
        self.assertEqual(report_path.read_bytes(), written_report_bytes)
        self.assertEqual(run_engine.call_count, 1)
        request = json.loads(run_engine.call_args.kwargs["input"])
        self.assertIn("create item", request["actions"])
        self.assertIn("heal", request["actions"])
        self.assertEqual(run_engine.call_args.kwargs["cwd"], str(run_root.resolve()))
        self.assertEqual(_hash_tree(source_root), source_tree_before)
        self.assertEqual(
            set(run_engine.call_args.kwargs["env"]),
            {"HOME", "TMPDIR", "LANG", "LC_ALL"},
        )

    def test_freeze_method_is_atomic_write_once_and_measurement_ready(self) -> None:
        run_root = self._copy_run("frozen-method")
        manifest = spike.freeze_method(run_root, sample_count=5, warmup_count=1)
        method_path = run_root / "frozen-method.json"
        frozen_bytes = method_path.read_bytes()
        method = json.loads(frozen_bytes)

        self.assertEqual(method["sample_count"], 5)
        self.assertEqual(method["warmup_count"], 1)
        self.assertEqual(method["budget_ms_p50_p95"], spike._LATENCY_BUDGET_MS_P50_P95)
        self.assertTrue(method["method_sha256"])
        self.assertTrue(method["frozen_at_utc"].endswith("Z"))
        self.assertEqual(
            manifest["frozen_method"]["sha256"],
            hashlib.sha256(frozen_bytes).hexdigest(),
        )
        ready_manifest = spike.verify_corpus_for_measurement(run_root)
        self.assertEqual(ready_manifest["sampling_method"]["sample_count"], 5)

        with self.assertRaisesRegex(FileExistsError, "overwrite"):
            spike.freeze_method(run_root, sample_count=9, warmup_count=2)
        self.assertEqual(method_path.read_bytes(), frozen_bytes)
        self.assertEqual(
            spike.verify_corpus(run_root)["sampling_method"]["sample_count"], 5
        )

    def test_freeze_and_verify_measurement_cli_actions(self) -> None:
        run_root = self._copy_run("cli-method")
        relative_run = run_root.relative_to(spike.PROJECT_ROOT).as_posix()
        with contextlib.redirect_stdout(io.StringIO()):
            freeze_status = spike.main([
                "--freeze-method",
                "--samples",
                "5",
                "--warmup",
                "1",
                "--run-dir",
                relative_run,
            ])
            verify_status = spike.main([
                "--verify-corpus-for-measurement",
                "--run-dir",
                relative_run,
            ])
        self.assertEqual(freeze_status, 0)
        self.assertEqual(verify_status, 0)
        self.assertEqual(
            json.loads((run_root / "frozen-method.json").read_text())["sample_count"],
            5,
        )

    def test_modified_frozen_method_is_rejected_before_measurement(self) -> None:
        run_root = self._copy_run("modified-method")
        spike.freeze_method(run_root, sample_count=2, warmup_count=0)
        method_path = run_root / "frozen-method.json"
        method_path.write_bytes(method_path.read_bytes() + b" ")

        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            spike.verify_corpus_for_measurement(run_root)
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            spike.measure_corpus(run_root, run_root / "missing-engine")

    def test_nearest_rank_percentiles_and_exact_budget_comparison(self) -> None:
        self.assertEqual(spike._percentile_nearest_rank([50, 10, 40, 20, 30], 50), 30)
        self.assertEqual(spike._percentile_nearest_rank([50, 10, 40, 20, 30], 95), 50)
        self.assertEqual(spike._percentile_nearest_rank([10, 20, 30, 40], 50), 20)
        rounded_boundary_miss = spike._summarize_stage(
            "projection", [20_000_400], [20, 60]
        )
        self.assertEqual(rounded_boundary_miss["p50_ms"], 20.0)
        self.assertFalse(rounded_boundary_miss["within_budget"])
        self.assertEqual(rounded_boundary_miss["disposition"], "BUDGET_MISS")

    def test_measured_call_accounts_stages_and_scrubs_environment(self) -> None:
        run_root = self._copy_run("timed-call")
        engine_path, sums_hash = self._run_local_engine_bundle(run_root)
        response = json.dumps({
            "ok": True,
            "phase": "ready",
            "revision": 0,
            "checkpoint": {"state": 1},
        })
        completed = spike.subprocess.CompletedProcess(
            ["fake-engine"], 0, stdout=response, stderr=""
        )
        timer = mock.Mock()
        timer.perf_counter_ns.side_effect = iter([0, 5, 10, 30, 35, 45, 50])
        with (
            mock.patch.dict(
                os.environ,
                {
                    "PATH": "inherited-test-path",
                    "OPENAI_API_KEY": "test-placeholder",
                    "OPENROUTER_API_KEY": "test-placeholder",
                },
            ),
            mock.patch.object(
                spike, "RELEASE_SHA256SUMS_SHA256", sums_hash
            ),
            mock.patch.object(
                spike.subprocess, "run", return_value=completed
            ) as run_engine,
            mock.patch.object(spike, "_write_json") as write_json,
            mock.patch.object(spike, "_write_text") as write_text,
            mock.patch.object(spike, "time", timer),
        ):
            observation = spike._run_measured_call(
                run_root,
                {"engine_path": engine_path},
                "world.nql",
                lambda: ("world \u03c0\n", 1),
            )

        self.assertEqual(
            observation["timings_ns"],
            {
                "projection": 5,
                "process_call": 20,
                "writeback_document": 10,
                "total": 50,
            },
        )
        self.assertEqual(
            observation["world_source_size_utf8_bytes"],
            len("world \u03c0\n".encode("utf-8")),
        )
        self.assertEqual(observation["item_count"], 1)
        call_kwargs = run_engine.call_args.kwargs
        self.assertEqual(call_kwargs["cwd"], str(run_root))
        self.assertEqual(set(call_kwargs["env"]), {"HOME", "TMPDIR", "LANG", "LC_ALL"})
        self.assertNotIn("PATH", call_kwargs["env"])
        self.assertNotIn("OPENAI_API_KEY", call_kwargs["env"])
        self.assertNotIn("OPENROUTER_API_KEY", call_kwargs["env"])
        write_json.assert_called_once()
        write_text.assert_called_once()
        self.assertEqual(timer.perf_counter_ns.call_count, 7)

    def test_measurement_report_covers_all_worlds_and_preserves_budget_miss(self) -> None:
        run_root = self._copy_run("mocked-measurement")
        spike.freeze_method(run_root, sample_count=2, warmup_count=1)
        engine_path = self.engine_path
        engine_info = {
            "engine_name": engine_path.name,
            "engine_path": engine_path,
            "engine_sha256": "a" * 64,
            "release_sha256sums_sha256": "b" * 64,
            "source_commit": spike.FIRELIGHT_COMMIT,
            "platform": spike._host_platform(),
        }

        def measured_observation(
            root: Path,
            _engine_info: dict[str, Any],
            _world_name: str,
            project_world: Callable[[], tuple[str, int]],
        ) -> dict[str, Any]:
            world_source, item_count = project_world()
            world_source_bytes = world_source.encode("utf-8")
            return {
                "timings_ns": {
                    "projection": 21_000_000,
                    "process_call": 1_000_000,
                    "writeback_document": 1_000_000,
                    "total": 110_000_000,
                },
                "item_count": item_count,
                "world_source_size_utf8_bytes": len(world_source_bytes),
                "world_source_sha256": hashlib.sha256(world_source_bytes).hexdigest(),
            }

        with (
            mock.patch.object(spike, "_verified_engine", return_value=engine_info),
            mock.patch.object(
                spike,
                "_staged_engine_for_run",
                return_value=contextlib.nullcontext(engine_info),
            ),
            mock.patch.object(
                spike, "_run_measured_call", side_effect=measured_observation
            ) as run_measurement,
        ):
            report = spike.measure_corpus(run_root, engine_path)

        self.assertEqual(report["status"], "BUDGET_MISS")
        self.assertEqual(report["frozen_method"]["sample_count"], 2)
        self.assertEqual(report["frozen_method"]["warmup_count"], 1)
        self.assertEqual(report["host"]["platform"], spike._host_platform())
        self.assertTrue(report["environment_scrubbed"])
        self.assertEqual(
            [world["shape"] for world in report["worlds"]],
            ["party-1", "party-4", "stress-10000"],
        )
        for world in report["worlds"]:
            self.assertEqual(world["sample_count"], 2)
            self.assertEqual(world["warmup_count"], 1)
            self.assertEqual(world["engine_call_count"], 3)
            self.assertEqual(world["turn_call_check"]["status"], "PASS")
            self.assertEqual(world["turn_call_check"]["calls_per_turn"], 1)
            self.assertEqual(world["turn_call_check"]["maximum_calls_per_turn"], 2)
            self.assertGreater(world["projected_source_size_utf8_bytes"], 0)
            self.assertEqual(len(world["sample_timings_ns"]), 2)
            self.assertEqual(world["latency_ms"]["projection"]["p50_ms"], 21.0)
            self.assertFalse(world["latency_ms"]["projection"]["within_budget"])
            self.assertEqual(world["latency_ms"]["total"]["p95_ms"], 110.0)
            self.assertFalse(world["within_budget"])
        self.assertFalse(report["budget_comparison"]["within_budget"])
        self.assertEqual(report["budget_comparison"]["status"], "BUDGET_MISS")
        self.assertEqual(len(report["budget_comparison"]["misses"]), 6)
        self.assertEqual(run_measurement.call_count, 9)
        verified = spike.verify_corpus(run_root)
        self.assertEqual(verified["measurement_status"], "BUDGET_MISS")
        self.assertEqual(verified["measurement_report"], "measurement-report.json")

    def test_run_report_refuses_corpus_without_recorded_measurement(self) -> None:
        run_root = self._copy_run("run-report-without-measurement")

        with self.assertRaisesRegex(ValueError, "requires a recorded measurement"):
            spike.write_run_report(run_root)

        self.assertFalse((run_root / "run-report.json").exists())
        self.assertNotIn(
            "run-report.json",
            spike.verify_corpus(run_root)["artifact_sha256"],
        )

    def test_run_report_cli_preserves_budget_miss_evidence_and_is_write_once(
        self,
    ) -> None:
        run_root, measurement, gap_report_bytes = self._prepare_measured_report_run(
            "run-report-budget-miss", budget_miss=True
        )
        relative_run = run_root.relative_to(spike.PROJECT_ROOT).as_posix()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = spike.main(["--run-report", "--run-dir", relative_run])

        report_path = run_root / "run-report.json"
        report_bytes = report_path.read_bytes()
        report = json.loads(report_bytes)
        frozen_method = json.loads(
            (run_root / "frozen-method.json").read_text(encoding="utf-8")
        )
        manifest = spike.verify_corpus(run_root)
        self.assertEqual(status, 0)
        self.assertIn("[RUN REPORT] evidence handoff written", output.getvalue())
        self.assertEqual(report["run_id"], run_root.name)
        self.assertEqual(report["gate_status"], "PENDING_OWNER_REVIEW")
        self.assertEqual(report["latency_condition"], "BUDGET_MISS")
        self.assertEqual(
            report["frozen_method"],
            {
                "path": manifest["frozen_method"]["path"],
                "sha256": manifest["frozen_method"]["sha256"],
                "sample_count": frozen_method["sample_count"],
                "warmup_count": frozen_method["warmup_count"],
                "budget_ms_p50_p95": frozen_method["budget_ms_p50_p95"],
            },
        )
        self.assertEqual(
            report["measurement_report"],
            {
                "path": manifest["measurement_report"],
                "sha256": manifest["artifact_sha256"][
                    manifest["measurement_report"]
                ],
                "status": measurement["status"],
            },
        )
        self.assertEqual(
            report["latency_by_shape"],
            [
                {"shape": world["shape"], "stages": world["latency_ms"]}
                for world in measurement["worlds"]
            ],
        )
        self.assertEqual(report["misses"], measurement["budget_comparison"]["misses"])
        self.assertEqual(
            [
                (miss["shape"], miss["stage"])
                for miss in report["misses"]
            ],
            [
                ("stress-10000", "process_call"),
                ("stress-10000", "writeback_document"),
            ],
        )
        self.assertEqual(report["engine_identity"], measurement["engine"])
        gap_report = json.loads(gap_report_bytes)
        self.assertEqual(
            report["gap_report"],
            {
                "path": manifest["gap_report"]["path"],
                "sha256": manifest["gap_report"]["sha256"],
                "gaps": [
                    {"id": gap["id"], "disposition": gap["disposition"]}
                    for gap in gap_report["gaps"]
                ],
            },
        )
        self.assertEqual(
            report["replay_reports"],
            [
                {
                    "source_id": source_id,
                    "path": replay_record["path"],
                    "sha256": replay_record["sha256"],
                    "status": replay_record["status"],
                }
                for source_id, replay_record in sorted(
                    manifest["replay_reports"].items()
                )
            ],
        )
        self.assertEqual(
            report["owner_review"],
            {"reviewed": False, "verdict": None, "owner_action": None},
        )
        self.assertIn("harness does not decide", report["gate_statement"])
        self.assertEqual(
            manifest["run_report"],
            {
                "path": "run-report.json",
                "sha256": hashlib.sha256(report_bytes).hexdigest(),
                "status": "PENDING_OWNER_REVIEW",
            },
        )

        with self.assertRaisesRegex(FileExistsError, "overwrite"):
            spike.write_run_report(run_root)
        self.assertEqual(report_path.read_bytes(), report_bytes)
        self.assertEqual((run_root / "gap-report.json").read_bytes(), gap_report_bytes)
        self.assertEqual(
            spike.verify_corpus(run_root)["artifact_sha256"]["run-report.json"],
            hashlib.sha256(report_bytes).hexdigest(),
        )

    def test_run_report_within_budget_keeps_owner_review_pending(self) -> None:
        run_root, measurement, _ = self._prepare_measured_report_run(
            "run-report-within-budget", budget_miss=False
        )

        report = spike.write_run_report(run_root)

        self.assertEqual(measurement["status"], "COMPLETE")
        self.assertEqual(report["latency_condition"], "WITHIN_BUDGET")
        self.assertEqual(report["misses"], [])
        self.assertEqual(
            report["owner_review"],
            {"reviewed": False, "verdict": None, "owner_action": None},
        )
        self.assertEqual(report["gate_status"], "PENDING_OWNER_REVIEW")

    def test_tampered_run_report_is_rejected_by_corpus_verification(self) -> None:
        run_root, _, _ = self._prepare_measured_report_run(
            "run-report-tampering", budget_miss=True
        )
        report_path = run_root / "run-report.json"
        spike.write_run_report(run_root)
        report_path.write_bytes(report_path.read_bytes() + b" ")

        with self.assertRaisesRegex(
            ValueError, "corpus artifact checksum mismatch: run-report.json"
        ):
            spike.verify_corpus(run_root)

    def test_manifest_traversal_path_is_rejected(self) -> None:
        def add_traversal(manifest: dict[str, Any]) -> None:
            manifest["artifact_sha256"]["../outside.json"] = "0" * 64

        self._assert_manifest_mutation_rejected(
            add_traversal, "safe run-relative path"
        )

    def _assert_manifest_mutation_rejected(
        self, mutate: Callable[[dict[str, Any]], None], message: str
    ) -> None:
        manifest_path = self.corpus_root / "manifest.json"
        original = manifest_path.read_bytes()
        manifest = json.loads(original)
        mutate(manifest)
        try:
            spike._write_json(manifest_path, manifest)
            with self.assertRaisesRegex(ValueError, message):
                spike.verify_corpus(self.corpus_root)
        finally:
            manifest_path.write_bytes(original)

    def test_run_and_manifest_symlink_paths_are_rejected(self) -> None:
        outside_run = spike.SPIKE_ROOT.parent / "outside-run"
        with self.assertRaisesRegex(ValueError, "outside its approved root"):
            spike.verify_corpus(outside_run)

        link = self.test_root / "test-corpus-link"
        link.symlink_to(self.corpus_root, target_is_directory=True)
        try:
            with self.assertRaisesRegex(ValueError, "symlinked path"):
                spike.verify_corpus(link)
        finally:
            link.unlink()

        source_relative = self.manifest["party_shapes"][0]["world_source"]
        artifact_path = spike._manifest_path(self.corpus_root, source_relative)
        original = artifact_path.read_bytes()
        outside_path = self.test_root / "outside.nql"
        outside_path.write_bytes(original)
        artifact_path.unlink()
        artifact_path.symlink_to(outside_path)
        try:
            with self.assertRaisesRegex(ValueError, "symlinked path"):
                spike.verify_corpus(self.corpus_root)
        finally:
            artifact_path.unlink()
            artifact_path.write_bytes(original)

    def test_ratified_budget_and_unfrozen_method_reject_manifest_changes(self) -> None:
        self.assertEqual(
            self.manifest["latency_budget_ms_p50_p95"],
            spike._LATENCY_BUDGET_MS_P50_P95,
        )
        cases = (
            (
                lambda manifest: manifest["latency_budget_ms_p50_p95"][
                    "projection"
                ].__setitem__(0, 999),
                "ratified values",
            ),
            (
                lambda manifest: manifest.__setitem__("measurement_status", "MEASURED"),
                "measurement status requires a report",
            ),
            (
                lambda manifest: manifest["sampling_method"].__setitem__(
                    "sample_count", 200
                ),
                "invalid frozen status",
            ),
            (
                lambda manifest: manifest["sampling_method"].__setitem__(
                    "frozen", True
                ),
                "invalid frozen status",
            ),
        )
        for mutate, message in cases:
            with self.subTest(message=message):
                self._assert_manifest_mutation_rejected(mutate, message)

    def test_manifest_rejects_boolean_party_size_and_bad_schema_version(self) -> None:
        def boolean_party_size(manifest: dict[str, Any]) -> None:
            manifest["party_shapes"][0]["party_size"] = True

        self._assert_manifest_mutation_rejected(
            boolean_party_size, "unique 1-PC and 4-PC shapes"
        )

        def boolean_schema_version(manifest: dict[str, Any]) -> None:
            manifest["schema_version"] = True

        self._assert_manifest_mutation_rejected(
            boolean_schema_version, "unsupported Firelight G1 corpus manifest"
        )

    def test_manifest_rejects_unapproved_baseline_source(self) -> None:
        def replace_baseline(manifest: dict[str, Any]) -> None:
            manifest["baseline_sources"][0]["source_id"] = "unapproved-session"

        self._assert_manifest_mutation_rejected(
            replace_baseline, "unapproved FR-12 baseline"
        )

    def _fake_engine_bundle(self, *, matching: bool) -> tuple[Path, str]:
        build_root = Path(tempfile.mkdtemp(
            prefix="g1-test-build-",
            dir=str(spike.FIRELIGHT_SOURCE_ROOT),
        ))
        return _write_synthetic_engine_bundle(build_root, matching=matching)

    def test_checksum_mismatch_blocks_smoke_before_engine_execution(self) -> None:
        engine_path, sums_hash = self._fake_engine_bundle(matching=False)
        with (
            mock.patch.object(spike, "FIRELIGHT_SOURCE_ROOT", engine_path.parents[2]),
            mock.patch.object(spike, "RELEASE_SHA256SUMS_SHA256", sums_hash),
            mock.patch.object(spike.subprocess, "run") as run_engine,
        ):
            with self.assertRaisesRegex(ValueError, "checksum"):
                spike.smoke_corpus(self.corpus_root, engine_path)
        run_engine.assert_not_called()

    def test_checksum_mismatch_blocks_measurement_before_engine_execution(self) -> None:
        run_root = self._copy_run("checksum-measurement")
        spike.freeze_method(run_root, sample_count=1, warmup_count=0)
        engine_path, sums_hash = self._fake_engine_bundle(matching=False)
        with (
            mock.patch.object(spike, "FIRELIGHT_SOURCE_ROOT", engine_path.parents[2]),
            mock.patch.object(spike, "RELEASE_SHA256SUMS_SHA256", sums_hash),
            mock.patch.object(spike, "_run_measured_call") as run_measurement,
        ):
            with self.assertRaisesRegex(ValueError, "checksum"):
                spike.measure_corpus(run_root, engine_path)
        run_measurement.assert_not_called()

    def test_smoke_reverifies_build_and_scrubs_environment(self) -> None:
        engine_path, sums_hash = self._fake_engine_bundle(matching=True)
        fake_response = json.dumps({
            "ok": True,
            "phase": "ready",
            "revision": 0,
            "checkpoint": {},
        })
        completed = spike.subprocess.CompletedProcess(
            [str(engine_path)], 0, stdout=fake_response, stderr=""
        )
        with (
            mock.patch.object(spike, "FIRELIGHT_SOURCE_ROOT", engine_path.parents[2]),
            mock.patch.object(spike, "RELEASE_SHA256SUMS_SHA256", sums_hash),
            mock.patch.dict(
                os.environ,
                {
                    "PATH": "inherited-test-path",
                    "OPENAI_API_KEY": "test-placeholder",
                    "OPENROUTER_API_KEY": "test-placeholder",
                    "GEMINI_API_KEY": "test-placeholder",
                },
            ),
            mock.patch.object(spike.subprocess, "run", return_value=completed) as run_engine,
        ):
            report = spike.smoke_corpus(self.corpus_root, engine_path)

        self.assertEqual(report["status"], "passed")
        self.assertEqual(len(report["calls"]), 3)
        for call in run_engine.call_args_list:
            kwargs = call.kwargs
            self.assertEqual(kwargs["cwd"], str(self.corpus_root.resolve()))
            self.assertEqual(
                set(kwargs["env"]), {"HOME", "TMPDIR", "LANG", "LC_ALL"}
            )
            self.assertEqual(kwargs["env"]["HOME"], str(self.corpus_root.resolve()))
            self.assertEqual(kwargs["env"]["TMPDIR"], str(self.corpus_root.resolve()))
            self.assertNotIn("PATH", kwargs["env"])
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            self.assertNotIn("OPENROUTER_API_KEY", kwargs["env"])
            self.assertNotIn("GEMINI_API_KEY", kwargs["env"])
        verified = spike.verify_corpus(self.corpus_root)
        self.assertEqual(verified["smoke_report"], "smoke-report.json")


if __name__ == "__main__":
    unittest.main()
