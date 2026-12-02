# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Hermetic fake-engine tests for the Firelight G1 stress profiler."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from scripts import firelight_g1_offline_spike as harness
from scripts import firelight_g1_stress_profile as profiler


class FirelightG1StressProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        harness.SPIKE_ROOT.mkdir(parents=True, exist_ok=True)
        cls.test_root = Path(tempfile.mkdtemp(
            prefix="test-g1-stress-profile-",
            dir=str(harness.SPIKE_ROOT),
        ))
        cls.engine_source_root = cls.test_root / "engine-source"
        cls.engine_root = cls.engine_source_root / "verified-build"
        cls.engine_build = cls.engine_root / "build"
        cls.engine_release = cls.engine_root / "release"
        cls.engine_build.mkdir(parents=True)
        cls.engine_release.mkdir(parents=True)

        engine_name = "firelight-apply-" + harness._host_platform().replace(
            "/", "-"
        )
        cls.engine_path = cls.engine_build / engine_name
        engine_bytes = b"hermetic-profiler-fake-engine"
        cls.engine_path.write_bytes(engine_bytes)
        engine_hash = hashlib.sha256(engine_bytes).hexdigest()
        cls.sums_path = cls.engine_release / "SHA256SUMS"
        cls.sums_path.write_text(
            "%s  %s\n" % (engine_hash, engine_name),
            encoding="ascii",
        )
        cls.sums_hash = hashlib.sha256(cls.sums_path.read_bytes()).hexdigest()
        harness._write_json(cls.engine_build / "build-record.json", {
            "platform": harness._host_platform(),
            "source_commit": harness.FIRELIGHT_COMMIT,
            "outputs": [{
                "name": engine_name,
                "expected_sha256": engine_hash,
                "actual_sha256": engine_hash,
                "comparison": "MATCH",
            }],
        })

        cls._patchers = [
            mock.patch.object(
                harness, "FIRELIGHT_SOURCE_ROOT", cls.engine_source_root
            ),
            mock.patch.object(
                harness, "RELEASE_SHA256SUMS_SHA256", cls.sums_hash
            ),
        ]
        for patcher in cls._patchers:
            patcher.start()

        cls.world_source = harness._stress_world_source()
        cls.response_text = json.dumps({
            "ok": True,
            "phase": "ready",
            "revision": 7,
            "checkpoint": {
                "state": "ready",
                "items": [
                    {"id": item_number, "name": "item-%d" % item_number}
                    for item_number in range(64)
                ],
            },
        }, sort_keys=True)
        cls.frozen_method = {
            "sample_count": 2,
            "warmup_count": 1,
            "method_sha256": "d" * 64,
            "percentile_method": "nearest-rank",
            "budget_ms_p50_p95": harness._LATENCY_BUDGET_MS_P50_P95,
        }

    @classmethod
    def tearDownClass(cls) -> None:
        for patcher in reversed(cls._patchers):
            patcher.stop()
        shutil.rmtree(cls.test_root)

    def setUp(self) -> None:
        self.run_root = self.test_root / (
            "corpus-" + self.id().rsplit(".", 1)[-1]
        )
        stress_path = self.run_root / "stress-10000" / "world.nql"
        stress_path.parent.mkdir(parents=True)
        stress_path.write_text(self.world_source, encoding="utf-8")
        measurement_report = {
            "run_id": self.run_root.name,
            "status": "BUDGET_MISS",
            "worlds": [{
                "shape": "stress-10000",
                "latency_ms": {
                    "writeback_document": {
                        "p50_ns": 30_089_916,
                        "p50_ms": 30.09,
                        "sample_count": 200,
                    },
                },
            }],
        }
        harness._write_json(
            self.run_root / "measurement-report.json",
            measurement_report,
        )
        self.manifest = {
            "run_id": self.run_root.name,
            "stress_world": {
                "item_count": harness.STRESS_ITEM_COUNT,
                "world_source": "stress-10000/world.nql",
            },
            "frozen_method": {
                "path": "frozen-method.json",
                "sha256": "c" * 64,
            },
            "measurement_status": "BUDGET_MISS",
            "measurement_report": "measurement-report.json",
            "artifact_sha256": {
                "measurement-report.json": "e" * 64,
            },
        }

    def _fake_engine_completed(self) -> Any:
        return harness.subprocess.CompletedProcess(
            ["fake-firelight-apply"],
            0,
            stdout=self.response_text,
            stderr="",
        )

    def _run_profile(
        self,
        out_dir: Path,
        *,
        response_side_effect: Any = None,
        allow_load: bool = False,
        load_averages: Any = None,
    ):
        result = self._fake_engine_completed()
        run_engine = mock.Mock(
            side_effect=response_side_effect,
            return_value=result,
        )
        if response_side_effect is None:
            run_engine.side_effect = None
        with (
            mock.patch.object(
                harness, "verify_corpus", return_value=self.manifest
            ) as verify_corpus,
            mock.patch.object(
                harness,
                "verify_corpus_for_measurement",
                side_effect=AssertionError(
                    "profiler must permit a verified corpus with recorded measurement"
                ),
            ),
            mock.patch.object(
                harness,
                "_verify_frozen_method",
                return_value=self.frozen_method,
            ),
            mock.patch.object(
                profiler,
                "_load_average",
                side_effect=load_averages or (
                    [0.25, 0.5, 0.75],
                    [0.3, 0.55, 0.8],
                ),
            ),
            mock.patch.object(
                harness, "_stress_world_source", return_value=self.world_source
            ),
            mock.patch.object(
                harness, "_run_engine", run_engine
            ),
            mock.patch.object(
                harness.subprocess,
                "run",
                side_effect=AssertionError(
                    "profiler must use the harness engine runner"
                ),
            ) as subprocess_run,
        ):
            report = profiler.profile_stress_world(
                self.run_root,
                self.engine_path,
                out_dir,
                allow_load=allow_load,
            )
        return report, verify_corpus, run_engine, subprocess_run

    def test_profiles_recorded_miss_with_frozen_method_and_isolated_outputs(self):
        out_dir = self.test_root / "profile-output"
        input_hash_before = harness._tree_sha256(self.run_root)
        report, verify_corpus, run_engine, subprocess_run = self._run_profile(
            out_dir
        )
        input_hash_after = harness._tree_sha256(self.run_root)

        verify_corpus.assert_called_once_with(self.run_root)
        self.assertEqual(run_engine.call_count, 12)
        subprocess_run.assert_not_called()
        self.assertEqual(input_hash_before, input_hash_after)
        self.assertEqual(report["source_measurement"]["status"], "BUDGET_MISS")
        self.assertEqual(report["frozen_method"]["sample_count"], 2)
        self.assertEqual(report["frozen_method"]["warmup_count"], 1)
        self.assertEqual(
            report["input"]["world_source_size_utf8_bytes"],
            len(self.world_source.encode("utf-8")),
        )
        self.assertEqual(report["input"]["item_count"], 10000)
        self.assertEqual(
            set(report["measurements"]["baseline"]["stages"]),
            {"projection", "process_call", "writeback_document", "total"},
        )
        self.assertEqual(
            set(report["measurements"]["baseline"]["stages"]["process_call"][
                "sub_stages"
            ]),
            {
                "request_encode",
                "engine_call",
                "response_decode_validation",
            },
        )
        self.assertIn(
            "response_bytes_encode",
            report["measurements"]["response_decode_variant"]["stages"][
                "process_call"
            ]["sub_stages"],
        )
        self.assertEqual(
            set(report["measurements"]["baseline"]["stages"][
                "writeback_document"
            ]["sub_stages"]),
            {
                "tempdir_create",
                "checkpoint_json_dump_file",
                "checkpoint_flush",
                "checkpoint_fsync",
                "checkpoint_atomic_replace",
                "checkpoint_writer_other",
                "document_json_serialization",
                "document_json_write",
                "tempdir_cleanup",
            },
        )
        self.assertTrue(report["timing_reconciliation"]["within_tolerance"])
        self.assertTrue(
            report["measurements"]["baseline"]["timing_reconciliation"][
                "within_tolerance"
            ]
        )
        self.assertEqual(
            report["measurements"]["baseline"]["stages"]["total"][
                "budget_ms_p50_p95"
            ],
            [100, 250],
        )
        self.assertEqual(
            report["variants"]["writeback_document"]["decision"],
            "CANDIDATE",
        )
        self.assertEqual(
            report["variants"]["response_decode"]["shape_validation_passes"],
            1,
        )
        self.assertGreater(
            report["measurements"]["baseline"]["diagnostic_stages"][
                "checkpoint_json_dump_stringio"
            ]["p50_ns"],
            0,
        )
        self.assertTrue(
            report["equivalence_checks"][
                "checkpoint_json_sha256_matches_real_write_json"
            ]
        )
        self.assertEqual(
            report["equivalence_checks"]["checkpoint_json_sha256"][
                "real_write_json"
            ],
            report["equivalence_checks"]["checkpoint_json_sha256"][
                "pre_serialized_candidate"
            ],
        )
        self.assertTrue(
            report["equivalence_checks"]["response_decode_raw_stdout_bytes_equal"]
        )
        fidelity = report["fidelity_vs_official_measurement"]
        self.assertEqual(fidelity["status"], "FAIL")
        self.assertFalse(fidelity["within_tolerance"])
        self.assertEqual(
            fidelity["official_writeback_document_p50_ns"],
            30_089_916,
        )
        self.assertGreater(
            fidelity["profiler_baseline_writeback_document_p50_ns"],
            0,
        )
        self.assertIn(
            "Official writeback fidelity",
            (out_dir / "profile-report.md").read_text(encoding="utf-8"),
        )
        self.assertTrue(
            (out_dir / "profile-report.json").is_file()
        )
        self.assertTrue(
            (out_dir / "profile-report.md").is_file()
        )
        self.assertIn("result: **FAIL**", (out_dir / "profile-report.md").read_text(
            encoding="utf-8"
        ))

        with self.assertRaises(FileExistsError):
            profiler.profile_stress_world(
                self.run_root,
                self.engine_path,
                out_dir,
            )

    def test_high_load_refuses_before_corpus_or_engine_access(self):
        out_dir = self.test_root / "high-load-output"
        with (
            mock.patch.object(
                profiler, "_load_average", return_value=[3.01, 3.5, 4.0]
            ),
            mock.patch.object(
                harness,
                "verify_corpus",
                side_effect=AssertionError("corpus verification should not run"),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "exceeds 3.0"):
                profiler.profile_stress_world(
                    self.run_root,
                    self.engine_path,
                    out_dir,
                )
        self.assertFalse(out_dir.exists())

    def test_unmeasured_corpus_is_rejected_before_engine_verification(self):
        out_dir = self.test_root / "unmeasured-output"
        unmeasured_manifest = dict(self.manifest)
        unmeasured_manifest["measurement_status"] = "NOT_STARTED"
        unmeasured_manifest["measurement_report"] = None
        with (
            mock.patch.object(
                harness, "verify_corpus", return_value=unmeasured_manifest
            ),
            mock.patch.object(
                profiler, "_load_average", return_value=[0.1, 0.2, 0.3]
            ),
            mock.patch.object(
                harness,
                "_verified_engine",
                side_effect=AssertionError(
                    "engine verification must not run for an unmeasured corpus"
                ),
            ),
        ):
            with self.assertRaisesRegex(
                ValueError, "requires a verified original corpus measurement"
            ):
                profiler.profile_stress_world(
                    self.run_root,
                    self.engine_path,
                    out_dir,
                )
        self.assertFalse(out_dir.exists())

    def test_allow_load_records_override_and_start_and_end_load(self):
        out_dir = self.test_root / "allowed-high-load-output"
        load_values = (
            [3.25, 3.5, 3.75],
            [3.0, 3.25, 3.5],
        )
        report, _, run_engine, _ = self._run_profile(
            out_dir,
            allow_load=True,
            load_averages=load_values,
        )
        self.assertEqual(run_engine.call_count, 12)
        self.assertTrue(report["host"]["load_guard_overridden"])
        self.assertEqual(report["host"]["load_average_start"], load_values[0])
        self.assertEqual(report["host"]["load_average_end"], load_values[1])

    def test_profile_output_must_be_new_and_outside_corpus(self):
        with self.assertRaisesRegex(ValueError, "inside the corpus"):
            profiler._profile_out_dir(
                self.run_root / "profile-output",
                self.run_root,
            )
        existing = self.test_root / "already-exists"
        existing.mkdir()
        with self.assertRaisesRegex(FileExistsError, "existing profile"):
            profiler._profile_out_dir(existing, self.run_root)

    def test_markdown_report_is_atomic_write_once(self):
        report_path = self.test_root / "write-once" / "profile-report.md"
        profiler._write_text_once(report_path, "first\n")
        with self.assertRaises(FileExistsError):
            profiler._write_text_once(report_path, "replacement\n")
        self.assertEqual(report_path.read_text(encoding="utf-8"), "first\n")

    def test_fidelity_assessment_passes_at_exact_tolerance(self):
        fidelity = profiler._fidelity_assessment(
            125,
            {
                "report_path": "measurement-report.json",
                "report_sha256": "f" * 64,
                "p50_ns": 100,
                "p50_ms": 0.0001,
            },
        )
        self.assertEqual(fidelity["status"], "PASS")
        self.assertTrue(fidelity["within_tolerance"])
        self.assertEqual(fidelity["absolute_difference_percent"], 25.0)

    def test_main_returns_failure_when_profile_fidelity_fails(self):
        report = {
            "frozen_method": {
                "sample_count": 200,
                "warmup_count": 20,
            },
            "fidelity_vs_official_measurement": {"status": "FAIL"},
        }
        with mock.patch.object(
            profiler,
            "profile_stress_world",
            return_value=report,
        ):
            self.assertEqual(
                profiler.main([
                    "--run-dir",
                    "tmp/run",
                    "--engine",
                    "tmp/engine",
                    "--out-dir",
                    "tmp/output",
                ]),
                1,
            )

    def test_variant_response_mismatch_fails_closed_without_input_mutation(self):
        out_dir = self.test_root / "mismatch-output"
        input_hash_before = harness._tree_sha256(self.run_root)
        different_response = json.dumps({
            "ok": True,
            "phase": "ready",
            "revision": 8,
            "checkpoint": {"state": "different"},
        })
        results = iter((
            self._fake_engine_completed(),
            harness.subprocess.CompletedProcess(
                ["fake-firelight-apply"],
                0,
                stdout=different_response,
                stderr="",
            ),
            self._fake_engine_completed(),
        ))
        with (
            mock.patch.object(
                harness, "verify_corpus", return_value=self.manifest
            ),
            mock.patch.object(
                harness,
                "_verify_frozen_method",
                return_value=self.frozen_method,
            ),
            mock.patch.object(
                profiler, "_load_average", return_value=[0.1, 0.2, 0.3]
            ),
            mock.patch.object(
                harness, "_stress_world_source", return_value=self.world_source
            ),
            mock.patch.object(harness, "_run_engine", side_effect=results),
        ):
            with self.assertRaisesRegex(
                ValueError, "paired engine responses differ"
            ):
                profiler.profile_stress_world(
                    self.run_root,
                    self.engine_path,
                    out_dir,
                )
        self.assertEqual(input_hash_before, harness._tree_sha256(self.run_root))
        self.assertFalse((out_dir / "profile-report.json").exists())


if __name__ == "__main__":
    unittest.main()
