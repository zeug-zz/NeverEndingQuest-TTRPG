# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Keep N4 external-client documentation aligned with manifest and CLIs."""

from __future__ import annotations

import argparse
import ast
import json
import re
import shlex
import shutil
import subprocess
import unittest
from pathlib import Path

from scripts.n4_gate import client_bundle, collector, manifest


_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
_PROTOCOL_PATH = (
    _REPOSITORY_ROOT / "docs" / "network" / "n4-external-client-protocol.md"
)
_OWNER_SHEET_PATH = (
    _REPOSITORY_ROOT / "docs" / "network" / "n4-external-client-owner-sheet.md"
)
_FACILITATOR_QUICKSTART_PATH = (
    _REPOSITORY_ROOT / "docs" / "network" / "facilitator-quickstart.md"
)
_PLAYER_QUICKSTART_PATH = (
    _REPOSITORY_ROOT / "docs" / "network" / "player-join-reconnect.md"
)
_AGENT_ROOT = _REPOSITORY_ROOT / "web" / "frontend" / "e2e" / "n4-run" / "agent"
_LIVE_ADAPTER_REPORT_PATH = (
    _REPOSITORY_ROOT
    / "openspec"
    / "changes"
    / "v2-internet-gameplay-verification"
    / "reports"
    / "n4-live-adapters.md"
)
_PREREQUISITE_RECORDS_PATH = (
    _REPOSITORY_ROOT
    / "openspec"
    / "changes"
    / "v2-internet-gameplay-verification"
    / "reports"
    / "n4-prerequisite-records.md"
)
_DRAFT_PATH = (
    _REPOSITORY_ROOT
    / "openspec"
    / "changes"
    / "v2-internet-gameplay-verification"
    / "reports"
    / "n4-live-manifest.draft.json"
)
_TEST_MANIFEST_PATH = _REPOSITORY_ROOT / "scripts" / "test_manifest.json"
_PACKAGE_PATH = _REPOSITORY_ROOT / "web" / "frontend" / "package.json"
_RUNNER_PATH = _REPOSITORY_ROOT / "web" / "frontend" / "e2e" / "n4-gate.mjs"
_RUN_GATE_PATH = (
    _REPOSITORY_ROOT
    / "web"
    / "frontend"
    / "e2e"
    / "n4-run"
    / "run-gate.mjs"
)
_AUTHORIZATION_PATH = (
    _REPOSITORY_ROOT
    / "web"
    / "frontend"
    / "e2e"
    / "n4-run"
    / "live"
    / "authorization.mjs"
)
_PREREQUISITES_PATH = (
    _REPOSITORY_ROOT / "web" / "frontend" / "e2e" / "n4-run" / "prerequisites.mjs"
)
_N4_GATE_COMMAND = "web/frontend/e2e/n4-gate.mjs"
_PYTHON_CLI_MODULES = {
    "scripts.n4_gate.manifest": manifest._build_argument_parser,
    "scripts.n4_gate.collector": collector._build_parser,
    "scripts.n4_gate.client_bundle": client_bundle._build_parser,
}
_REASON_TABLE_HEADING = "## Closed failures and stop conditions"
_ENDPOINT_PLACEHOLDER = "https://<public-tunnel-hostname>"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _read_ascii(path: Path) -> str:
    raw = path.read_bytes()
    _require(raw.isascii(), f"{path.relative_to(_REPOSITORY_ROOT)} is not ASCII")
    return raw.decode("ascii")


def _parser_surface(parser: argparse.ArgumentParser) -> dict[str, set[str]]:
    surface: dict[str, set[str]] = {}
    subparsers = [
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    ]
    for action in subparsers:
        for command, subparser in action.choices.items():
            surface[command] = {
                option
                for sub_action in subparser._actions
                for option in sub_action.option_strings
            }
    return surface


def _python_cli_surfaces() -> dict[str, dict[str, set[str]]]:
    return {
        module: _parser_surface(parser_factory())
        for module, parser_factory in _PYTHON_CLI_MODULES.items()
    }


def _logical_command_lines(block: str) -> list[str]:
    commands: list[str] = []
    pending = ""
    for line in block.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.endswith("\\"):
            pending += stripped[:-1] + " "
        else:
            commands.append(pending + stripped)
            pending = ""
    if pending:
        commands.append(pending)
    return commands


def _document_command_blocks(text: str) -> list[str]:
    return re.findall(r"```[^\n]*\n(.*?)```", text, re.DOTALL)


