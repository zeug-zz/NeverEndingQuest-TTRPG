# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.

"""Hermetic fake-engine tests for Firelight checkpoint-mode evaluation."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Mapping
from unittest import mock

from scripts import firelight_g1_checkpoint_mode_eval as evaluator
from scripts import firelight_g1_offline_spike as harness


class FirelightG1CheckpointModeEvalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        harness.SPIKE_ROOT.mkdir(parents=True, exist_ok=True)
        cls.test_root = Path(tempfile.mkdtemp(
            prefix="test-g1-checkpoint-mode-check-",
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
        engine_bytes = b"hermetic-checkpoint-mode-fake-engine"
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
        cls._constant_patchers = [
            mock.patch.object(
                harness, "FIRELIGHT_SOURCE_ROOT", cls.engine_source_root
            ),
            mock.patch.object(
                harness, "RELEASE_SHA256SUMS_SHA256", cls.sums_hash
            ),
        ]
        for patcher in cls._constant_patchers:
            patcher.start()

    @classmethod
    def tearDownClass(cls) -> None:
        for patcher in reversed(cls._constant_patchers):
            patcher.stop()
        shutil.rmtree(cls.test_root)

    def setUp(self) -> None:
        self.run_root = self.test_root / (
            "corpus-" + self.id().rsplit(".", 1)[-1]
        )
        self.run_root.mkdir()
        self.worlds = []
        for shape, count, roster in (
            ("party-1", 1, ("char:test/pc-1",)),
            ("party-4", 4, (
                "char:test/pc-1",
                "char:test/pc-2",
                "char:test/pc-3",
                "char:test/pc-4",
            )),
            ("stress-10000", 10000, ("char:stress/holder",)),
        ):
            source = [
                "rules { transfer unequips; wear any; }",
                'location "loc:test/A01" named "Test Room";',
            ]
            for character_id in roster:
                source.extend([
                    'character %s named "Test Character" at "loc:test/A01" {'
                    % json.dumps(character_id),
                    '  resource "hp" = 10 min 0 max 10;',
                    "}",
                ])
            if shape == "stress-10000":
                source.extend([
                    'item "item:test/one" named "Item One" { owner "char:stress/holder"; }',
                    'item "item:test/two" named "Item Two" { owner "char:stress/holder"; }',
                ])
            world_source = "\n".join(source) + "\n"
            relative_path = "worlds/%s.nql" % shape
            world_path = self.run_root / relative_path
            world_path.parent.mkdir(exist_ok=True)
            world_path.write_text(world_source, encoding="utf-8")

            def project(
                source_value: str = world_source,
                item_count: int = count,
            ):
                return source_value, item_count

            self.worlds.append({
                "shape": shape,
                "party_size": count if shape.startswith("party-") else None,
                "world_source": relative_path,
                "expected_item_count": count,
                "project_world": project,
            })
        (self.run_root / "corpus-marker.txt").write_text(
            "read-only fixture\n", encoding="ascii"
        )
        self.manifest = {
            "run_id": self.run_root.name,
            "measurement_status": "BUDGET_MISS",
            "measurement_report": "measurement-report.json",
        }
        self.frozen_method = {
            "sample_count": 2,
            "warmup_count": 1,
            "method_sha256": "d" * 64,
            "percentile_method": "nearest-rank",
            "budget_ms_p50_p95": harness._copy_latency_budget(),
        }

    def _fresh_state(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        return json.loads(json.dumps(state))

    def _fake_engine(
        self,
        *,
        mismatch_live_state: bool = False,
        reset_live_response_revision: bool = False,
        masked_protocol: bool = False,
    ):
        def run_engine(argv, run_dir, *, input_text, timeout=90):
            request = json.loads(input_text)
            is_live_state = (
                request.get("new_live_state") is True
                or "live_state" in request
            )
            if "actions" not in request:
                if is_live_state:
                    state = {
                        "format": "nql-live-state",
                        "version": 5,
                        "revision": 0,
                        "requests": [],
                        "journal": [],
                    }
                    response = {
                        "ok": True,
                        "phase": "ready",
                        "revision": 0,
                        "live_state": state,
                    }
                else:
                    state = {
                        "Genesis": {"world": request["world"]},
                        "Head": 0,
                        "History": [],
                        "State": {"revision": 0},
                    }
                    response = {
                        "ok": True,
                        "phase": "ready",
                        "revision": 0,
                        "checkpoint": state,
                    }
            else:
                request_id = request["request"]
                if is_live_state:
                    old_state = self._fresh_state(request["live_state"])
                    expected_revision = 0
                    state_revision = old_state["revision"] + 1
                    old_state["revision"] = state_revision
                    old_state["requests"].append({"id": request_id})
                    old_state["journal"].append(request["actions"])
                    state = old_state
                    revision = (
                        1
                        if masked_protocol or reset_live_response_revision
                        else state_revision
                    )
                else:
                    old_state = self._fresh_state(request["checkpoint"])
                    expected_revision = old_state["Head"]
                    revision = old_state["Head"] + 1
                    old_state["Head"] = revision
                    old_state["History"].append({
                        "request_id": request_id,
                        "actions": request["actions"],
                    })
                    old_state["State"] = {"revision": revision}
                    state = old_state
                event = {
                    "id": "event:%d:1" % revision,
                    "revision": revision,
                    "request_id": request_id,
                    "actor": request["actor"],
                    "operation": 0,
                    "kind": "JournalRecorded",
                    "action": request["actions"],
                }
                if mismatch_live_state and is_live_state:
                    event["kind"] = "MismatchedJournalRecorded"
                receipt = {
                    "revision": revision,
                    "request": {
                        "id": request_id,
                        "actions": request["actions"],
                    },
                    "events": [event],
                }
                if masked_protocol:
                    receipt["request"]["expected_revision"] = expected_revision
                response = {
                    "ok": True,
                    "phase": "executed",
                    "revision": revision,
                    "receipt": receipt,
                    "live_state" if is_live_state else "checkpoint": state,
                }
            return harness.subprocess.CompletedProcess(
                argv,
                0,
                stdout=json.dumps(response, ensure_ascii=True, separators=(",", ":")),
                stderr="",
            )

        return run_engine

    def _run_evaluation(
        self,
        output_root: Path,
        *,
        mismatch_live_state: bool = False,
        reset_live_response_revision: bool = False,
        sample_count: int | None = None,
        warmup_count: int | None = None,
    ):
        method = dict(self.frozen_method)
        if sample_count is not None:
            method["sample_count"] = sample_count
        if warmup_count is not None:
            method["warmup_count"] = warmup_count
        run_engine = mock.Mock(
            side_effect=self._fake_engine(
                mismatch_live_state=mismatch_live_state,
                reset_live_response_revision=reset_live_response_revision,
            )
        )
        load_averages = ([0.25, 0.5, 0.75], [0.30, 0.55, 0.80])
        with (
            mock.patch.object(
                harness, "verify_corpus", return_value=self.manifest
            ) as verify_corpus,
            mock.patch.object(
                harness, "_verify_frozen_method", return_value=method
            ),
            mock.patch.object(
                harness,
                "_measurement_worlds",
                return_value=self.worlds,
            ),
            mock.patch.object(
                evaluator,
                "_load_average",
                side_effect=load_averages,
            ),
            mock.patch.object(
                harness,
                "_run_engine",
                run_engine,
            ),
            mock.patch.object(
                harness.subprocess,
                "run",
                side_effect=AssertionError(
                    "evaluation must use the harness engine runner"
                ),
            ) as subprocess_run,
        ):
            report = evaluator.evaluate_checkpoint_modes(
                self.run_root,
                self.engine_path,
                output_root,
            )
        return report, verify_corpus, run_engine, subprocess_run

    def _run_masked_equivalence(
        self,
        output_root: Path,
        *,
        mismatch_live_state: bool = False,
        sample_count: int | None = None,
        warmup_count: int | None = None,
    ):
        method = dict(self.frozen_method)
        if sample_count is not None:
            method["sample_count"] = sample_count
        if warmup_count is not None:
            method["warmup_count"] = warmup_count
        run_engine = mock.Mock(side_effect=self._fake_engine(
            mismatch_live_state=mismatch_live_state,
            masked_protocol=True,
        ))
        with (
            mock.patch.object(
                harness, "verify_corpus", return_value=self.manifest
            ) as verify_corpus,
            mock.patch.object(
                harness, "_verify_frozen_method", return_value=method
            ),
            mock.patch.object(
                harness, "_measurement_worlds", return_value=self.worlds
            ),
            mock.patch.object(
                evaluator, "_load_average", return_value=[0.25, 0.5, 0.75]
            ),
            mock.patch.object(harness, "_run_engine", run_engine),
            mock.patch.object(
                evaluator,
                "_measure_turn",
                side_effect=AssertionError(
                    "masked equivalence must not execute timing stages"
                ),
            ),
            mock.patch.object(
                evaluator,
                "_write_state_payload",
                side_effect=AssertionError(
                    "masked equivalence must not write state payloads"
                ),
            ),
            mock.patch.object(
                harness.subprocess,
                "run",
                side_effect=AssertionError(
                    "evaluation must use the harness engine runner"
                ),
            ) as subprocess_run,
        ):
            report = evaluator.evaluate_masked_equivalence(
                self.run_root,
                self.engine_path,
                output_root,
            )
        return report, verify_corpus, run_engine, subprocess_run

    def _response_at_revision(
        self,
        revision: int,
        *,
        state_key: str,
        expected_revision: int = 0,
        body_after: int = 11,
    ) -> Dict[str, Any]:
        event = {
            "id": "event:%d:1" % revision,
            "revision": revision,
            "request_id": "req-1",
            "actor": {"kind": "character", "id": "char:test/pc-1"},
            "operation": 0,
            "kind": "JournalRecorded",
            "body": {
                "place": "loc:test/A01",
                "before": {"seq": 0},
                "after": {"seq": body_after},
            },
        }
        response = {
            "ok": True,
            "phase": "executed",
            "revision": revision,
            "answers": {"place": "loc:test/A01"},
            "receipt": {
                "revision": revision,
                "request": {
                    "id": "req-1",
                    "expected_revision": expected_revision,
                },
                "events": [event],
            },
        }
        response[state_key] = {"revision": revision}
        return response

    def test_evaluates_frozen_depths_and_keeps_run_tree_unchanged(self) -> None:
        output_root = self.test_root / "evaluation-output"
        run_hash_before = harness._tree_sha256(self.run_root)
        report, verify_corpus, run_engine, subprocess_run = self._run_evaluation(
            output_root
        )
        run_hash_after = harness._tree_sha256(self.run_root)

        verify_corpus.assert_called_once_with(self.run_root)
        self.assertEqual(run_hash_before, run_hash_after)
        self.assertEqual(report["input"]["tree_sha256_before"], run_hash_before)
        self.assertEqual(report["input"]["tree_sha256_after"], run_hash_after)
        self.assertTrue(report["input"]["read_only"])
        self.assertEqual(len(report["worlds"]), 3)
        self.assertEqual(run_engine.call_count, 360)
        subprocess_run.assert_not_called()
        self.assertEqual(report["correctness_equivalence"]["status"], "PASS")
        self.assertEqual(report["correctness_equivalence"]["pairs_compared"], 180)
        self.assertEqual(report["correctness_equivalence"]["mismatch_count"], 0)
        self.assertEqual(
            report["correctness_equivalence"]["raw_revision_mismatch_count"],
            0,
        )
        self.assertEqual(report["revision_numbering"]["status"], "PASS")
        self.assertEqual(report["schema_version"], 2)
        self.assertEqual(report["budget_summary"]["configuration_count"], 18)
        self.assertEqual(
            report["summary"]["sample_runtime_estimate"]["engine_calls_measured"],
            54,
        )
        self.assertEqual(
            report["summary"]["sample_runtime_estimate"][
                "engine_calls_history_prefix_setup"
            ],
            300,
        )
        self.assertEqual(
            report["summary"]["sample_runtime_estimate"][
                "engine_calls_world_initialization"
            ],
            6,
        )
        self.assertEqual(
            report["summary"]["sample_runtime_estimate"]["engine_calls_total"],
            360,
        )
        self.assertGreater(
            report["summary"]["sample_runtime_estimate"][
                "evaluation_elapsed_ns"
            ],
            0,
        )
        self.assertTrue(report["protocol"]["action_acceptance_checked"])
        self.assertFalse(
            report["upstream_performance_finding"]["upstream_contact"]
        )
        self.assertEqual(
            report["upstream_performance_finding"]["status"],
            "LOCAL_OFFLINE_MEASUREMENT_ONLY",
        )
        for world in report["worlds"]:
            self.assertEqual(
                [mode["mode"] for mode in world["modes"]],
                ["checkpoint", "live_state"],
            )
            for mode in world["modes"]:
                self.assertEqual(
                    [
                        depth["prior_accepted_actions"]
                        for depth in mode["depths"]
                    ],
                    [0, 10, 50],
                )
                for depth in mode["depths"]:
                    self.assertEqual(depth["sample_count"], 2)
                    self.assertEqual(depth["warmup_count"], 1)
                    self.assertEqual(
                        depth["percentile_method"],
                        "nearest-rank",
                    )
                    self.assertEqual(
                        set(depth["stages"]),
                        {
                            "projection",
                            "process_call",
                            "writeback_document",
                            "total",
                        },
                    )
                    self.assertEqual(
                        depth["process_substages"]["engine_wall"][
                            "sample_count"
                        ],
                        2,
                    )
                    self.assertGreater(
                        depth["sizes_bytes"]["request"]["p50_bytes"],
                        0,
                    )
                    self.assertGreater(
                        depth["sizes_bytes"]["response_stdout"]["p50_bytes"],
                        0,
                    )
                    self.assertGreater(
                        depth["sizes_bytes"]["persisted_state"]["p50_bytes"],
                        0,
                    )
                    state_size_key = (
                        "checkpoint_input"
                        if mode["mode"] == "checkpoint"
                        else "live_state_input"
                    )
                    self.assertEqual(
                        depth["sizes_bytes"][state_size_key]["p50_bytes"],
                        depth["sizes_bytes"]["state_input_bytes"],
                    )
        self.assertTrue((output_root / "report.json").is_file())
        self.assertTrue((output_root / "report.md").is_file())
        written_report = json.loads(
            (output_root / "report.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            written_report["report_kind"],
            "firelight-g1-checkpoint-mode-evaluation",
        )
        markdown = (output_root / "report.md").read_text(encoding="utf-8")
        self.assertIn("Upstream performance finding", markdown)
        self.assertIn("No upstream contact", markdown)

    def test_mismatch_is_visible_and_fails_semantic_equivalence(self) -> None:
        output_root = self.test_root / "mismatch-output"
        with mock.patch.object(evaluator, "HISTORY_DEPTHS", (0,)):
            report, _, _, _ = self._run_evaluation(
                output_root,
                mismatch_live_state=True,
                sample_count=1,
                warmup_count=0,
            )
        equivalence = report["correctness_equivalence"]
        self.assertEqual(equivalence["status"], "FAIL")
        self.assertEqual(equivalence["mismatch_count"], 3)
        self.assertTrue(equivalence["mismatches"])
        self.assertIn(
            "receipt",
            equivalence["mismatches"][0]["checkpoint_only_or_changed_fields"],
        )
        saved = json.loads(
            (output_root / "report.json").read_text(encoding="utf-8")
        )
        self.assertEqual(saved["correctness_equivalence"]["status"], "FAIL")

    def test_real_frozen_corpus_hash_is_unchanged_when_available(self) -> None:
        run_root = (
            harness.PROJECT_ROOT
            / "tmp"
            / "firelight-g1-offline-spike"
            / "g1-corpus-01"
        )
        if not run_root.is_dir():
            self.skipTest("the local frozen G1 corpus is not present")
        tree_hash_before = harness._tree_sha256(run_root)
        manifest = harness.verify_corpus(run_root)
        frozen_method = harness._verify_frozen_method(run_root, manifest)
        self.assertIsNotNone(frozen_method)
        reduced_method = dict(frozen_method)
        reduced_method["sample_count"] = 1
        reduced_method["warmup_count"] = 0
        output_root = self.test_root / "real-corpus-check-output"
        run_engine = mock.Mock(side_effect=self._fake_engine())
        with (
            mock.patch.object(
                harness, "verify_corpus", return_value=manifest
            ),
            mock.patch.object(
                harness,
                "_verify_frozen_method",
                return_value=reduced_method,
            ),
            mock.patch.object(
                evaluator,
                "_load_average",
                side_effect=([0.25, 0.5, 0.75], [0.30, 0.55, 0.80]),
            ),
            mock.patch.object(
                evaluator,
                "HISTORY_DEPTHS",
                (0,),
            ),
            mock.patch.object(
                harness,
                "_run_engine",
                run_engine,
            ),
            mock.patch.object(
                harness.subprocess,
                "run",
                side_effect=AssertionError(
                    "evaluation must use the harness engine runner"
                ),
            ),
        ):
            report = evaluator.evaluate_checkpoint_modes(
                run_root,
                self.engine_path,
                output_root,
            )
        tree_hash_after = harness._tree_sha256(run_root)
        self.assertEqual(tree_hash_before, tree_hash_after)
        self.assertEqual(report["input"]["tree_sha256_before"], tree_hash_before)
        self.assertEqual(report["input"]["tree_sha256_after"], tree_hash_after)
        self.assertTrue(report["input"]["read_only"])

    def test_response_equivalence_ignores_only_persisted_state(self) -> None:
        checkpoint = {
            "ok": True,
            "phase": "executed",
            "revision": 1,
            "receipt": {"events": [{"kind": "JournalRecorded"}]},
            "checkpoint": {"Head": 1},
        }
        live_state = {
            "ok": True,
            "phase": "executed",
            "revision": 1,
            "receipt": {"events": [{"kind": "JournalRecorded"}]},
            "live_state": {"revision": 1},
        }
        self.assertTrue(
            evaluator._responses_equivalent(checkpoint, live_state)
        )
        live_state["receipt"]["events"][0]["kind"] = "DifferentEvent"
        self.assertFalse(
            evaluator._responses_equivalent(checkpoint, live_state)
        )
        mismatch = evaluator._equivalence_observation(
            checkpoint,
            live_state,
            shape="party-1",
            prior_actions=0,
            label="sample-1",
            request_id="req-1",
        )
        self.assertFalse(mismatch["equivalent"])
        self.assertEqual(
            mismatch["checkpoint_only_or_changed_fields"],
            ["receipt"],
        )

    def _revision_relation_pair(
        self,
        *,
        checkpoint_revision: int = 3,
        checkpoint_expected_revision: int = 2,
        checkpoint_body_after: int = 11,
        live_body_after: int = 11,
    ):
        checkpoint = self._response_at_revision(
            checkpoint_revision,
            state_key="checkpoint",
            expected_revision=checkpoint_expected_revision,
            body_after=checkpoint_body_after,
        )
        live_state = self._response_at_revision(
            1,
            state_key="live_state",
            expected_revision=0,
            body_after=live_body_after,
        )
        live_state["live_state"]["revision"] = 3
        return checkpoint, live_state

    def test_masked_primary_comparison_passes_receipt_and_revision_only_changes(
        self,
    ) -> None:
        checkpoint, live_state = self._revision_relation_pair()
        observation = evaluator._masked_equivalence_observation(
            checkpoint,
            live_state,
            shape="party-1",
            prior_actions=2,
            label="sample-1",
        )
        self.assertTrue(observation["equivalent"])
        self.assertEqual(observation["differing_key_paths"], [])
        self.assertTrue(observation["receipt_equivalent"])
        self.assertTrue(observation["revision_relation"]["passed"])

    def test_masked_primary_comparison_reports_nonmasked_response_path(self) -> None:
        checkpoint, live_state = self._revision_relation_pair()
        live_state["answers"]["place"] = "loc:test/changed"
        observation = evaluator._masked_equivalence_observation(
            checkpoint,
            live_state,
            shape="party-1",
            prior_actions=2,
            label="changed-answer",
        )
        self.assertFalse(observation["equivalent"])
        self.assertEqual(
            observation["differing_key_paths"],
            ["$.answers.place"],
        )

    def test_masked_receipt_comparison_rejects_event_body_difference(self) -> None:
        checkpoint, live_state = self._revision_relation_pair(
            checkpoint_body_after=11,
            live_body_after=12,
        )
        observation = evaluator._masked_equivalence_observation(
            checkpoint,
            live_state,
            shape="party-1",
            prior_actions=2,
            label="changed-event-body",
        )
        self.assertTrue(observation["equivalent"])
        self.assertFalse(observation["receipt_equivalent"])
        self.assertEqual(
            observation["receipt_differing_key_paths"],
            ["$.receipt.events[0].body.after.seq"],
        )

    def test_masked_revision_relation_reports_invalid_counter(self) -> None:
        checkpoint, live_state = self._revision_relation_pair(
            checkpoint_revision=4,
        )
        observation = evaluator._masked_equivalence_observation(
            checkpoint,
            live_state,
            shape="party-1",
            prior_actions=2,
            label="invalid-checkpoint-revision",
        )
        self.assertTrue(observation["equivalent"])
        self.assertTrue(observation["receipt_equivalent"])
        self.assertFalse(observation["revision_relation"]["passed"])
        self.assertIn(
            "checkpoint.response.revision",
            [
                error["path"]
                for error in observation["revision_relation"]["exceptions"]
            ],
        )

    def test_equivalence_only_compares_pairs_without_timing_or_state_writes(
        self,
    ) -> None:
        output_root = self.test_root / "masked-equivalence-output"
        run_hash_before = harness._tree_sha256(self.run_root)
        with mock.patch.object(evaluator, "HISTORY_DEPTHS", (0, 1)):
            report, verify_corpus, run_engine, subprocess_run = (
                self._run_masked_equivalence(
                    output_root,
                    sample_count=1,
                    warmup_count=0,
                )
            )
        run_hash_after = harness._tree_sha256(self.run_root)

        verify_corpus.assert_called_once_with(self.run_root)
        subprocess_run.assert_not_called()
        self.assertEqual(run_engine.call_count, 24)
        self.assertEqual(run_hash_before, run_hash_after)
        self.assertTrue(report["input"]["read_only"])
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["masked_correctness"]["pairs_compared"], 12)
        self.assertEqual(report["masked_correctness"]["A"]["status"], "PASS")
        self.assertEqual(report["masked_correctness"]["B"]["status"], "PASS")
        self.assertEqual(
            report["masked_correctness"]["revision_relation"]["status"],
            "PASS",
        )
        self.assertTrue(all(
            pair["equivalent"]
            for pair in report["masked_correctness"]["pairs"]
        ))
        self.assertEqual(
            report["comparison_scope"]["timing_stages_performed"],
            [],
        )
        self.assertFalse(
            report["comparison_scope"]["mode_state_payload_writeback_performed"]
        )
        self.assertEqual(
            sorted(
                str(path.relative_to(output_root))
                for path in output_root.rglob("*")
                if path.is_file()
            ),
            ["report.json", "report.md"],
        )
        saved = json.loads(
            (output_root / "report.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            saved["report_kind"],
            "firelight-g1-checkpoint-mode-masked-equivalence",
        )
        markdown = (output_root / "report.md").read_text(encoding="utf-8")
        self.assertIn("A: PASS (0 exceptions)", markdown)
        self.assertIn("revision_relation: PASS", markdown)

    def test_equivalence_only_preserves_write_once_output_rule(self) -> None:
        output_root = self.test_root / "masked-write-once-output"
        with mock.patch.object(evaluator, "HISTORY_DEPTHS", (0,)):
            self._run_masked_equivalence(
                output_root,
                sample_count=1,
                warmup_count=0,
            )
        report_bytes = (output_root / "report.json").read_bytes()
        markdown_bytes = (output_root / "report.md").read_bytes()
        with (
            mock.patch.object(
                evaluator, "_load_average", return_value=[0.25, 0.5, 0.75]
            ),
            self.assertRaisesRegex(FileExistsError, "existing evaluation"),
        ):
            evaluator.evaluate_masked_equivalence(
                self.run_root,
                self.engine_path,
                output_root,
            )
        self.assertEqual((output_root / "report.json").read_bytes(), report_bytes)
        self.assertEqual((output_root / "report.md").read_bytes(), markdown_bytes)

    def test_equivalence_only_uses_load_guard_before_corpus_verification(self) -> None:
        with (
            mock.patch.object(
                evaluator, "_load_average", return_value=[3.01, 2.0, 1.0]
            ),
            mock.patch.object(
                harness,
                "verify_corpus",
                side_effect=AssertionError("load guard should run first"),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "exceeds 3.0"):
                evaluator.evaluate_masked_equivalence(
                    self.run_root,
                    self.engine_path,
                    self.test_root / "masked-load-refusal-output",
                )

    def test_equivalence_only_and_timing_are_mutually_exclusive(self) -> None:
        with self.assertRaises(SystemExit):
            evaluator.build_parser().parse_args([
                "--run-dir", str(self.run_root),
                "--engine", str(self.engine_path),
                "--out-dir", str(self.test_root / "parser-output"),
                "--equivalence-only",
                "--timing",
            ])

    def test_constant_revision_offset_normalizes_and_preserves_raw_count(self) -> None:
        offsets: Dict[str, int | None] = {}
        observations = []
        for checkpoint_revision, live_revision in ((4, 3), (7, 6)):
            observations.append(evaluator._equivalence_observation(
                self._response_at_revision(
                    checkpoint_revision,
                    state_key="checkpoint",
                ),
                self._response_at_revision(
                    live_revision,
                    state_key="live_state",
                ),
                shape="party-1",
                prior_actions=0,
                label="constant-offset-%d" % checkpoint_revision,
                revision_offsets=offsets,
            ))

        correctness = evaluator._correctness_equivalence_report(observations)
        numbering = evaluator._revision_numbering_report(observations)
        self.assertEqual(correctness["status"], "PASS")
        self.assertEqual(correctness["mismatch_count"], 0)
        self.assertEqual(correctness["raw_revision_mismatch_count"], 2)
        self.assertEqual(numbering["status"], "PASS")
        self.assertEqual(
            numbering["offsets_by_shape"]["party-1"]["observed_offsets"],
            [1],
        )

    def test_nonconstant_revision_offset_fails_shape_numbering(self) -> None:
        offsets: Dict[str, int | None] = {}
        first = evaluator._equivalence_observation(
            self._response_at_revision(4, state_key="checkpoint"),
            self._response_at_revision(3, state_key="live_state"),
            shape="party-1",
            prior_actions=0,
            label="offset-one",
            revision_offsets=offsets,
        )
        second = evaluator._equivalence_observation(
            self._response_at_revision(7, state_key="checkpoint"),
            self._response_at_revision(5, state_key="live_state"),
            shape="party-1",
            prior_actions=10,
            label="offset-two",
            revision_offsets=offsets,
        )
        correctness = evaluator._correctness_equivalence_report([first, second])
        numbering = evaluator._revision_numbering_report([first, second])
        self.assertFalse(second["equivalent"])
        self.assertFalse(second["revision_numbering_consistent"])
        self.assertEqual(correctness["status"], "FAIL")
        self.assertEqual(correctness["raw_revision_mismatch_count"], 2)
        self.assertEqual(correctness["mismatch_count"], 1)
        self.assertEqual(numbering["status"], "FAIL")

    def test_evaluation_report_rejects_offsets_that_change_with_history_depth(self) -> None:
        output_root = self.test_root / "depth-varying-revision-output"
        with mock.patch.object(evaluator, "HISTORY_DEPTHS", (0, 1)):
            report, _, _, _ = self._run_evaluation(
                output_root,
                reset_live_response_revision=True,
                sample_count=1,
                warmup_count=0,
            )
        self.assertEqual(report["revision_numbering"]["status"], "FAIL")
        self.assertEqual(
            report["revision_numbering"]["offsets_by_shape"]["party-1"][
                "observed_offsets"
            ],
            [0, 1],
        )
        self.assertEqual(
            report["correctness_equivalence"]["raw_revision_mismatch_count"],
            3,
        )
        self.assertEqual(report["correctness_equivalence"]["status"], "FAIL")

    def test_nonrevision_event_body_difference_remains_a_mismatch(self) -> None:
        offsets: Dict[str, int | None] = {}
        observation = evaluator._equivalence_observation(
            self._response_at_revision(
                4,
                state_key="checkpoint",
                body_after=11,
            ),
            self._response_at_revision(
                3,
                state_key="live_state",
                body_after=12,
            ),
            shape="party-1",
            prior_actions=0,
            label="changed-event-body",
            revision_offsets=offsets,
        )
        self.assertFalse(observation["equivalent"])
        self.assertTrue(observation["revision_numbering_consistent"])
        self.assertEqual(
            observation["checkpoint_only_or_changed_fields"],
            ["receipt"],
        )

    def test_other_revision_like_receipt_fields_are_not_normalized(self) -> None:
        observation = evaluator._equivalence_observation(
            self._response_at_revision(
                4,
                state_key="checkpoint",
                expected_revision=3,
            ),
            self._response_at_revision(
                3,
                state_key="live_state",
                expected_revision=0,
            ),
            shape="party-1",
            prior_actions=0,
            label="expected-revision-remains-compared",
            revision_offsets={},
        )
        self.assertFalse(observation["equivalent"])
        self.assertEqual(
            observation["checkpoint_only_or_changed_fields"],
            ["receipt"],
        )

    def test_existing_output_directory_is_refused(self) -> None:
        output_root = self.test_root / "already-exists"
        output_root.mkdir()
        with self.assertRaisesRegex(FileExistsError, "existing evaluation"):
            evaluator._evaluation_out_dir(output_root, self.run_root)

    def test_existing_output_reports_cannot_be_overwritten(self) -> None:
        output_root = self.test_root / "write-once-output"
        self._run_evaluation(output_root)
        report_path = output_root / "report.json"
        markdown_path = output_root / "report.md"
        original_report = report_path.read_bytes()
        original_markdown = markdown_path.read_bytes()
        with self.assertRaisesRegex(FileExistsError, "existing evaluation"):
            self._run_evaluation(output_root)
        self.assertEqual(report_path.read_bytes(), original_report)
        self.assertEqual(markdown_path.read_bytes(), original_markdown)

    def test_load_guard_refuses_without_override(self) -> None:
        with (
            mock.patch.object(
                evaluator, "_load_average", return_value=[3.01, 2.0, 1.0]
            ),
            mock.patch.object(
                harness,
                "verify_corpus",
                side_effect=AssertionError("load guard should run first"),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "exceeds 3.0"):
                evaluator.evaluate_checkpoint_modes(
                    self.run_root,
                    self.engine_path,
                    self.test_root / "load-refusal-output",
                )

    def test_runner_boundary_has_one_harness_call_and_no_direct_subprocess(self) -> None:
        source = Path(evaluator.__file__).read_text(encoding="ascii")
        self.assertEqual(source.count("harness._run_engine("), 1)
        self.assertNotIn("subprocess.run(", source)


if __name__ == "__main__":
    unittest.main()
