# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""
Journal diary UI MVP source-contract tests.
"""

import os
import json
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestJournalDiaryUiMVP(unittest.TestCase):
    """Source-contract coverage for Diary tab UI integration."""

    @classmethod
    def setUpClass(cls) -> None:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        template_path = os.path.join(repo_root, "web", "templates", "game_interface.html")
        with open(template_path, "r", encoding="utf-8") as handle:
            cls.source = handle.read()

    def test_journal_tabs_exist(self) -> None:
        self.assertIn('id="journal-tab-quests"', self.source)
        self.assertIn('id="journal-tab-diary"', self.source)

    def test_diary_download_button_contract_exists(self) -> None:
        self.assertIn('Download the story so far...', self.source)
        self.assertIn("downloadStorySoFar", self.source)
        self.assertIn("/api/journal/story-so-far/pdf", self.source)

    def test_diary_fetch_contract_exists(self) -> None:
        self.assertIn("async function requestDiaryData()", self.source)
        self.assertIn("/api/journal/diary", self.source)
        self.assertIn("renderDiaryToPages", self.source)

    def test_journal_headings_and_bodies_are_escaped_not_rewritten(self) -> None:
        self.assertIn("journalEscapeHtml(entry.heading", self.source)
        self.assertIn("journalEscapeHtml(entry.summary", self.source)
        self.assertIn("white-space: pre-wrap", self.source)

    def test_rewrite_drafts_and_many_call_confirmation_are_gone(self) -> None:
        for retired in ("response.players_diary", "response.draft", "renderDiaryMarkdownToHtml",
                        "splitDiaryMarkdownPages", "ask.model_calls", "?confirmed=1"):
            self.assertNotIn(retired, self.source)

    def test_real_renderer_preserves_order_lines_and_escapes_in_both_book_pages(self) -> None:
        start = self.source.index("        function journalEscapeHtml(")
        end = self.source.index("        async function requestDiaryData()", start)
        quests_start = self.source.index("        function renderQuestsFromResponse(response) {")
        quests_end = self.source.index("        // --- Automatically refresh data", quests_start)
        script = (
            """
const leftPage = {innerHTML: ''}, rightPage = {innerHTML: ''};
function mockJournalPage(content, top, entryTop, entryStep) {
  return {
    scrollTop: 19,
    getBoundingClientRect: () => ({top}),
    querySelectorAll: () => {
      const count = (content.innerHTML.match(/class="diary-entry"/g) || []).length;
      return Array.from({length: count}, (_, i) => ({
        getBoundingClientRect: () => ({top: entryTop + i * entryStep})
      }));
    }
  };
}
leftPage.parentElement = mockJournalPage(leftPage, 100, 140, 40);
rightPage.parentElement = mockJournalPage(rightPage, 200, 260, 50);
let currentJournalView = 'diary';
let latestPlotResponse = null;
function escapeLegacyHtml(value) { return String(value); }
""" + self.source[start:end] + self.source[quests_start:quests_end] +
            """
const entries = Array.from({length:57}, (_, i) => ({
  heading: `Chapter ${i+1}: <Hall>, 1492 Ches 3 at 09:00:00`,
  summary: `Entry-${i}\\n\\nWhat the players typed:\\n- Aria:  <img onerror="evil()"> **yes** & 'no'`
}));
renderDiaryToPages({status:'success', entries});
console.log(JSON.stringify({
  left:leftPage.innerHTML, right:rightPage.innerHTML,
  scroll:[leftPage.parentElement.scrollTop, rightPage.parentElement.scrollTop]
}));
renderDiaryToPages({status:'success', entries:[]});
console.log(JSON.stringify({
  left:leftPage.innerHTML, right:rightPage.innerHTML,
  scroll:[leftPage.parentElement.scrollTop, rightPage.parentElement.scrollTop]
}));
renderDiaryToPages({status:'success', entries:[{heading:'Only', summary:'One page'}]});
console.log(JSON.stringify({
  left:leftPage.innerHTML, right:rightPage.innerHTML,
  scroll:[leftPage.parentElement.scrollTop, rightPage.parentElement.scrollTop]
}));
leftPage.parentElement.scrollTop = 19;
rightPage.parentElement.scrollTop = 29;
currentJournalView = 'quests';
renderQuestsFromResponse({data:{plotPoints:[]}});
console.log(JSON.stringify({
  scroll:[leftPage.parentElement.scrollTop, rightPage.parentElement.scrollTop]
}));
"""
        )
        result = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, timeout=10, check=True)
        shown, empty, one_page, quests = [json.loads(line) for line in result.stdout.splitlines()]
        joined = shown["left"] + shown["right"]
        self.assertNotIn("<img", joined)
        self.assertIn("&lt;img onerror=&quot;evil()&quot;&gt; **yes** &amp; &#39;no&#39;", joined)
        self.assertIn("\n\nWhat the players typed:\n- Aria:  ", joined)
        positions = [joined.index(f"Entry-{i}\n") for i in range(57)]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Chapter 29:", shown["left"])
        self.assertNotIn("Chapter 30:", shown["left"])
        self.assertIn("Chapter 30:", shown["right"])
        self.assertIn("Chapter 57:", shown["right"])
        self.assertEqual(shown["scroll"], [0, 1410])
        self.assertEqual((empty["left"] + empty["right"]).count("The journal is empty."), 1)
        self.assertEqual(empty["scroll"], [0, 0])
        self.assertEqual(one_page["scroll"], [40, 0])
        self.assertEqual(quests["scroll"], [0, 0])

    def test_journal_view_switch_resets_both_page_scrollers(self) -> None:
        start = self.source.index("        function setJournalView(viewName) {")
        end = self.source.index("        async function downloadStorySoFar(event)", start)
        self.assertIn("resetJournalPageScroll();", self.source[start:end])

    def test_existing_quest_flow_remains_present(self) -> None:
        self.assertIn("socket.emit('request_plot_data')", self.source)
        self.assertIn("function renderQuestsFromResponse(response)", self.source)
        self.assertIn("Current Objectives", self.source)
        self.assertIn("A Chronicle of Deeds", self.source)


if __name__ == "__main__":
    unittest.main()