def check_cli_commands(
    documents: list[str],
    python_surfaces: dict[str, dict[str, set[str]]],
    node_help: str,
) -> None:
    node_flags = set(re.findall(r"(?<![A-Za-z0-9_])--[a-z][a-z0-9-]*", node_help))
    _require(bool(node_flags), "Node N4 help did not expose any flags")
    seen_python_commands: set[tuple[str, str]] = set()
    seen_node_flags: set[str] = set()
    secret_scan_commands = {
        ("scripts.n4_gate.client_bundle", "verify"),
        ("scripts.n4_gate.client_bundle", "import"),
        ("scripts.n4_gate.collector", "verify"),
    }
    for document in documents:
        for block in _document_command_blocks(document):
            for command_line in _logical_command_lines(block):
                if any(module in command_line for module in python_surfaces):
                    try:
                        tokens = shlex.split(command_line)
                    except ValueError as error:
                        raise AssertionError("unparseable Python CLI command") from error
                    module_index = next(
                        index
                        for index, token in enumerate(tokens[:-1])
                        if token == "-m" and tokens[index + 1] in python_surfaces
                    )
                    module = tokens[module_index + 1]
                    _require(
                        module_index + 2 < len(tokens),
                        f"missing subcommand for {module}",
                    )
                    subcommand = tokens[module_index + 2]
                    surface = python_surfaces[module]
                    _require(
                        subcommand in surface,
                        f"unknown {module} subcommand: {subcommand}",
                    )
                    allowed_flags = surface[subcommand]
                    used_flags = {
                        token
                        for token in tokens[module_index + 3 :]
                        if token.startswith("--")
                    }
                    _require(
                        used_flags <= allowed_flags,
                        f"unknown {module} {subcommand} flag(s): "
                        + ", ".join(sorted(used_flags - allowed_flags)),
                    )
                    command = (module, subcommand)
                    seen_python_commands.add(command)
                    _require(
                        command not in secret_scan_commands
                        or "--secret-file" in used_flags,
                        f"documented {module} {subcommand} must pass --secret-file",
                    )
                    continue

                if _N4_GATE_COMMAND in command_line:
                    try:
                        tokens = shlex.split(command_line)
                    except ValueError as error:
                        raise AssertionError("unparseable N4 gate command") from error
                    command_index = tokens.index(_N4_GATE_COMMAND)
                    used_flags = {
                        token
                        for token in tokens[command_index + 1 :]
                        if token.startswith("-")
                    }
                    _require(
                        used_flags <= node_flags,
                        "unknown n4-gate.mjs flag(s): "
                        + ", ".join(sorted(used_flags - node_flags)),
                    )
                    seen_node_flags.update(used_flags)
    required_python_commands = {
        ("scripts.n4_gate.client_bundle", "verify"),
        ("scripts.n4_gate.client_bundle", "import"),
        ("scripts.n4_gate.client_bundle", "seal"),
        ("scripts.n4_gate.collector", "verify"),
    }
    _require(
        required_python_commands <= seen_python_commands,
        "missing required documented command(s): "
        + ", ".join(
            f"{module} {command}"
            for module, command in sorted(required_python_commands - seen_python_commands)
        ),
    )
    required_node_flags = {
        "--help",
        "--preflight",
        "--run",
        "--manifest",
        "--booking-digest",
        "--preflight-digest",
        "--evidence-dir",
        "--run-id",
        "--booking-record",
        "--n3-pass-record",
        "--cell",
        "--scenario",
        "--target-url",
    }
    _require(
        required_node_flags <= seen_node_flags,
        "missing required N4 runner flag(s): "
        + ", ".join(sorted(required_node_flags - seen_node_flags)),
    )


def check_matrix(owner_sheet: str, draft: dict[str, object]) -> None:
    matrix = draft.get("matrix")
    _require(isinstance(matrix, dict), "manifest matrix is missing")
    hosts = matrix.get("hosts")
    clients = matrix.get("clients")
    cells = matrix.get("cells")
    _require(isinstance(hosts, list), "manifest host lanes are missing")
    _require(isinstance(clients, list), "manifest client lanes are missing")
    _require(isinstance(cells, list), "manifest matrix cells are missing")
    _require(len(cells) == len(hosts) * len(clients), "matrix is not the full cross")

    matrix_rows: list[tuple[set[str], set[str], set[str]]] = []
    for line in owner_sheet.splitlines():
        if not line.startswith("|"):
            continue
        columns = [column.strip() for column in line.strip("|").split("|")]
        if len(columns) != 3:
            continue
        row_hosts = set(re.findall(r"`([^`]+)`", columns[0]))
        row_clients = set(re.findall(r"`([^`]+)`", columns[1]))
        row_scenarios = set(re.findall(r"\bS[1-8]\b", columns[2]))
        if row_hosts and row_clients:
            matrix_rows.append((row_hosts, row_clients, row_scenarios))

    for host in hosts:
        _require(f"`{host}`" in owner_sheet, f"missing host lane {host}")
    for client in clients:
        _require(f"`{client}`" in owner_sheet, f"missing client lane {client}")
    for cell in cells:
        _require(isinstance(cell, dict), "invalid manifest cell")
        host = cell.get("host")
        client = cell.get("client")
        scenarios = cell.get("scenarios")
        _require(type(host) is str and type(client) is str, "invalid cell identity")
        _require(isinstance(scenarios, list), "invalid cell scenario list")
        matching_rows = [
            scenarios
            for row_hosts, row_clients, scenarios in matrix_rows
            if host in row_hosts and client in row_clients
        ]
        _require(
            len(matching_rows) == 1,
            f"owner sheet must identify {host} / {client} exactly once",
        )
        _require(
            set(scenarios) == matching_rows[0],
            f"owner-sheet scenarios differ for {host} / {client}",
        )


def check_scenarios(owner_sheet: str, draft: dict[str, object]) -> None:
    scenarios = draft.get("scenarios")
    _require(isinstance(scenarios, list), "manifest scenarios are missing")
    rows: dict[str, set[str]] = {}
    for line in owner_sheet.splitlines():
        match = re.match(r"^\|\s*(S[1-8])\s*\|\s*([^|]+)\|", line)
        if match is None:
            continue
        scenario_id, shape_column = match.groups()
        rows[scenario_id] = set(re.findall(r"\b(?:1pc|4pc)\b", shape_column))

    for scenario in scenarios:
        _require(isinstance(scenario, dict), "invalid scenario record")
        scenario_id = scenario.get("id")
        shapes = scenario.get("party_shapes")
        _require(type(scenario_id) is str, "scenario ID is missing")
        _require(isinstance(shapes, list), f"invalid party shapes for {scenario_id}")
        _require(scenario_id in rows, f"owner sheet omits {scenario_id}")
        _require(
            set(shapes) == rows[scenario_id],
            f"party shapes differ for {scenario_id}",
        )


