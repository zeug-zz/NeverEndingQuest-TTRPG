# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root
# This software is subject to the terms of the Fair Source License.

"""Provider-free documentation contracts for optional network sharing."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path


_ROOT = Path(__file__).resolve().parents[1]
_GUIDES = (
    "docs/network/facilitator-quickstart.md",
    "docs/network/player-join-reconnect.md",
    "docs/network/supported-platforms.md",
    "docs/network/network-privacy.md",
    "docs/network/failure-recovery.md",
    "docs/network/private-issue-reporting.md",
)
_INSTALLERS = (
    "install_neverendingquest_macos.sh",
    "install_neverendingquest_linux.sh",
)
_COMPANION_MANIFEST = "packaging/opentunnel-v0.6.2.manifest.json"
_PLAYER_MANIFEST = "packaging/player-assets.manifest.json"
_INSTALLER_HELPER = "scripts/network_packaging/network_sharing_installer.py"
_TEST_MANIFEST = "scripts/test_manifest.json"
_OWNER_SHEET = (
    "openspec/changes/v2-opentunnel-sharing-lifecycle/reports/"
    "n3-linux-owner-sheet.md"
)
_LIVE_PROCEDURE = (
    "openspec/changes/v2-opentunnel-sharing-lifecycle/reports/"
    "n3-live-gate-procedure.md"
)
_LIVE_DIGEST = "482004485924c8265a62a3e73bb30b90eb5cc87ce49e29b5cb0332f97bcc29d9"
_OD6_DIGEST = "d3ae796ac24b6a1e52756b50481a67364a028ded18782fe66da29f6fa0fe5648"
_TEST_PATH = "scripts/test_network_operational_docs.py"

_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?im)^\s*(?:password|credential|api[_ -]?key|token)\s*[:=]\s*\S+"
)
_REPORT_SECRET_REQUEST_RE = re.compile(
    r"\b(?:send|share|post|paste|include|attach|forward|provide)\s+"
    r"(?:(?:your|their|the player's|a player's|the|a)\s+)?"
    r"(?:player\s+)?(?:passwords?|credentials?|tokens?|invitation\s+urls?|tunnel\s+urls?)"
    r"\s+(?:in|into|to|with)\s+(?:a\s+)?(?:public\s+)?"
    r"(?:issue|ticket|support request|support|report|forum)\b",
    re.IGNORECASE,
)
_PLAYER_DISCLOSURE_REQUEST_RE = re.compile(
    r"\b(?:ask|tell|request)\s+(?:(?:the|a)\s+)?players?\s+to\s+"
    r"(?:disclose|send|share|post|paste|include|attach)\s+"
    r"(?:(?:their|the|a)\s+)?"
    r"(?:passwords?|credentials?|tokens?|invitation\s+urls?|tunnel\s+urls?)\b",
    re.IGNORECASE,
)


def _read_ascii(relative_path: str) -> str:
    raw = (_ROOT / relative_path).read_bytes()
    if not raw.isascii():
        raise AssertionError(f"{relative_path} is not ASCII")
    return raw.decode("ascii")


def _has_unsafe_report_request(text: str) -> bool:
    for pattern in (_REPORT_SECRET_REQUEST_RE, _PLAYER_DISCLOSURE_REQUEST_RE):
        for match in pattern.finditer(text):
            start = max(0, match.start() - 80)
            prefix = text[start : match.start()]
            clause_start = max(
                prefix.rfind("."),
                prefix.rfind("!"),
                prefix.rfind("?"),
                prefix.rfind(";"),
                prefix.rfind("\n"),
            )
            clause = prefix[clause_start + 1 :]
            if re.search(r"\b(?:do not|don't|never|avoid)\b", clause, re.IGNORECASE):
                continue
            return True
    return False


def _heading_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    for heading in re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", text):
        slug = re.sub(r"[^\w -]", "", heading.lower()).strip()
        anchors.add(re.sub(r"\s+", "-", slug))
    return anchors


class NetworkOperationalDocsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.guides = {path: _read_ascii(path) for path in _GUIDES}
        cls.combined = "\n".join(cls.guides.values())

    def test_all_guides_exist_and_cover_their_audience(self) -> None:
        self.assertEqual(set(self.guides), set(_GUIDES))
        required_content = {
            _GUIDES[0]: ("default-off", "--install-network-sharing", "local play"),
            _GUIDES[1]: ("login", "reconnect", "uncertain"),
            _GUIDES[2]: ("darwin-arm64", "linux-arm64", "unsupported"),
            _GUIDES[3]: ("credential", "invitation URL", "end-to-end"),
            _GUIDES[4]: ("player_bundle_unavailable", "local play", "uncertain"),
            _GUIDES[5]: ("private issue", "security policy", "Never ask a player"),
        }
        for path, phrases in required_content.items():
            with self.subTest(path=path):
                text = self.guides[path]
                for phrase in phrases:
                    self.assertIn(phrase.lower(), text.lower())

    def test_guides_do_not_expose_urls_or_request_secret_disclosure(self) -> None:
        for path, text in self.guides.items():
            with self.subTest(path=path):
                self.assertNotRegex(text, r"(?i)https?://")
                self.assertIsNone(_SECRET_ASSIGNMENT_RE.search(text))
                self.assertFalse(_has_unsafe_report_request(text))

        self.assertTrue(
            _has_unsafe_report_request(
                "Please paste your invitation URL into a public issue."
            )
        )
        self.assertFalse(
            _has_unsafe_report_request(
                "Do not paste your invitation URL into a public issue."
            )
        )
        self.assertTrue(
            _has_unsafe_report_request(
                "Ask players to disclose their credentials."
            )
        )
        self.assertFalse(
            _has_unsafe_report_request(
                "Never ask players to disclose their credentials."
            )
        )

    def test_markdown_links_are_relative_and_resolve(self) -> None:
        for relative_path, text in self.guides.items():
            source = _ROOT / relative_path
            for raw_target in _LINK_RE.findall(text):
                target = raw_target.strip().split(maxsplit=1)[0].strip("<>")
                self.assertNotIn("://", target)
                self.assertFalse(target.startswith("/"))
                path_part, separator, anchor = target.partition("#")
                target_path = (source.parent / path_part).resolve() if path_part else source
                try:
                    target_path.relative_to(_ROOT)
                except ValueError as error:
                    raise AssertionError(f"link escapes repository: {target}") from error
                self.assertTrue(
                    target_path.is_file(),
                    f"broken link: {relative_path}: {target}",
                )
                if separator and anchor:
                    self.assertIn(
                        anchor,
                        _heading_anchors(
                            _read_ascii(target_path.relative_to(_ROOT).as_posix())
                        ),
                        f"broken anchor: {relative_path}: {target}",
                    )

    def test_installer_flags_match_the_default_off_scripts(self) -> None:
        self.assertIn("--install-network-sharing", self.combined)
        self.assertIn("default-off", self.combined)
        for path in _INSTALLERS:
            source = _read_ascii(path)
            with self.subTest(path=path):
                self.assertIn("INSTALL_NETWORK_SHARING=0", source)
                self.assertIn("--install-network-sharing", source)
                self.assertIn("INSTALL_NETWORK_SHARING=1", source)
                self.assertIn("Unknown or unexpected installer argument", source)

    def test_host_matrix_matches_the_pinned_companion_manifest(self) -> None:
        manifest = json.loads(_read_ascii(_COMPANION_MANIFEST))
        pairs = {
            f"{item['os']}-{item['arch']}" for item in manifest["platforms"]
        }
        self.assertEqual(pairs, {"darwin-arm64", "linux-arm64"})
        self.assertEqual(len(manifest["platforms"]), 2)
        supported = " ".join(self.guides[_GUIDES[2]].lower().split())
        self.assertIn("macos arm64", supported)
        self.assertIn("linux arm64", supported)
        self.assertIn("windows hosting", supported)
        self.assertIn("unsupported", supported)
        self.assertIn("direct lan fallback", supported)

    def test_browser_claims_remain_pending_and_unverified(self) -> None:
        protocol_path = "docs/network/n4-external-client-protocol.md"
        protocol = _read_ascii(protocol_path)
        supported = " ".join(self.guides[_GUIDES[2]].lower().split())
        self.assertIn("approval still required", protocol)
        self.assertIn("pending owner approval", protocol.lower())
        self.assertIn("pending approval or unverified", supported)
        self.assertIn("windows chrome or edge", supported)
        self.assertIn(
            "these guides do not claim browser/version certification",
            supported,
        )

    def test_empty_player_registry_is_documented_as_fail_closed(self) -> None:
        registry = json.loads(_read_ascii(_PLAYER_MANIFEST))
        self.assertEqual(registry, {"versions": {}})
        installer = _read_ascii(_INSTALLER_HELPER)
        self.assertIn("player_bundle_unavailable", installer)
        self.assertIn("player_bundle_unavailable", self.combined)
        self.assertIn("v0.1.0", self.combined)

    def test_n3_reports_include_packaging_6_1_without_changing_frozen_digests(self) -> None:
        owner_sheet = _read_ascii(_OWNER_SHEET)
        procedure = _read_ascii(_LIVE_PROCEDURE)
        self.assertLessEqual(len(owner_sheet.splitlines()), 140)
        self.assertIn("Packaging 6.1", owner_sheet)
        self.assertIn("--install-network-sharing", owner_sheet)
        self.assertIn("scripts/n3_linux_leg/run_n3_linux_leg.sh", owner_sheet)
        self.assertIn("BLOCKED/FAIL", owner_sheet)
        self.assertIn("No separate 6.2 booking", owner_sheet)
        self.assertIn("Packaging task 6.1", procedure)
        self.assertIn("--install-network-sharing", procedure)
        self.assertIn("scripts/n3_linux_leg/run_n3_linux_leg.sh", procedure)
        self.assertIn("Do not book", procedure)
        self.assertIn("ONE booked/owner session", procedure)
        self.assertIn("bash install_neverendingquest_macos.sh", procedure)
        self.assertIn("--install-network-sharing --app-dir=", procedure)
        self.assertIn(
            "disposable HOME and app directory under\n`tmp/` in this checkout",
            procedure,
        )
        self.assertIn("never the real HOME, `/Applications`, or the installed", procedure)
        self.assertIn("App directory override:", procedure)
        self.assertIn(
            "An owner-supplied separate macOS user or host needs no app",
            procedure,
        )
        for text in (owner_sheet, procedure):
            self.assertNotIn("separately book", text)
            self.assertNotIn("book lifecycle task 6.2", text)
        self.assertIn(_LIVE_DIGEST, procedure)
        self.assertIn(_OD6_DIGEST, procedure)
        self.assertIn("Two-run N3 judgement checklist", procedure)

    def test_docs_sync_test_is_registered_once_in_sorted_manifest(self) -> None:
        manifest = json.loads(_read_ascii(_TEST_MANIFEST))
        entries = manifest["tests"]
        matches = [entry for entry in entries if entry.get("path") == _TEST_PATH]
        self.assertEqual(len(matches), 1)
        self.assertEqual(
            matches[0],
            {
                "path": _TEST_PATH,
                "kind": "unittest",
                "tier": "core",
                "tripwire_helpers": [],
                "provider_network_markers": [],
                "browser_markers": [],
                "needs_config": False,
            },
        )
        paths = [entry["path"] for entry in entries]
        index = paths.index(_TEST_PATH)
        self.assertTrue(index == 0 or paths[index - 1] < _TEST_PATH)
        self.assertTrue(index + 1 == len(paths) or _TEST_PATH < paths[index + 1])


if __name__ == "__main__":
    unittest.main()
