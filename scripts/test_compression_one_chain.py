#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""History compression makes one attempt chain, with no token cap."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.ai import chunked_compression as chunked
from core.ai import chunked_compression_integration as integration
from core.generators import location_summarizer
from utils.llm_router import llm


def _history():
    history = []
    for index in range(integration.COMPRESSION_TRIGGER):
        history.append({"role": "user", "content": "Location transition: %d" % index})
        history.append({
            "role": "assistant",
            "content": "=== LOCATION SUMMARY ===\n\nRoom %d: quiet." % index,
        })
    return history


class CompressionOneChainTest(unittest.TestCase):
    def setUp(self):
        previous = os.getcwd()
        scratch = tempfile.TemporaryDirectory(dir="tmp")
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name).resolve() / "history.json"
        self.path.write_text(json.dumps(_history()), encoding="utf-8")
        # Compression writes backups and reports into the working directory.
        os.chdir(scratch.name)
        self.addCleanup(os.chdir, previous)
        flag = mock.patch.object(integration, "_compression_blocked", False)
        flag.start()
        self.addCleanup(flag.stop)

    def _check(self):
        return integration.check_and_perform_chunked_compression(str(self.path))

    def test_summarizer_makes_one_uncapped_call(self):
        summarizer = location_summarizer.LocationSummarizer()
        with mock.patch.object(llm, "call", return_value="Chronicle") as call:
            summarizer.generate_location_summary("A", "B", [], {}, [])
        call.assert_called_once()
        self.assertNotIn("max_tokens", call.call_args.kwargs)

    def test_failure_keeps_history_and_is_not_retried(self):
        before = self.path.read_bytes()
        for reply in ({"side_effect": RuntimeError("timeout")}, {"return_value": " "}):
            integration._compression_blocked = False
            with mock.patch.object(llm, "call", **reply) as call:
                self.assertFalse(self._check())
                self.assertFalse(self._check())
            call.assert_called_once()
            self.assertEqual(self.path.read_bytes(), before)

    def test_abandoned_attempt_is_not_retried(self):
        with mock.patch.object(llm, "call", side_effect=KeyboardInterrupt) as call:
            with self.assertRaises(KeyboardInterrupt):
                self._check()
            self.assertFalse(self._check())
        call.assert_called_once()

    def test_success_clears_the_flag(self):
        with mock.patch.object(llm, "call", return_value="Chronicle"):
            self.assertTrue(self._check())
        self.assertFalse(integration._compression_blocked)

    def test_count_restarts_after_a_chronicle(self):
        history = _history()
        history.insert(-2, {
            "role": "assistant",
            "content": "=== LOCATION SUMMARY ===\n[AI-Generated Chronicle Summary]",
        })
        self.path.write_text(json.dumps(history), encoding="utf-8")
        with mock.patch.object(chunked, "LocationSummarizer") as summarizer:
            self.assertFalse(self._check())
        summarizer.assert_not_called()
        self.assertFalse(integration._compression_blocked)


if __name__ == "__main__":
    unittest.main()