def check_proof_mapping(protocol: str, required_fields: set[str]) -> None:
    heading = "## D8 proof mapping"
    start = protocol.find(heading)
    _require(start >= 0, "protocol has no D8 proof mapping")
    end = protocol.find("\n## ", start + len(heading))
    section = protocol[start:] if end < 0 else protocol[start:end]
    fields = re.findall(
        r"^\|\s*[^|]+\|\s*[^|]+\|\s*`([a-z][a-z0-9_]+)`\s*\|",
        section,
        re.MULTILINE,
    )
    _require(len(fields) == len(set(fields)), "D8 field mapping is not one-to-one")
    _require(
        set(fields) == required_fields,
        "D8 mapping differs from collector proof fields",
    )


def _python_reason_codes(source: str, name: str) -> set[str]:
    match = re.search(
        rf"{re.escape(name)}\s*=\s*frozenset\(\s*\{{(.*?)\n\s*\}}\s*\)",
        source,
        re.DOTALL,
    )
    _require(match is not None, f"cannot read {name} from N4 source")
    return set(re.findall(r'"([a-z][a-z0-9_]+)"', match.group(1)))


def _javascript_reason_codes(source: str, name: str) -> set[str]:
    match = re.search(
        rf"const\s+{re.escape(name)}\s*=\s*new Set\(\[(.*?)\]\);",
        source,
        re.DOTALL,
    )
    _require(match is not None, f"cannot read {name} from N4 runner")
    return set(re.findall(r'"([a-z][a-z0-9_]+)"', match.group(1)))


def _javascript_array_reason_codes(source: str, name: str) -> set[str]:
    match = re.search(
        rf"const\s+{re.escape(name)}\s*=\s*Object\.freeze\(\s*\[(.*?)\]\s*\);",
        source,
        re.DOTALL,
    )
    _require(match is not None, f"cannot read {name} from N4 source")
    return set(re.findall(r'"([a-z][a-z0-9_]+)"', match.group(1)))


def _documented_reason_codes(protocol: str) -> set[str]:
    start = protocol.find(_REASON_TABLE_HEADING)
    _require(start >= 0, "protocol has no closed-reason table")
    return set(
        re.findall(
            r"^\|\s*`([a-z][a-z0-9_]+)`\s*\|",
            protocol[start:],
            re.MULTILINE,
        )
    )


def load_closed_reasons() -> set[str]:
    collector_source = (
        (_REPOSITORY_ROOT / "scripts" / "n4_gate" / "collector.py")
        .read_text(encoding="ascii")
    )
    client_source = (
        (_REPOSITORY_ROOT / "scripts" / "n4_gate" / "client_bundle.py")
        .read_text(encoding="ascii")
    )
    runner_source = _RUNNER_PATH.read_text(encoding="utf-8")
    contracts_source = (
        _REPOSITORY_ROOT
        / "web"
        / "frontend"
        / "e2e"
        / "n4-run"
        / "contracts.mjs"
    ).read_text(encoding="utf-8")
    return (
        set(manifest.REASON_CODES)
        | _python_reason_codes(collector_source, "_LOCAL_REASON_CODES")
        | _python_reason_codes(client_source, "_LOCAL_REASON_CODES")
        | _javascript_reason_codes(runner_source, "PYTHON_REASON_CODES")
        | _javascript_reason_codes(runner_source, "RUNNER_REASON_CODES")
        | _javascript_array_reason_codes(contracts_source, "ERROR_CODES")
    )


def check_closed_reasons(
    protocol: str,
    known_reasons: set[str],
    runner_reasons: set[str],
) -> None:
    reason_codes = _documented_reason_codes(protocol)
    _require(bool(reason_codes), "closed-reason table is empty")
    unknown = set(reason_codes) - known_reasons
    _require(not unknown, "unknown closed reason(s): " + ", ".join(sorted(unknown)))
    required_run_reasons = {
        reason
        for reason in runner_reasons
        if reason.startswith((
            "booking_",
            "n3_pass_",
            "preflight_report_",
            "finalize_",
        ))
    } | {
        "live_adapters_unavailable",
        "external_client_agent_unavailable",
        "real_port_method_unimplemented",
        "tunnel_target_mismatch",
        "duplicate_result_row",
        "duplicate_run_part",
        "bundle_already_sealed",
        "teardown_unproven",
        "scenario_assertion_failed",
        "collector_unavailable",
    }
    missing = required_run_reasons - reason_codes
    _require(
        not missing,
        "closed-reason table omits run-mode reason(s): "
        + ", ".join(sorted(missing)),
    )
    _require(
        "live_adapters_unavailable" in protocol
        and "live_adapters_unavailable" in runner_reasons,
        "production adapter refusal must match the runner",
    )
    _require(
        "n4_run_not_implemented" not in protocol
        and "n4_run_not_implemented" not in known_reasons,
        "stale run-not-implemented blocker must be removed",
    )


