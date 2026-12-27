# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""A line typed while the game answers: box open, Send waits, nothing queued."""

from pathlib import Path
import json
import re
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
GAME_INTERFACE = ROOT / "web" / "templates" / "game_interface.html"
FUNCTIONS = ("syncInputAndPortraitUiState", "sendInput", "showHelp", "handleKeyDown")

STUB = r"""
let connected = true, gameStarted = true, backendIsProcessing = false;
let backendStatusMessage = 'The Narrator is thinking';
let portraitOperationInFlight = false, portraitOperationMessage = '';
let focused = 0, sent = [];
const input = { value: '', disabled: false, placeholder: '', focus() { focused++; } };
const button = { disabled: false, textContent: 'Send' };
const document = { getElementById: (id) => id === 'user-input' ? input : button };
const window = { active_character: 'Ada' };
const socket = { emit: (name, data) => sent.push([name, data.input]) };
const setPortraitButtonsDisabled = () => {};
const resetTextareaHeight = () => {};
const setTimeout = (run) => run();
"""

SCENARIO = r"""
const enter = () => handleKeyDown({ key: 'Enter', shiftKey: false, preventDefault() {} });
const snap = () => ({ inputDisabled: input.disabled, sendDisabled: button.disabled,
    label: button.textContent, value: input.value, sent: sent.length, focused,
    placeholder: input.placeholder });
const out = {};
backendIsProcessing = true;
input.value = 'I open the door';
syncInputAndPortraitUiState(); enter(); sendInput(); showHelp();
out.waiting = snap();
backendIsProcessing = false;
syncInputAndPortraitUiState();
out.ready = snap();
enter();
out.sentReady = snap();
input.value = 'kept';
portraitOperationInFlight = true;
syncInputAndPortraitUiState(); enter(); showHelp();
out.portrait = snap();
portraitOperationInFlight = false;
gameStarted = false; backendIsProcessing = true;
syncInputAndPortraitUiState();
out.notStarted = snap();
gameStarted = true; connected = false;
syncInputAndPortraitUiState();
out.offline = snap();
console.log(JSON.stringify(out));
"""


def _function_source(html, name):
    """Return one top-level template function, matched by its indentation."""
    match = re.search(
        r"^([ \t]*)function %s\(.*?^\1\}$" % name, html, re.MULTILINE | re.DOTALL
    )
    if match is None:
        raise AssertionError("function not found: %s" % name)
    return match.group(0)


class TestTypeWhileWaiting(unittest.TestCase):
    def setUp(self):
        self.html = GAME_INTERFACE.read_text(encoding="utf-8")

    def test_guard_and_label_exist(self):
        send = _function_source(self.html, "sendInput")
        self.assertIn("backendIsProcessing || portraitOperationInFlight", send)
        self.assertIn("'Waiting for the Narrator'", self.html)
        self.assertEqual(self.html.count("socket.emit('user_input'"), 1)

    def test_turn_highlight_follows_send_button(self):
        self.assertIn(
            "const isPlayerTurn = !document.getElementById('send-button').disabled;",
            self.html,
        )

    @unittest.skipUnless(shutil.which("node"), "node is not available")
    def test_behaviour_with_stub_dom(self):
        sources = "\n".join(_function_source(self.html, name) for name in FUNCTIONS)
        result = subprocess.run(
            [shutil.which("node")],
            input=STUB + sources + SCENARIO,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        out = json.loads(result.stdout)

        waiting = out["waiting"]
        self.assertFalse(waiting["inputDisabled"])
        self.assertTrue(waiting["sendDisabled"])
        self.assertEqual(waiting["label"], "Waiting for the Narrator")
        self.assertEqual(waiting["value"], "I open the door")
        self.assertEqual((waiting["sent"], waiting["focused"]), (0, 0))
        self.assertEqual(waiting["placeholder"], "The Narrator is thinking")

        self.assertFalse(out["ready"]["sendDisabled"])
        self.assertEqual(out["ready"]["label"], "Send")
        self.assertEqual(out["ready"]["value"], "I open the door")
        self.assertEqual(out["sentReady"]["sent"], 1)
        self.assertEqual(out["sentReady"]["value"], "")

        for state in ("portrait", "notStarted", "offline"):
            self.assertTrue(out[state]["inputDisabled"], state)
            self.assertTrue(out[state]["sendDisabled"], state)
            self.assertEqual(out[state]["label"], "Send", state)
        self.assertEqual(out["portrait"]["sent"], 1)
        self.assertEqual(out["portrait"]["value"], "kept")


if __name__ == "__main__":
    unittest.main()