def check_run_mode_documentation(
    protocol: str,
    owner_sheet: str,
    runner_source: str,
    run_gate_source: str,
    authorization_source: str,
    node_help: str,
) -> None:
    for option in ("--booking-record", "--n3-pass-record"):
        _require(
            option in protocol,
            f"protocol omits run prerequisite option {option}",
        )
        _require(
            option in owner_sheet,
            f"owner sheet omits run prerequisite option {option}",
        )
        _require(
            option in runner_source and option in node_help,
            f"runner does not expose run prerequisite option {option}",
        )
    for document_name, document in (
        ("protocol", protocol),
        ("owner sheet", owner_sheet),
    ):
        _require(
            "--finalize" in document and "--finalize" in node_help,
            f"{document_name} must document the implemented --finalize mode",
        )
        normalized = " ".join(document.split())
        _require(
            "FAIL parts are assembled" in normalized
            and "BLOCKED parts" in normalized,
            f"{document_name} must distinguish FAIL and BLOCKED finalization",
        )
    _require(
        "injected S1-S8 adapter" in " ".join(protocol.split()),
        "protocol must state that --run is wired to injected S1-S8 adapters",
    )
    _require(
        "injected S1-S8 adapter" in " ".join(owner_sheet.split()),
        "owner sheet must state that --run is wired to injected S1-S8 adapters",
    )
    _require(
        "row_status" in protocol
        and all(status in protocol for status in ("RECORDED", "FAIL", "BLOCKED")),
        "protocol must document the run-mode row statuses",
    )
    _require(
        "row_status" in owner_sheet
        and all(status in owner_sheet for status in ("RECORDED", "FAIL", "BLOCKED")),
        "owner sheet must document the run-mode row statuses",
    )
    _require(
        "live_adapters_unavailable" in runner_source,
        "runner must expose the production live-adapter refusal",
    )
    _require(
        "live_adapters_unavailable" in owner_sheet,
        "owner sheet must document the production live-adapter refusal",
    )
    for document_name, document in (
        ("protocol", protocol),
        ("owner sheet", owner_sheet),
    ):
        normalized = " ".join(document.split())
        _require(
            "`createRealPorts()`" in normalized
            and "PlayerPort" in normalized
            and "ExternalClientHandoffPort" in normalized
            and "fail-closed" in normalized,
            f"{document_name} must identify the guarded R1 bridge and unavailable client ports",
        )
        _require(
            "n4-live-adapters.md" in document,
            f"{document_name} must link the live-adapter report",
        )
        _require(
            "N4_LIVE_ADAPTERS_AUTHORIZED" in document and
            "exactly equal" in document,
            f"{document_name} must document exact booking-ID authorization",
        )
    _require(
        "N4_LIVE_ADAPTERS_AUTHORIZED" in authorization_source and
        "authorization === bookingId" in authorization_source,
        "adapter authorization must compare the exact booking ID",
    )
    authorization_check = run_gate_source.find("if (!authorizeLiveRun")
    factory_call = run_gate_source.find("const result = await factory")
    _require(
        authorization_check >= 0 and
        factory_call > authorization_check,
        "booking authorization must precede adapter factory invocation",
    )


def _python_string_assignment(path: Path, name: str) -> str:
    tree = ast.parse(path.read_text(encoding="ascii"), filename=str(path))
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        else:
            continue
        if any(
            isinstance(target, ast.Name) and target.id == name
            for target in targets
        ):
            value = ast.literal_eval(statement.value)
            _require(type(value) is str, f"{name} is not a string literal")
            return value
    raise AssertionError(f"cannot read {name} from {path.name}")


def check_prerequisite_digest_parity() -> None:
    live_source_path = _REPOSITORY_ROOT / "scripts" / "n3_live_lifecycle_gate.py"
    od6_source_path = (
        _REPOSITORY_ROOT / "scripts" / "n3_linux_leg" / "runner_protocol.py"
    )
    prerequisite_source = _PREREQUISITES_PATH.read_text(encoding="ascii")

    def javascript_string(name: str) -> str:
        match = re.search(
            rf"export const {re.escape(name)}\s*=\s*\"([a-z0-9-]+)\";",
            prerequisite_source,
        )
        _require(match is not None, f"cannot read {name} from N4 verifier")
        return match.group(1)

    def javascript_digest(name: str) -> str:
        match = re.search(
            rf"export const {re.escape(name)}\s*=\s*\"([a-f0-9]{{64}})\";",
            prerequisite_source,
        )
        _require(match is not None, f"cannot read {name} from N4 verifier")
        return match.group(1)

    _require(
        javascript_string("N3_LIVE_MANIFEST_ID")
        == _python_string_assignment(live_source_path, "MANIFEST_ID"),
        "N4 N3 live-manifest ID differs from the authoritative N3 source",
    )
    _require(
        javascript_digest("N3_LIVE_MANIFEST_SHA256")
        == _python_string_assignment(live_source_path, "FROZEN_MANIFEST_SHA256"),
        "N4 N3 live-manifest digest differs from the authoritative N3 source",
    )
    _require(
        javascript_digest("OD6_PREFLIGHT_MANIFEST_SHA256")
        == _python_string_assignment(
            od6_source_path,
            "OD6_PREFLIGHT_MANIFEST_SHA256",
        ),
        "N4 OD-6 preflight-manifest digest differs from runner_protocol.py",
    )


def check_prerequisite_record_document(document: str) -> None:
    expected_fields = (
        "schema",
        "booking_id",
        "authorizing_ruling",
        "window_start_utc",
        "window_end_utc",
        "source_sha",
        "manifest_sha256",
        "od6_preflight_report_sha256",
        "approved_cells",
        "lock_token",
        "lock_holder",
        "authored_by",
        "judged_at_utc",
        "judging_ruling",
        "live_manifest_id",
        "live_manifest_sha256",
        "od6_preflight_manifest_sha256",
        "macos",
        "linux",
        "packaging_6_1",
        "overall_verdict",
        "run_id",
        "verdict_record_sha256",
        "evidence_tar_sha256",
        "install_attestation_sha256",
        "platform",
        "rows_passed",
        "rows_required",
        "macos_install_evidence_sha256",
        "linux_install_evidence_sha256",
    )
    missing = [field for field in expected_fields if f"`{field}`" not in document]
    _require(
        not missing,
        "prerequisite record document omits field(s): " + ", ".join(missing),
    )
    _require(
        "n4-prerequisite-example:booking" in document
        and "n4-prerequisite-example:n3-pass" in document,
        "prerequisite record document must mark both rejected examples",
    )


def check_safe_urls_and_secrets(documents: list[str]) -> None:
    for document in documents:
        urls = re.findall(r"https?://[^\s`]+", document, re.IGNORECASE)
        _require(
            all(url == _ENDPOINT_PLACEHOLDER for url in urls),
            "documentation contains a non-placeholder URL",
        )
        _require(
            re.search(r"https?://[^/\s:@]+:[^@/\s]+@", document, re.IGNORECASE)
            is None,
            "documentation contains URL credentials",
        )
        _require(
            re.search(
                r"(?im)^\s*(?:api[_ -]?key|password|credential|token)\s*[:=]\s*\S+",
                document,
            )
            is None,
            "documentation contains a secret-looking assignment",
        )


def check_protocol_power_shell(protocol: str, owner_sheet: str) -> None:
    blocks = re.findall(r"```powershell\n(.*?)```", protocol, re.DOTALL)
    _require(len(blocks) == 1, "protocol must have one PowerShell recipe")
    recipe = blocks[0]
    required_fragments = (
        ".ToLowerInvariant()",
        "[System.Text.UTF8Encoding]::new($false)",
        '($lines -join "`n") + "`n"',
        ".Replace('\\', '/')",
        ".Sort([System.StringComparer]::Ordinal)",
        '"$digest  $relative"',
    )
    for fragment in required_fragments:
        _require(fragment in recipe, f"PowerShell recipe omits {fragment}")
    _require(
        "PowerShell 5.1 and PowerShell 7" in protocol,
        "protocol does not state PowerShell compatibility",
    )
    _require(
        "Windows PowerShell 5.1/7" in owner_sheet
        and "#bundle-checksum-generation" in owner_sheet,
        "owner sheet must link the Windows checksum recipe",
    )
    _require(
        "not executable in the authoring" in owner_sheet,
        "authoring-sandbox limitation is not prominent",
    )


def check_protocol_unix_checksum(protocol: str, owner_sheet: str) -> None:
    blocks = re.findall(r"```sh\n(.*?)```", protocol, re.DOTALL)
    recipes = [block for block in blocks if 'sha256sum "$1"' in block]
    _require(
        len(recipes) == 1,
        "protocol must have exactly one macOS/Linux checksum recipe",
    )
    recipe = recipes[0]
    required_fragments = (
        'sha256sum "$1"',
        'shasum -a 256 "$1"',
        "LC_ALL=C sort",
        "! -path './SHA256SUMS'",
        "tolower($1)",
        "case \"$digest\" in ''|*[!0-9a-f]*)",
        '[ "${#digest}" -eq 64 ]',
        "printf '%s  %s\\n'",
    )
    for fragment in required_fragments:
        _require(fragment in recipe, f"macOS/Linux checksum recipe omits {fragment}")
    _require(
        "#bundle-checksum-generation" in owner_sheet,
        "owner sheet must link the platform checksum recipes",
    )


def check_primary_secret_file_contract(protocol: str, owner_sheet: str) -> None:
    normalized_protocol = " ".join(protocol.split())
    normalized_owner_sheet = " ".join(owner_sheet.split())
    _require(
        "format and structural checks only, not leak-checked"
        in normalized_protocol,
        "protocol must distinguish format checks from a marker leak scan",
    )
    _require(
        "format and structural checks only, not leak-checked"
        in normalized_owner_sheet,
        "owner sheet must explain that a no-secret-file dry run is not leak-checked",
    )
    _require(
        "valid operator dry-run check, never an accepted handoff"
        in normalized_protocol,
        "protocol must limit no-secret-file verification to a dry run",
    )
    _require(
        "each returned `READY_FOR_PRIMARY_REVIEW`"
        in normalized_protocol,
        "protocol must require ready results from every marker-scanned verifier",
    )

    bash_blocks = re.findall(r"```bash\n(.*?)```", protocol, re.DOTALL)
    _require(len(bash_blocks) == 1, "protocol must provide one primary Bash workflow")
    secret_workflow = bash_blocks[0]
    required_fragments = (
        "set +x",
        "umask 077",
        "$HOME/.local/share/neq-n4",
        "chmod 600",
        "read -r -s -p",
        "stat -c '%a %u'",
        "stat -f '%Lp %u'",
        "[ \"$SECRET_BYTES\" -ge 16 ]",
        "[ \"$SECRET_BYTES\" -le 512 ]",
        "trap cleanup_secret EXIT",
        "rm -f \"$SECRET_FILE\"",
        "test ! -e \"$SECRET_FILE\"",
        "unset N4_SECRET",
    )
    for fragment in required_fragments:
        _require(fragment in secret_workflow, f"primary workflow omits {fragment}")
    _require(
        "outside the repository and outside every client, evidence, or run-bundle directory"
        in normalized_protocol,
        "primary secret file must be outside repository and evidence bundles",
    )
    _require(
        "exact mode `0600`" in normalized_protocol
        and "16-512 bytes" in normalized_protocol
        and "printable ASCII 33-126" in normalized_protocol,
        "protocol must document the N3 secret-file constraints",
    )
    _require(
        "operator types the credential only into the browser login form"
        in normalized_protocol,
        "protocol must keep the operator credential entry browser-only",
    )
    _require(
        "keeps the credential out of shell history and argv"
        in normalized_protocol,
        "protocol must keep the typed credential out of shell history and arguments",
    )
    _require(
        "Never copy, log, or commit the file" in normalized_protocol,
        "protocol must prohibit copying, logging, or committing the secret file",
    )
    _require(
        "Type the credential only into the browser login form"
        in normalized_owner_sheet,
        "owner sheet must instruct the operator to enter the credential only in the browser",
    )
    _require(
        "never write it to a file, notes, screenshots, shell history, logs, or bundle"
        in normalized_owner_sheet,
        "owner sheet must prohibit writing the credential to files or evidence",
    )
    _require(
        "each ran with `--secret-file`"
        in normalized_owner_sheet,
        "owner sheet must require secret-file scans for accepted handoff",
    )


def check_test_manifest() -> None:
    document = json.loads(_TEST_MANIFEST_PATH.read_text(encoding="ascii"))
    entries = document.get("tests")
    _require(isinstance(entries, list), "test manifest entries are missing")
    path = "scripts/test_n4_gameplay_docs.py"
    matches = [entry for entry in entries if entry.get("path") == path]
    _require(len(matches) == 1, "docs-sync test must have one manifest entry")
    expected = {
        "path": path,
        "kind": "unittest",
        "tier": "core",
        "tripwire_helpers": [],
        "provider_network_markers": [],
        "browser_markers": [],
        "needs_config": False,
    }
    _require(matches[0] == expected, "docs-sync test classification is incorrect")
    paths = [entry["path"] for entry in entries]
    index = paths.index(path)
    _require(index == 0 or paths[index - 1] < path, "manifest entry is not sorted")
    _require(index + 1 == len(paths) or path < paths[index + 1], "manifest entry is not sorted")


def check_live_adapter_test_registration() -> None:
    package = json.loads(_PACKAGE_PATH.read_text(encoding="ascii"))
    scripts = package.get("scripts")
    _require(
        isinstance(scripts, dict) and
        scripts.get("test:n4-live-adapters") ==
        "node --test e2e/n4-run/live/*.node-test.mjs e2e/n4-run/run-gate.node-test.mjs",
        "package.json must register the focused N4 adapter and gate tests",
    )
    wrapper_source = (
        _REPOSITORY_ROOT / "scripts" / "test_n4_run_drivers.py"
    ).read_text(encoding="ascii")
    match = re.search(
        r"(?m)^_NODE_TEST_PATHS\s*=\s*\((.*?)\n\)",
        wrapper_source,
        re.DOTALL,
    )
    _require(match is not None, "N4 test wrapper has no Node test path list")
    registered = set(
        re.findall(r'"(web/frontend/e2e/n4-run/[^"]+\.node-test\.mjs)"', match.group(1))
    )
    live_test_root = _REPOSITORY_ROOT / "web" / "frontend" / "e2e" / "n4-run" / "live"
    expected = {
        path.relative_to(_REPOSITORY_ROOT).as_posix()
        for path in live_test_root.glob("*.node-test.mjs")
    }
    _require(expected, "no N4 live adapter Node tests were found")
    missing = expected - registered
    _require(
        not missing,
        "N4 CI wrapper omits live adapter test(s): " + ", ".join(sorted(missing)),
    )


def check_live_adapter_report(report: str) -> None:
    normalized = " ".join(report.split())
    required = (
        "`createRealPorts()`",
        "guarded",
        "`live_adapters_unavailable`",
        "HostPort",
        "OpenTunnel",
        "ClockPort",
        "PlayerPort",
        "ExternalClientHandoffPort",
        "ProviderPort",
        "`external_client_agent_unavailable`",
        "`real_port_method_unimplemented`",
        "owner decisions",
        "matrix",
        "provider route",
        "native Linux arm64",
        "N3 PASS",
    )
    for item in required:
        _require(item in normalized, f"N4 adapter report omits {item}")


def check_signed_operator_protocol(protocol: str, owner_sheet: str) -> None:
    normalized_protocol = " ".join(protocol.split())
    required = (
        "node agent-main.mjs",
        "Node.js >= 22",
        "n4-operator-step-script.v1",
        "RFC 8785",
        "detached Ed25519",
        "public-key SHA-256",
        "one-time token",
        "no-echo TTY",
        "never appear in argv",
        "tunnel_target_mismatch",
        "120 seconds",
        "An unavailable or unsafe native Windows ledger still fails closed with "
        "`windows_private_ledger_unavailable`.",
        "PowerShell ACL helper",
        "fixed-argument `execFile` call",
        "shell: false",
        "LocalApplicationData",
        "non-OneDrive",
        "--check-private-ledger",
        "WSL2 is not a native Windows substitute",
        "owner-held live Windows self-check",
        "task 7.8 security review",
        "inert by default",
        "one-shot",
        "No launcher-driven lane counts as N4 evidence",
    )
    for item in required:
        _require(item in normalized_protocol, f"operator protocol omits {item}")
    normalized = normalized_protocol
    for item in (
        "primary-signed",
        "booking",
        "run",
        "source SHA",
        "cell",
        "party shape",
        "hostname",
        "UTC validity",
        "public DNS",
        "TLS",
        "redirects",
        "proxy/TLS-override",
        "fixed player route table",
        "0700",
        "0600",
        "operator clock check",
        "drops only an accepted receipt",
        "never the action",
        "players cannot arm",
        "Provider identity",
        "real ports",
    ):
        _require(item in normalized, f"operator protocol omits {item}")
    normalized_owner = " ".join(owner_sheet.split())
    _require(
        "Node.js >= 22" in normalized_owner
        and "non-host network" in normalized_owner
        and "clock check" in normalized_owner
        and "interactive TTY" in normalized_owner
        and "no proxy environment" in normalized_owner
        and "Windows lanes remain BLOCKED" in normalized_owner
        and "approved, digest-pinned PowerShell ACL helper" in normalized_owner
        and "node agent-main.mjs --check-private-ledger" in normalized_owner
        and "--check-private-ledger" in normalized_owner
        and "native Windows Node.js" in normalized_owner
        and "WSL2 does not count as a Windows lane" in normalized_owner
        and "WSL2 is not a Windows runtime substitute" in normalized_owner
        and "owner-held live Windows self-check" in normalized_owner
        and "task 7.8" in normalized_owner,
        "owner sheet omits signed-agent preconditions or Windows self-check blocker",
    )


def check_quickstart_operator_notes(facilitator: str, player: str) -> None:
    for name, text, audience in (
        ("facilitator", facilitator, "facilitator"),
        ("player", player, "player"),
    ):
        _require(
            "N4 internet verification is operator-run" in text
            and f"ordinary {audience}" in text
            and "n4-external-client-protocol.md#signed-operator-agent" in text,
            f"{name} quickstart omits the operator-run N4 note",
        )


def check_agent_source_contract() -> None:
    schema_source = (_AGENT_ROOT / "step-script-schema.mjs").read_text(encoding="utf-8")
    main_source = (_AGENT_ROOT / "agent-main.mjs").read_text(encoding="utf-8")
    runner_source = (_AGENT_ROOT / "step-runner.mjs").read_text(encoding="utf-8")
    integrity_source = (_AGENT_ROOT / "agent-integrity.mjs").read_text(encoding="utf-8")
    _require(
        'STEP_SCRIPT_SCHEMA_ID = "n4-operator-step-script.v1"' in schema_source,
        "documented operator script schema differs from agent constant",
    )
    _require("Number(match[1]) < 22" in main_source, "agent Node minimum changed")
    _require(
        "MAX_START_WAIT_MS = 120_000" in runner_source,
        "documented S4 wait differs from runner maximum",
    )
    _require(
        "APPROVED_AGENT_FILE_DIGESTS" in integrity_source,
        "launcher integrity digest registry is missing",
    )
    host_source = "\n".join(
        path.read_text(encoding="ascii")
        for path in (_REPOSITORY_ROOT / "web" / "extensions" / "n4_host_controls").glob("*.py")
    )
    _require(
        "consume_armed_ack_cut" in host_source
        and "cut_armed" in host_source
        and "accepted" in host_source,
        "R2 accepted-only acknowledgement cut contract changed",
    )


class N4GameplayDocsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        node = shutil.which("node")
        if node is None:
            raise AssertionError("node is required for the N4 docs-sync test")
        result = subprocess.run(
            [node, str(_RUNNER_PATH.relative_to(_REPOSITORY_ROOT)), "--help"],
            cwd=_REPOSITORY_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError("n4-gate.mjs --help failed")
        cls.node_help = result.stdout + result.stderr
        cls.protocol = _read_ascii(_PROTOCOL_PATH)
        cls.owner_sheet = _read_ascii(_OWNER_SHEET_PATH)
        cls.facilitator_quickstart = _read_ascii(_FACILITATOR_QUICKSTART_PATH)
        cls.player_quickstart = _read_ascii(_PLAYER_QUICKSTART_PATH)
        cls.live_adapter_report = _read_ascii(_LIVE_ADAPTER_REPORT_PATH)
        cls.prerequisite_records = _read_ascii(_PREREQUISITE_RECORDS_PATH)
        cls.documents = [
            cls.protocol,
            cls.owner_sheet,
            cls.live_adapter_report,
            cls.prerequisite_records,
        ]
        cls.runner_source = _RUNNER_PATH.read_text(encoding="utf-8")
        cls.run_gate_source = _RUN_GATE_PATH.read_text(encoding="utf-8")
        cls.authorization_source = _AUTHORIZATION_PATH.read_text(
            encoding="utf-8"
        )
        cls.draft = json.loads(_read_ascii(_DRAFT_PATH))
        cls.python_surfaces = _python_cli_surfaces()
        cls.closed_reasons = load_closed_reasons()
        cls.runner_reasons = _javascript_reason_codes(
            cls.runner_source,
            "RUNNER_REASON_CODES",
        )

    def test_matrix_lanes_and_every_manifest_cell_match_owner_sheet(self) -> None:
        check_matrix(self.owner_sheet, self.draft)

    def test_scenario_ids_and_party_shapes_match_manifest(self) -> None:
        check_scenarios(self.owner_sheet, self.draft)

    def test_every_external_proof_field_has_one_d8_mapping(self) -> None:
        check_proof_mapping(
            self.protocol,
            set(collector._REQUIRED_PROOF_FIELDS),
        )

    def test_command_block_flags_and_subcommands_exist(self) -> None:
        check_cli_commands(
            self.documents,
            self.python_surfaces,
            self.node_help,
        )

    def test_closed_reasons_and_run_mode_match_code(self) -> None:
        check_closed_reasons(
            self.protocol,
            self.closed_reasons,
            self.runner_reasons,
        )
        check_run_mode_documentation(
            self.protocol,
            self.owner_sheet,
            self.runner_source,
            self.run_gate_source,
            self.authorization_source,
            self.node_help,
        )
        for document in self.documents:
            self.assertNotIn("n4_run_not_implemented", document)

    def test_prerequisite_record_schema_and_frozen_digest_sources_match(self) -> None:
        check_prerequisite_record_document(self.prerequisite_records)
        check_prerequisite_digest_parity()

    def test_primary_marker_scan_commands_and_operator_boundary(self) -> None:
        check_primary_secret_file_contract(self.protocol, self.owner_sheet)
        self.assertIn(
            "--secret-file",
            self.python_surfaces["scripts.n4_gate.client_bundle"]["verify"],
        )
        self.assertIn(
            "--secret-file",
            self.python_surfaces["scripts.n4_gate.client_bundle"]["import"],
        )
        self.assertIn(
            "--secret-file",
            self.python_surfaces["scripts.n4_gate.collector"]["verify"],
        )

    def test_windows_checksum_recipe_is_strict_and_cross_version(self) -> None:
        check_protocol_power_shell(self.protocol, self.owner_sheet)

    def test_macos_linux_checksum_recipe_is_canonical(self) -> None:
        check_protocol_unix_checksum(self.protocol, self.owner_sheet)

    def test_docs_have_no_raw_url_or_secret_material(self) -> None:
        check_safe_urls_and_secrets(self.documents)

    def test_signed_operator_agent_protocol_matches_implementation(self) -> None:
        check_signed_operator_protocol(self.protocol, self.owner_sheet)
        check_agent_source_contract()

    def test_quickstarts_distinguish_operator_verification_from_ordinary_play(self) -> None:
        check_quickstart_operator_notes(
            self.facilitator_quickstart,
            self.player_quickstart,
        )

    def test_owner_sheet_size_and_ascii(self) -> None:
        self.assertLessEqual(len(self.owner_sheet.splitlines()), 150)
        for path in (_PROTOCOL_PATH, _OWNER_SHEET_PATH, Path(__file__)):
            self.assertTrue(path.read_bytes().isascii(), str(path))

    def test_docs_mention_registered_docs_sync_test(self) -> None:
        combined = "\n".join(self.documents)
        self.assertIn("scripts/test_n4_gameplay_docs.py", combined)
        self.assertIn("scripts/test_manifest.json", combined)
        check_test_manifest()

    def test_live_adapter_node_tests_are_registered(self) -> None:
        check_live_adapter_test_registration()
        check_live_adapter_report(self.live_adapter_report)

    def test_mutated_docs_are_rejected_by_the_same_checkers(self) -> None:
        stale_flag = self.protocol.replace("--manifest", "--stale-flag", 1)
        with self.assertRaises(AssertionError):
            check_cli_commands(
                [stale_flag, self.owner_sheet],
                self.python_surfaces,
                self.node_help,
            )

        missing_lane = self.owner_sheet.replace("windows-chrome", "windows-chrm", 1)
        with self.assertRaises(AssertionError):
            check_matrix(missing_lane, self.draft)

        wrong_reason = self.protocol.replace(
            "client_sums_invalid", "client_sums_unsupported", 1
        )
        with self.assertRaises(AssertionError):
            check_closed_reasons(
                wrong_reason,
                self.closed_reasons,
                self.runner_reasons,
            )

        without_umask = self.protocol.replace("umask 077", "umask 027", 1)
        with self.assertRaises(AssertionError):
            check_primary_secret_file_contract(without_umask, self.owner_sheet)

        without_leak_scan_notice = self.protocol.replace(
            "format and structural checks only, not leak-checked",
            "format and structural checks only",
        )
        without_owner_leak_scan_notice = self.owner_sheet.replace(
            "format and structural checks only, not leak-checked",
            "format and structural checks only",
        )
        with self.assertRaises(AssertionError):
            check_primary_secret_file_contract(
                without_leak_scan_notice,
                without_owner_leak_scan_notice,
            )

        without_secret_flag = self.protocol.replace(
            ' --secret-file "$SECRET_FILE"',
            "",
            1,
        )
        with self.assertRaises(AssertionError):
            check_cli_commands(
                [without_secret_flag, self.owner_sheet],
                self.python_surfaces,
                self.node_help,
            )

        without_agent_command = self.protocol.replace("node agent-main.mjs", "node agent-cli.mjs")
        with self.assertRaises(AssertionError):
            check_signed_operator_protocol(without_agent_command, self.owner_sheet)

        without_windows_blocker = self.protocol.replace(
            "An unavailable or unsafe native\n"
            "Windows ledger still fails closed with "
            "`windows_private_ledger_unavailable`.",
            "Native Windows ACL helper is approved.",
        )
        with self.assertRaises(AssertionError):
            check_signed_operator_protocol(without_windows_blocker, self.owner_sheet)

        without_windows_self_check = self.protocol.replace(
            "--check-private-ledger",
            "--check-ledger",
        )
        with self.assertRaises(AssertionError):
            check_signed_operator_protocol(without_windows_self_check, self.owner_sheet)

        without_browser_boundary = self.protocol.replace(
            "No launcher-driven",
            "Launcher-driven",
        )
        with self.assertRaises(AssertionError):
            check_signed_operator_protocol(without_browser_boundary, self.owner_sheet)


if __name__ == "__main__":
    unittest.main()
