# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root.
#
# Architecture:
# - Seed and verify disposable G1 corpus inputs under project-local tmp/.
# - Measure only checksum-verified Firelight builds after the sampling method is frozen.
# - Replay only hash-verified FR-12 inventory/resource deltas in disposable copies.
# - Produce a write-once, evidence-backed G0 gap matrix from verified offline probes.

"""Prepare and verify the offline Firelight G1 corpus.

This tool is provider-free. Corpus preparation reads the approved FR-12
captures and the authored Capture Arena module, but writes only below
``tmp/firelight-g1-offline-spike/``. The smoke path executes a local build
only after rechecking its published SHA256SUMS entry and runs with the corpus
directory as its working directory. Measurement requires a write-once,
checksum-pinned sampling method in the corpus manifest before execution.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterator, List, Mapping, Sequence, Tuple


PROJECT_ROOT = Path(__file__).resolve().parent.parent
SPIKE_ROOT = PROJECT_ROOT / "tmp" / "firelight-g1-offline-spike"
FIRELIGHT_SOURCE_ROOT = PROJECT_ROOT / "tmp" / "firelight-src"
CAPTURE_ARENA_SOURCE = PROJECT_ROOT / "modules" / "Capture_Arena"
BASELINE_SOURCE_ROOT = PROJECT_ROOT / "tmp" / "baseline-inputs"

FIRELIGHT_COMMIT = "e807382cac6d8686a664b5a53f4621ea4b9865ff"
RELEASE_SHA256SUMS_SHA256 = (
    "45ed9a2d94fb49074b0d45f1e5ef1de6c146a81650ab1ce3f8619c15174f0e52"
)
STRESS_ITEM_COUNT = 10000
FIXTURE_ROUTE_TICKS = 300
SEED_GATE = "g4"
SEED_SCENARIO = "narrator-dialogue-travel"
SEED_PROFILE_ID = "%s/%s" % (SEED_GATE, SEED_SCENARIO)
CAPTURE_MODULE_ID = "capture_arena"
BASELINE_IDS = {
    1: "fr12-narr-p1-06",
    4: "fr12-narr-p4-06",
}
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_ROUTE_TICKS_PATTERN = re.compile(r"\bticks ([0-9]+)(?: both)?;")
_MAX_RESOURCE_VALUE = (2 ** 63) - 1
_NO_REPLAYABLE_CHANGES = "NO REPLAYABLE CHANGES - recorded, not invented"
_LATENCY_BUDGET_MS_P50_P95 = {
    "projection": [20, 60],
    "process_call": [50, 150],
    "writeback_document": [15, 40],
    "total": [100, 250],
    "max_engine_calls_per_player_turn_outside_combat": 2,
    "retrospective_relaxation": "PROHIBITED",
}
_UNFROZEN_SAMPLING_METHOD = {
    "status": "NOT_FIXED_BY_RULING",
    "sample_count": None,
    "warmup_count": None,
    "frozen": False,
}
_G0_GAP_IDS = (
    "calendar_28_vs_30",
    "coin_double_count",
    "missing_rest_scheduler",
    "route_durations",
    "derived_vs_stored_totals",
    "duplicate_effects",
    "receiptless_retries",
)
_G0_GAP_DISPOSITIONS = frozenset(("answered", "unresolved", "blocked"))
_G0_PROBE_STATUSES = frozenset(("passed", "failed", "blocked"))

try:
    from utils.file_operations import atomic_writer
    from scripts import seed_combat_capture
except ImportError:
    # Direct script execution makes the repository root explicit in sys.path.
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from utils.file_operations import atomic_writer
    from scripts import seed_combat_capture


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _contained_path(path: Path, root: Path, *, allow_root: bool = False) -> Path:
    """Resolve a path below root, rejecting traversal and symlink components."""
    root_absolute = Path(os.path.abspath(root))
    path_absolute = Path(os.path.abspath(path))
    try:
        relative = path_absolute.relative_to(root_absolute)
    except ValueError as exc:
        raise ValueError("path is outside its approved root: %s" % path) from exc
    if not allow_root and not relative.parts:
        raise ValueError("path must be below its approved root: %s" % path)

    current = Path(root_absolute.anchor)
    for part in root_absolute.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise ValueError("refusing symlinked root component: %s" % current)

    current = root_absolute
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("refusing symlinked path: %s" % current)

    resolved_root = root_absolute.resolve()
    resolved = path_absolute.resolve(strict=False)
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError("resolved path is outside its approved root: %s" % path) from exc
    if not allow_root and resolved == resolved_root:
        raise ValueError("path must be below its approved root: %s" % path)
    return resolved


def _run_directory(value: str | Path) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    return _contained_path(candidate, SPIKE_ROOT)


def _manifest_path(root: Path, value: Any) -> Path:
    if not isinstance(value, str) or not value:
        raise ValueError("manifest artifact path must be a non-empty string")
    relative = PurePosixPath(value)
    if relative.is_absolute() or any(part in ("", ".", "..") for part in relative.parts):
        raise ValueError("manifest path must be a safe run-relative path: %s" % value)
    if "\\" in value:
        raise ValueError("manifest paths must use forward slashes: %s" % value)
    return _contained_path(root.joinpath(*relative.parts), root)


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok = atomic_writer.write_json(
        str(path),
        payload,
        create_backup=False,
        acquire_lock=False,
        json_kwargs={"ensure_ascii": True, "indent": 2, "sort_keys": True},
    )
    if not ok or not path.is_file():
        raise OSError("failed to atomically write JSON artifact: %s" % path)


def _json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _write_json_once(path: Path, payload: Any) -> None:
    """Atomically create a JSON file without replacing an existing path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        raise FileExistsError("refusing to overwrite existing artifact: %s" % path)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".%s-" % path.name, suffix=".tmp", dir=str(path.parent)
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(_json_bytes(payload))
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(str(temporary_path), str(path))
        except FileExistsError as exc:
            raise FileExistsError(
                "refusing to overwrite existing artifact: %s" % path
            ) from exc
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".%s-" % path.name, suffix=".tmp", dir=str(path.parent)
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary_path), str(path))
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _tree_sha256(root: Path, *, exclude_paths: Sequence[str] = ()) -> str:
    """Hash a directory deterministically from relative names and file bytes."""
    excluded = frozenset(exclude_paths)
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("source tree contains a symlink: %s" % path)
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("source tree contains a non-regular file: %s" % path)
        relative = path.relative_to(root).as_posix()
        if relative in excluded:
            continue
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(bytes.fromhex(_sha256(path)))
        digest.update(b"\n")
    return digest.hexdigest()


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("cannot read JSON input: %s" % path) from exc
    if not isinstance(payload, dict):
        raise ValueError("expected a JSON object: %s" % path)
    return payload


def _verify_source_baseline(source_id: str, party_size: int, destination: Path) -> Dict[str, Any]:
    source_root = _contained_path(BASELINE_SOURCE_ROOT / source_id, BASELINE_SOURCE_ROOT)
    if not source_root.is_dir():
        raise ValueError("approved FR-12 baseline is unavailable: %s" % source_id)
    manifest_path = source_root / "manifest.json"
    source_manifest = _read_json(manifest_path)
    source_hashes = source_manifest.get("artifact_sha256")
    if not isinstance(source_hashes, dict) or not source_hashes:
        raise ValueError("FR-12 baseline manifest has no artifact hashes: %s" % source_id)

    listed_paths = set()
    for relative_name, expected_hash in source_hashes.items():
        source_path = _manifest_path(source_root, relative_name)
        if not isinstance(expected_hash, str) or not _SHA256_PATTERN.fullmatch(expected_hash):
            raise ValueError("invalid FR-12 artifact checksum: %s" % relative_name)
        if not source_path.is_file() or _sha256(source_path) != expected_hash:
            raise ValueError("FR-12 baseline checksum mismatch: %s/%s" % (
                source_id, relative_name
            ))
        listed_paths.add(relative_name)

    actual_paths = {
        path.relative_to(source_root).as_posix()
        for path in source_root.rglob("*")
        if path.is_file() and path.name != "manifest.json"
    }
    if actual_paths != listed_paths:
        raise ValueError("FR-12 baseline manifest file set does not match: %s" % source_id)

    destination.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(manifest_path, destination / "manifest.json")
    for relative_name in sorted(listed_paths):
        source_path = _manifest_path(source_root, relative_name)
        destination_path = destination.joinpath(*PurePosixPath(relative_name).parts)
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, destination_path)
        if _sha256(destination_path) != source_hashes[relative_name]:
            raise ValueError("copied FR-12 artifact checksum mismatch: %s" % relative_name)

    source_manifest_copy = _read_json(destination / "manifest.json")
    if source_manifest_copy.get("artifact_sha256") != source_hashes:
        raise ValueError("copied FR-12 manifest changed during corpus preparation")
    return {
        "party_size": party_size,
        "source_id": source_id,
        "manifest_sha256": _sha256(destination / "manifest.json"),
        "artifact_count": len(listed_paths),
        "artifact_sha256": dict(sorted(source_hashes.items())),
    }


def _hydrate_capture_area_copy(module_dir: Path) -> Dict[str, str] | None:
    """Copy the canonical live area into this disposable module copy if absent."""
    areas_dir = _contained_path(module_dir / "areas", module_dir)
    live_path = _contained_path(areas_dir / "CTR001.json", module_dir)
    backup_path = _contained_path(areas_dir / "CTR001_BU.json", module_dir)
    if live_path.exists():
        if not live_path.is_file():
            raise ValueError("Capture Arena live area path is not a file")
        return None
    if not backup_path.is_file():
        return None

    backup_sha256 = _sha256(backup_path)
    shutil.copyfile(backup_path, live_path)
    live_sha256 = _sha256(live_path)
    if live_sha256 != backup_sha256:
        raise ValueError("hydrated Capture Arena live area checksum mismatch")
    return {
        "backup_sha256": backup_sha256,
        "live_sha256": live_sha256,
    }


def _capture_reference(module_dir: Path) -> Dict[str, str]:
    area_files = sorted(
        path for path in (module_dir / "areas").glob("*.json")
        if path.is_file() and not path.name.endswith("_BU.json")
    )
    if len(area_files) != 1:
        raise ValueError("Capture Arena fixture must have exactly one live area file")
    area = _read_json(area_files[0])
    area_id = area.get("areaId")
    locations = area.get("locations")
    if not isinstance(area_id, str) or not isinstance(locations, list):
        raise ValueError("Capture Arena area file is missing its authored identifiers")

    map_path = module_dir / ("map_%s.json" % area_id)
    map_payload = _read_json(map_path)
    start_id = map_payload.get("startRoom")
    rooms = map_payload.get("rooms")
    if not isinstance(start_id, str) or not isinstance(rooms, list):
        raise ValueError("Capture Arena map is missing its start room")
    start_room = next(
        (room for room in rooms if isinstance(room, dict) and room.get("id") == start_id),
        None,
    )
    start_location = next(
        (
            location for location in locations
            if isinstance(location, dict) and location.get("locationId") == start_id
        ),
        None,
    )
    if start_room is None or start_location is None:
        raise ValueError("Capture Arena start room does not match its area location")
    return {
        "module": seed_combat_capture.MODULE_DIR_NAME,
        "area_id": area_id,
        "area_name": str(area.get("areaName") or ""),
        "start_location_id": start_id,
        "start_location_name": str(start_location.get("name") or ""),
        "module_id": CAPTURE_MODULE_ID,
    }


def _q(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def _positive_count(value: Any, label: str, *, allow_zero: bool = False) -> int:
    minimum = 0 if allow_zero else 1
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError("%s must be an integer >= %d" % (label, minimum))
    return value


def _party_world_source(
    party_dir: Path, reference: Mapping[str, str], party_names: Sequence[str]
) -> Tuple[str, int]:
    tracker = _read_json(party_dir / "party_tracker.json")
    world_conditions = tracker.get("worldConditions")
    if not isinstance(world_conditions, dict):
        raise ValueError("seeded party tracker is missing worldConditions")
    starting_location = str(reference["start_location_id"])
    module_dir = party_dir / "modules" / "Capture_Arena"
    area = _read_json(
        module_dir / "areas" / ("%s.json" % reference["area_id"])
    )
    map_payload = _read_json(module_dir / ("map_%s.json" % reference["area_id"]))
    locations = area.get("locations")
    rooms = map_payload.get("rooms")
    if not isinstance(locations, list) or not isinstance(rooms, list):
        raise ValueError("Capture Arena fixture map is malformed")

    location_ids = {
        str(location.get("locationId")): str(location.get("name") or location.get("locationId"))
        for location in locations
        if isinstance(location, dict) and location.get("locationId")
    }
    if not location_ids:
        raise ValueError("Capture Arena fixture has no locations")

    lines = [
        "rules { transfer unequips; wear any; }",
        'clock "second" at 32400;',
    ]
    for location_id, location_name in sorted(location_ids.items()):
        place_id = "loc:%s/%s" % (CAPTURE_MODULE_ID, location_id)
        lines.append("location %s named %s;" % (_q(place_id), _q(location_name)))

    character_ids = []
    item_count = 0
    for party_name in party_names:
        character_file = party_dir / "characters" / (
            party_name.lower().replace(" ", "_") + ".json"
        )
        character = _read_json(character_file)
        character_id = "char:%s/%s" % (
            CAPTURE_MODULE_ID, party_name.lower().replace(" ", "_")
        )
        character_ids.append(character_id)
        current_hp = _positive_count(character.get("hitPoints"), "%s hitPoints" % party_name,
                                     allow_zero=True)
        max_hp = _positive_count(character.get("maxHitPoints"), "%s maxHitPoints" % party_name)
        armor_class = _positive_count(character.get("armorClass"), "%s armorClass" % party_name,
                                      allow_zero=True)
        if current_hp > max_hp:
            raise ValueError("seeded current HP exceeds maximum HP for %s" % party_name)
        lines.extend([
            "character %s named %s at %s {" % (
                _q(character_id),
                _q(party_name),
                _q("loc:%s/%s" % (CAPTURE_MODULE_ID, starting_location)),
            ),
            '  stat "defense" = %d;' % armor_class,
            '  resource "hp" = %d min 0 max %d;' % (current_hp, max_hp),
            "}",
        ])

        item_index = 0
        for collection_name in ("equipment", "ammunition"):
            records = character.get(collection_name, [])
            if not isinstance(records, list):
                raise ValueError("%s.%s must be a list" % (party_name, collection_name))
            for record in records:
                if not isinstance(record, dict):
                    raise ValueError("%s.%s contains a malformed item" % (
                        party_name, collection_name
                    ))
                display_name = record.get("item_name") or record.get("name")
                if not isinstance(display_name, str) or not display_name.strip():
                    raise ValueError("%s.%s item has no display name" % (
                        party_name, collection_name
                    ))
                quantity = _positive_count(
                    record.get("quantity", 1),
                    "%s.%s quantity" % (party_name, collection_name),
                )
                for _ in range(quantity):
                    item_index += 1
                    item_id = "item:%s/%s/%04d" % (
                        CAPTURE_MODULE_ID,
                        party_name.lower().replace(" ", "_"),
                        item_index,
                    )
                    clauses = ['owner %s;' % _q(character_id)]
                    if collection_name == "equipment" and record.get("equipped") is True:
                        clauses.append("wearer %s;" % _q(character_id))
                    lines.append(
                        "item %s named %s { %s }" % (
                            _q(item_id), _q(display_name), " ".join(clauses)
                        )
                    )
                    item_count += 1

    routes = set()
    for room in rooms:
        if not isinstance(room, dict):
            raise ValueError("Capture Arena map contains a malformed room")
        source_id = room.get("id")
        connections = room.get("connections", [])
        if not isinstance(source_id, str) or not isinstance(connections, list):
            raise ValueError("Capture Arena map room is missing its connections")
        for destination_id in connections:
            if destination_id not in location_ids or source_id not in location_ids:
                raise ValueError("Capture Arena route references an unknown location")
            edge = tuple(sorted((source_id, destination_id)))
            if edge[0] != edge[1]:
                routes.add(edge)

    lines.append("map {")
    for source_id, destination_id in sorted(routes):
        lines.append(
            '  route "loc:%s/%s" to "loc:%s/%s" ticks %d both;' % (
                CAPTURE_MODULE_ID, source_id, CAPTURE_MODULE_ID, destination_id,
                FIXTURE_ROUTE_TICKS,
            )
        )
    for character_id in character_ids:
        lines.append("  party %s;" % _q(character_id))
    lines.append('  visited "loc:%s/%s";' % (CAPTURE_MODULE_ID, starting_location))
    lines.append("}")
    return "\n".join(lines) + "\n", item_count


def _stress_world_source() -> str:
    lines = [
        "rules { transfer unequips; wear any; }",
        'location "loc:stress/A01" named "Stress Test Room";',
        'character "char:stress/holder" named "Stress Holder" at "loc:stress/A01" {',
        '  stat "defense" = 10;',
        '  resource "hp" = 10 min 0 max 10;',
        "}",
    ]
    lines.extend(
        'item "item:stress/%05d" named "Stress Item %05d" { owner "char:stress/holder"; }'
        % (index, index)
        for index in range(1, STRESS_ITEM_COUNT + 1)
    )
    return "\n".join(lines) + "\n"


def _file_hashes(root: Path, *, exclude_manifest: bool = True) -> Dict[str, str]:
    hashes = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("corpus contains a symlink: %s" % path)
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("corpus contains a non-regular file: %s" % path)
        relative = path.relative_to(root).as_posix()
        if exclude_manifest and relative == "manifest.json":
            continue
        hashes[relative] = _sha256(path)
    return hashes


def prepare_corpus(run_dir: str | Path) -> Dict[str, Any]:
    """Create a new, isolated seeded corpus without replacing any existing run."""
    root = _run_directory(run_dir)
    if root.exists():
        raise FileExistsError("refusing to replace an existing G1 corpus: %s" % root)
    SPIKE_ROOT.mkdir(parents=True, exist_ok=True)
    root.parent.mkdir(parents=True, exist_ok=True)
    root = _run_directory(root)
    root.mkdir(parents=False, exist_ok=False)

    capture_arena_source = _contained_path(CAPTURE_ARENA_SOURCE, PROJECT_ROOT)
    if not capture_arena_source.is_dir():
        raise ValueError("authored Capture Arena source is unavailable or symlinked")
    source_module_hash = _tree_sha256(capture_arena_source)
    seed_impl_hash = hashlib.sha256(
        (Path(seed_combat_capture.__file__).read_bytes()
         + Path(seed_combat_capture.capture_fixtures.__file__).read_bytes())
    ).hexdigest()

    baseline_sources = []
    for party_size, source_id in sorted(BASELINE_IDS.items()):
        relative_copy = "baseline_inputs/%s" % source_id
        baseline_copy = _manifest_path(root, relative_copy)
        baseline_record = _verify_source_baseline(
            source_id, party_size, baseline_copy
        )
        baseline_record["copy_root"] = relative_copy
        baseline_sources.append(baseline_record)

    reference_for_seed = None
    party_shapes = []
    capture_area_hydrations = []
    for party_size in (1, 4):
        party_label = "capture-arena-p%d" % party_size
        party_dir = _manifest_path(root, party_label)
        party_dir.mkdir(parents=True, exist_ok=False)
        module_copy = party_dir / "modules" / "Capture_Arena"
        module_copy.parent.mkdir(parents=True, exist_ok=True)
        for path in capture_arena_source.rglob("*"):
            if path.is_symlink():
                raise ValueError("Capture Arena source contains a symlink: %s" % path)
        shutil.copytree(capture_arena_source, module_copy, symlinks=False)
        if _tree_sha256(module_copy) != source_module_hash:
            raise ValueError("disposable Capture Arena copy differs from its source")
        hydration_hashes = _hydrate_capture_area_copy(module_copy)
        if hydration_hashes is not None:
            area_root = "%s/modules/Capture_Arena/areas" % party_label
            capture_area_hydrations.append({
                "capture_copy": party_label,
                "hydrated": True,
                "backup_path": "%s/CTR001_BU.json" % area_root,
                "backup_sha256": hydration_hashes["backup_sha256"],
                "live_path": "%s/CTR001.json" % area_root,
                "live_sha256": hydration_hashes["live_sha256"],
            })
        reference = _capture_reference(module_copy)
        if reference_for_seed is None:
            reference_for_seed = reference
        elif reference != reference_for_seed:
            raise ValueError("Capture Arena source changed between party copies")

        profile = seed_combat_capture.capture_fixtures.build_gate_profile(
            SEED_GATE, SEED_SCENARIO, party_size
        )
        party_names = seed_combat_capture._party_names(party_size)
        seed_data: Dict[str, Dict[str, Any]] = {}

        def collect_seed(relative_path: str, payload: Dict[str, Any]) -> None:
            if relative_path in seed_data:
                raise ValueError("seeder produced a duplicate output: %s" % relative_path)
            seed_data[relative_path] = payload

        encounter_id = seed_combat_capture._seed_party(
            reference,
            party_names,
            party_size,
            profile,
            writer=collect_seed,
        )
        if encounter_id:
            raise ValueError("narrator-only G4 seed unexpectedly created an encounter")
        for relative_path, payload in sorted(seed_data.items()):
            destination = _manifest_path(party_dir, relative_path)
            _write_json(destination, payload)

        world_source, item_count = _party_world_source(party_dir, reference, party_names)
        world_relative = "%s/firelight/world.nql" % party_label
        _write_text(_manifest_path(root, world_relative), world_source)
        tracker_relative = "%s/party_tracker.json" % party_label
        character_files = {
            name: "%s/characters/%s.json" % (
                party_label, name.lower().replace(" ", "_")
            )
            for name in party_names
        }
        party_shapes.append({
            "party_size": party_size,
            "party_names": list(party_names),
            "seed_profile_id": SEED_PROFILE_ID,
            "seed_identity": "Capture Arena %s seed at %s" % (
                ",".join(party_names), reference["start_location_id"]
            ),
            "capture_copy": party_label,
            "party_tracker_path": tracker_relative,
            "character_paths": character_files,
            "world_source": world_relative,
            "item_count": item_count,
            "fixture_route_ticks": FIXTURE_ROUTE_TICKS,
        })

    stress_world = _stress_world_source()
    stress_relative = "stress-10000/world.nql"
    _write_text(_manifest_path(root, stress_relative), stress_world)
    manifest: Dict[str, Any] = {
        "schema_version": 1,
        "run_id": root.name,
        "corpus_kind": "firelight-g1-offline-corpus",
        "capture_arena_source": {
            "source_id": "Capture_Arena authored module",
            "module_id": CAPTURE_MODULE_ID,
            "tree_sha256": source_module_hash,
        },
        "seed_source": {
            "seed_profile_id": SEED_PROFILE_ID,
            "party_seed_identity": "scripts.seed_combat_capture pure fixture builders",
            "seed_implementation_sha256": seed_impl_hash,
        },
        "baseline_sources": baseline_sources,
        "capture_arena_area_hydrations": capture_area_hydrations,
        "party_shapes": party_shapes,
        "stress_world": {
            "world_source": stress_relative,
            "item_count": STRESS_ITEM_COUNT,
            "seed_identity": "synthetic-stress-world-v1",
        },
        "latency_budget_ms_p50_p95": _copy_latency_budget(),
        "sampling_method": dict(_UNFROZEN_SAMPLING_METHOD),
        "measurement_status": "NOT_STARTED",
        "artifact_sha256": _file_hashes(root),
    }
    _write_json(root / "manifest.json", manifest)
    verify_corpus(root)
    return manifest


def _check_manifest_artifacts(root: Path, manifest: Mapping[str, Any]) -> Dict[str, str]:
    listed = manifest.get("artifact_sha256")
    if not isinstance(listed, dict):
        raise ValueError("corpus manifest is missing artifact_sha256")
    checked: Dict[str, str] = {}
    for relative_name, expected_hash in listed.items():
        path = _manifest_path(root, relative_name)
        if not isinstance(expected_hash, str) or not _SHA256_PATTERN.fullmatch(expected_hash):
            raise ValueError("invalid corpus artifact checksum: %s" % relative_name)
        if not path.is_file() or _sha256(path) != expected_hash:
            raise ValueError("corpus artifact checksum mismatch: %s" % relative_name)
        checked[relative_name] = expected_hash
    actual = _file_hashes(root)
    if set(actual) != set(checked):
        missing = sorted(set(checked) - set(actual))
        unlisted = sorted(set(actual) - set(checked))
        raise ValueError(
            "corpus artifact inventory mismatch; missing=%s unlisted=%s" %
            (missing, unlisted)
        )
    return checked


def _scan_json_string(value: str, start: int) -> Tuple[str, int] | None:
    """Return one JSON string token and its end offset using a single scan."""
    if start >= len(value) or value[start] != '"':
        return None
    cursor = start + 1
    while cursor < len(value):
        character = value[cursor]
        if character == "\\":
            cursor += 2
        elif character == '"':
            return value[start:cursor + 1], cursor + 1
        else:
            cursor += 1
    return None


def _parse_item_line(line: str) -> Tuple[str, str, str] | None:
    """Parse one complete single-line Firelight item declaration."""
    prefix = "item "
    if not line.startswith(prefix):
        return None
    item_token = _scan_json_string(line, len(prefix))
    if item_token is None:
        return None
    item_literal, cursor = item_token
    named_separator = " named "
    if not line.startswith(named_separator, cursor):
        return None
    name_token = _scan_json_string(line, cursor + len(named_separator))
    if name_token is None:
        return None
    name_literal, cursor = name_token
    body_separator = " {"
    if not line.startswith(body_separator, cursor) or not line.endswith("}"):
        return None
    body = line[cursor + len(body_separator):-1]
    if "}" in body:
        return None
    return item_literal, name_literal, body


def _iter_item_declaration_ids(world_source: str) -> Iterator[str]:
    """Yield IDs matched by the historical item-count declaration contract."""
    prefix = 'item "'
    for line in world_source.splitlines():
        if not line.startswith(prefix):
            continue
        item_token = _scan_json_string(line, len("item "))
        if item_token is None or len(item_token[0]) <= 2:
            continue
        literal, token_end = item_token
        if not line.startswith(" named ", token_end):
            continue
        try:
            item_id = json.loads(literal)
        except json.JSONDecodeError as exc:
            raise ValueError("world source contains an invalid item identity") from exc
        yield item_id


def _parse_item_fields(body: str) -> Tuple[str | None, int | None]:
    """Read owner and quantity clauses in one forward-only pass."""
    owner_literal = None
    quantity_value = None
    cursor = 0
    while cursor < len(body):
        if body[cursor] == '"':
            token = _scan_json_string(body, cursor)
            if token is None:
                break
            cursor = token[1]
            continue

        has_identifier_boundary = cursor == 0 or not (
            body[cursor - 1].isalnum() or body[cursor - 1] == "_"
        )
        if has_identifier_boundary:
            if owner_literal is None and body.startswith("owner ", cursor):
                token_start = cursor + len("owner ")
                token = _scan_json_string(body, token_start)
                if token is not None:
                    cursor = token[1]
                    if body.startswith(";", cursor):
                        owner_literal = token[0]
                        cursor += 1
                    continue
            if quantity_value is None and body.startswith("quantity ", cursor):
                digits_start = cursor + len("quantity ")
                digits_end = digits_start
                while digits_end < len(body) and body[digits_end] in "0123456789":
                    digits_end += 1
                if (
                    digits_end > digits_start
                    and body.startswith(";", digits_end)
                ):
                    quantity_value = int(body[digits_start:digits_end])
                    cursor = digits_end + 1
                    continue
                if digits_end > digits_start:
                    cursor = digits_end
                    continue
        cursor += 1
    return owner_literal, quantity_value


def _count_items(world_source: str) -> int:
    item_ids = list(_iter_item_declaration_ids(world_source))
    if len(item_ids) != len(set(item_ids)):
        raise ValueError("world source contains duplicate item identities")
    return len(item_ids)


def _verify_baseline_copies(root: Path, manifest: Mapping[str, Any]) -> None:
    sources = manifest.get("baseline_sources")
    if not isinstance(sources, list):
        raise ValueError("corpus manifest is missing baseline_sources")
    expected = {1: BASELINE_IDS[1], 4: BASELINE_IDS[4]}
    observed = {}
    for entry in sources:
        if not isinstance(entry, dict):
            raise ValueError("baseline source entry must be an object")
        party_size = entry.get("party_size")
        source_id = entry.get("source_id")
        if (
            type(party_size) is not int
            or party_size not in expected
            or source_id != expected[party_size]
        ):
            raise ValueError("corpus references an unapproved FR-12 baseline")
        if party_size in observed:
            raise ValueError("corpus repeats an FR-12 party baseline")
        observed[party_size] = source_id
        copy_root_value = entry.get("copy_root")
        copy_root = _manifest_path(root, copy_root_value)
        source_manifest_path = _manifest_path(root, "%s/manifest.json" % copy_root_value)
        source_manifest = _read_json(source_manifest_path)
        source_hashes = source_manifest.get("artifact_sha256")
        if not isinstance(source_hashes, dict):
            raise ValueError("copied FR-12 baseline manifest has no hashes")
        if entry.get("manifest_sha256") != _sha256(source_manifest_path):
            raise ValueError("copied FR-12 manifest checksum mismatch")
        if entry.get("artifact_sha256") != source_hashes:
            raise ValueError("corpus FR-12 provenance differs from copied manifest")
        files = {
            path.relative_to(copy_root).as_posix()
            for path in copy_root.rglob("*")
            if path.is_file() and path.name != "manifest.json"
        }
        if files != set(source_hashes):
            raise ValueError("copied FR-12 baseline file set does not match its manifest")
        for relative_name, expected_hash in source_hashes.items():
            copied = _manifest_path(copy_root, relative_name)
            if not copied.is_file() or _sha256(copied) != expected_hash:
                raise ValueError("copied FR-12 artifact checksum mismatch: %s" % relative_name)
    if observed != expected:
        raise ValueError("corpus must preserve both approved FR-12 party baselines")


def _verify_capture_area_hydrations(
    root: Path, manifest: Mapping[str, Any]
) -> Dict[str, Mapping[str, Any]]:
    """Verify copy-local BU hydration records while allowing old manifests."""
    records = manifest.get("capture_arena_area_hydrations", [])
    if not isinstance(records, list):
        raise ValueError("Capture Arena area hydrations must be a list")

    verified: Dict[str, Mapping[str, Any]] = {}
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("Capture Arena area hydration must be an object")
        capture_copy = record.get("capture_copy")
        if capture_copy not in ("capture-arena-p1", "capture-arena-p4"):
            raise ValueError("Capture Arena area hydration has an invalid copy")
        if capture_copy in verified:
            raise ValueError("Capture Arena copy has duplicate area hydration records")
        area_root = "%s/modules/Capture_Arena/areas" % capture_copy
        expected_backup = "%s/CTR001_BU.json" % area_root
        expected_live = "%s/CTR001.json" % area_root
        if (
            record.get("hydrated") is not True
            or record.get("backup_path") != expected_backup
            or record.get("live_path") != expected_live
        ):
            raise ValueError("Capture Arena area hydration provenance is invalid")
        backup_sha256 = record.get("backup_sha256")
        live_sha256 = record.get("live_sha256")
        if (
            not isinstance(backup_sha256, str)
            or not _SHA256_PATTERN.fullmatch(backup_sha256)
            or not isinstance(live_sha256, str)
            or not _SHA256_PATTERN.fullmatch(live_sha256)
            or backup_sha256 != live_sha256
        ):
            raise ValueError("Capture Arena area hydration checksums are invalid")
        backup_path = _manifest_path(root, expected_backup)
        live_path = _manifest_path(root, expected_live)
        if (
            not backup_path.is_file()
            or _sha256(backup_path) != backup_sha256
            or not live_path.is_file()
            or _sha256(live_path) != live_sha256
        ):
            raise ValueError("Capture Arena area hydration checksum mismatch")
        verified[capture_copy] = record
    return verified


def _verify_replay_reports(root: Path, manifest: Mapping[str, Any]) -> None:
    """Verify replay report paths, session identities, and content hashes."""
    replay_reports = manifest.get("replay_reports", {})
    if not isinstance(replay_reports, dict):
        raise ValueError("corpus replay_reports must be an object")
    for session_id, record in replay_reports.items():
        if session_id not in BASELINE_IDS.values() or not isinstance(record, dict):
            raise ValueError("corpus replay report names an unapproved FR-12 source")
        expected_path = "replay_reports/%s.json" % session_id
        if record.get("path") != expected_path:
            raise ValueError("corpus replay report has an unexpected path")
        report_path = _manifest_path(root, expected_path)
        if (
            not report_path.is_file()
            or record.get("sha256") != _sha256(report_path)
            or manifest.get("artifact_sha256", {}).get(expected_path)
            != record.get("sha256")
        ):
            raise ValueError("corpus replay report checksum mismatch: %s" % session_id)
        report = _read_json(report_path)
        if (
            report.get("source_session_id") != session_id
            or report.get("status") not in (
                "COMPLETE",
                "NO_REPLAYABLE_CHANGES",
            )
            or record.get("status") != report.get("status")
        ):
            raise ValueError("corpus replay report provenance is inconsistent")


def _project_file(value: str | Path) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    return _contained_path(candidate, PROJECT_ROOT)


def _verify_gap_report(root: Path, manifest: Mapping[str, Any]) -> None:
    """Verify the immutable gap report and every source file it cites."""
    record = manifest.get("gap_report")
    report_listed = "gap-report.json" in manifest.get("artifact_sha256", {})
    if record is None:
        if report_listed:
            raise ValueError("gap report artifact has no manifest record")
        return
    if not isinstance(record, dict) or record.get("path") != "gap-report.json":
        raise ValueError("corpus gap report has an unexpected path")
    report_path = _manifest_path(root, record["path"])
    report_sha256 = _sha256(report_path) if report_path.is_file() else None
    if (
        report_sha256 is None
        or record.get("sha256") != report_sha256
        or manifest.get("artifact_sha256", {}).get(record["path"]) != report_sha256
    ):
        raise ValueError("corpus gap report checksum mismatch")

    report = _read_json(report_path)
    if (
        type(report.get("schema_version")) is not int
        or report.get("schema_version") != 1
        or report.get("run_id") != root.name
        or report.get("gate_status") != "PENDING"
    ):
        raise ValueError("corpus gap report provenance or gate status is invalid")
    gaps = report.get("gaps")
    if not isinstance(gaps, list):
        raise ValueError("corpus gap report has no gap matrix")
    gap_ids = [gap.get("id") for gap in gaps if isinstance(gap, dict)]
    if len(gaps) != len(_G0_GAP_IDS) or set(gap_ids) != set(_G0_GAP_IDS):
        raise ValueError("corpus gap report does not cover all seven G0 gaps")
    for gap in gaps:
        if (
            gap.get("disposition") not in _G0_GAP_DISPOSITIONS
            or not isinstance(gap.get("finding"), str)
            or not gap["finding"]
        ):
            raise ValueError("corpus gap report has an invalid gap disposition")
        evidence = gap.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            raise ValueError("corpus gap report gap has no evidence paths")
        for item in evidence:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("path"), str)
                or not isinstance(item.get("sha256"), str)
                or not _SHA256_PATTERN.fullmatch(item["sha256"])
            ):
                raise ValueError("corpus gap report contains malformed evidence")
            evidence_path = _project_file(item["path"])
            if (
                not evidence_path.is_file()
                or _sha256(evidence_path) != item["sha256"]
            ):
                raise ValueError(
                    "corpus gap report evidence checksum mismatch: %s"
                    % item["path"]
                )

    measurement = report.get("measurement_status")
    if not isinstance(measurement, dict):
        raise ValueError("gap report measurement status differs from the manifest")
    reported_measurement_status = measurement.get("status")
    if reported_measurement_status != "NOT_STARTED" and (
        reported_measurement_status != manifest.get("measurement_status")
        or measurement.get("report_path") != manifest.get("measurement_report")
    ):
        raise ValueError("gap report measurement status differs from the manifest")

    frozen_method = report.get("frozen_method_status")
    sampling_method = manifest.get("sampling_method")
    if not isinstance(frozen_method, dict) or not isinstance(sampling_method, dict):
        raise ValueError("gap report frozen-method status differs from the manifest")
    reported_frozen_status = frozen_method.get("status")
    if (
        reported_frozen_status == "NOT_FIXED_BY_RULING"
        and frozen_method.get("frozen") is False
    ):
        if sampling_method.get("status") not in ("NOT_FIXED_BY_RULING", "FROZEN"):
            raise ValueError(
                "gap report frozen-method status differs from the manifest"
            )
    elif reported_frozen_status == "FROZEN" and frozen_method.get("frozen") is True:
        manifest_frozen_method = manifest.get("frozen_method")
        if (
            sampling_method.get("status") != "FROZEN"
            or sampling_method.get("frozen") is not True
            or frozen_method.get("sample_count")
            != sampling_method.get("sample_count")
            or frozen_method.get("warmup_count")
            != sampling_method.get("warmup_count")
            or not isinstance(manifest_frozen_method, dict)
            or frozen_method.get("path") != manifest_frozen_method.get("path")
            or frozen_method.get("sha256") != manifest_frozen_method.get("sha256")
        ):
            raise ValueError(
                "gap report frozen-method status differs from the manifest"
            )
        # The report pins frozen-method.json by file hash. Its verified contents
        # bind method_sha256 to the manifest's FROZEN sampling details.
    else:
        raise ValueError("gap report frozen-method status differs from the manifest")
    owner_review = report.get("owner_review_status")
    if (
        not isinstance(owner_review, dict)
        or owner_review.get("status") != "PENDING"
        or owner_review.get("reviewed") is not False
    ):
        raise ValueError("gap report must preserve pending owner review")
    probes = report.get("probes")
    if not isinstance(probes, dict) or not probes:
        raise ValueError("gap report has no offline probe results")
    for probe in probes.values():
        if (
            not isinstance(probe, dict)
            or probe.get("status") not in _G0_PROBE_STATUSES
        ):
            raise ValueError("gap report contains an invalid probe status")


def _copy_latency_budget() -> Dict[str, Any]:
    return {
        key: value.copy() if isinstance(value, list) else value
        for key, value in _LATENCY_BUDGET_MS_P50_P95.items()
    }


def _verify_frozen_method(
    root: Path, manifest: Mapping[str, Any]
) -> Dict[str, Any] | None:
    """Verify the write-once method file against both its self-hash and manifest."""
    sampling_method = manifest.get("sampling_method")
    method_path = root / "frozen-method.json"
    if sampling_method == _UNFROZEN_SAMPLING_METHOD:
        if manifest.get("frozen_method") is not None:
            raise ValueError("unfrozen corpus unexpectedly records a frozen method")
        if method_path.exists() or method_path.is_symlink():
            raise ValueError("frozen-method.json exists without a manifest pin")
        return None

    if not isinstance(sampling_method, dict) or sampling_method.get("status") != "FROZEN":
        raise ValueError("corpus sampling method has an invalid frozen status")
    frozen_record = manifest.get("frozen_method")
    if (
        not isinstance(frozen_record, dict)
        or frozen_record.get("path") != "frozen-method.json"
        or not isinstance(frozen_record.get("sha256"), str)
        or not _SHA256_PATTERN.fullmatch(frozen_record["sha256"])
    ):
        raise ValueError("corpus manifest is missing the frozen method file checksum")

    method_path = _manifest_path(root, frozen_record["path"])
    if not method_path.is_file() or _sha256(method_path) != frozen_record["sha256"]:
        raise ValueError("frozen-method.json checksum mismatch")
    payload = _read_json(method_path)
    required_fields = {
        "schema_version",
        "run_id",
        "sample_count",
        "warmup_count",
        "frozen_at_utc",
        "budget_ms_p50_p95",
        "percentile_method",
        "method_sha256",
    }
    if set(payload) != required_fields:
        raise ValueError("frozen method has an unexpected field set")
    if (
        type(payload.get("schema_version")) is not int
        or payload.get("schema_version") != 1
        or payload.get("run_id") != root.name
        or type(payload.get("sample_count")) is not int
        or payload["sample_count"] < 1
        or type(payload.get("warmup_count")) is not int
        or payload["warmup_count"] < 0
        or payload.get("budget_ms_p50_p95") != _LATENCY_BUDGET_MS_P50_P95
        or payload.get("percentile_method") != "nearest-rank"
    ):
        raise ValueError("frozen method values do not match the required contract")
    frozen_at = payload.get("frozen_at_utc")
    if not isinstance(frozen_at, str):
        raise ValueError("frozen method timestamp is invalid")
    try:
        datetime.strptime(frozen_at, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError as exc:
        raise ValueError("frozen method timestamp is invalid") from exc

    payload_without_hash = dict(payload)
    recorded_method_sha256 = payload_without_hash.pop("method_sha256")
    actual_method_sha256 = hashlib.sha256(
        _json_bytes(payload_without_hash)
    ).hexdigest()
    if (
        not isinstance(recorded_method_sha256, str)
        or not _SHA256_PATTERN.fullmatch(recorded_method_sha256)
        or recorded_method_sha256 != actual_method_sha256
    ):
        raise ValueError("frozen method content hash mismatch")
    expected_sampling_method = {
        "status": "FROZEN",
        "sample_count": payload["sample_count"],
        "warmup_count": payload["warmup_count"],
        "frozen": True,
        "frozen_at_utc": frozen_at,
        "method_sha256": actual_method_sha256,
    }
    if sampling_method != expected_sampling_method:
        raise ValueError("manifest sampling method differs from frozen-method.json")
    return payload


def _run_report_payload(root: Path, manifest: Mapping[str, Any]) -> Dict[str, Any]:
    """Build a strict report projection from the immutable measured evidence."""
    measurement_status = manifest.get("measurement_status")
    latency_condition_by_status = {
        "COMPLETE": "WITHIN_BUDGET",
        "BUDGET_MISS": "BUDGET_MISS",
    }
    if measurement_status not in latency_condition_by_status:
        raise ValueError("run report requires a recorded measurement")

    frozen_record = manifest.get("frozen_method")
    frozen_method = _verify_frozen_method(root, manifest)
    if not isinstance(frozen_record, dict) or frozen_method is None:
        raise ValueError("run report requires a verified frozen method")

    measurement_path_value = manifest.get("measurement_report")
    measurement_path = _manifest_path(root, measurement_path_value)
    measurement_report = _read_json(measurement_path)
    if (
        measurement_report.get("run_id") != root.name
        or measurement_report.get("status") != measurement_status
    ):
        raise ValueError("measurement report status or run identity is invalid")
    measurement_sha256 = manifest.get("artifact_sha256", {}).get(
        measurement_path_value
    )
    if (
        not isinstance(measurement_sha256, str)
        or not _SHA256_PATTERN.fullmatch(measurement_sha256)
    ):
        raise ValueError("run report measurement checksum is unavailable")

    budget = frozen_method.get("budget_ms_p50_p95")
    if measurement_report.get("budget_ms_p50_p95") != budget:
        raise ValueError("measurement report budget differs from the frozen method")
    expected_shapes = {"party-1", "party-4", "stress-10000"}
    stage_names = ("projection", "process_call", "writeback_document", "total")
    measurement_worlds = measurement_report.get("worlds")
    if not isinstance(measurement_worlds, list) or len(measurement_worlds) != 3:
        raise ValueError("measurement report does not cover all required world shapes")
    observed_shapes = [
        world.get("shape") for world in measurement_worlds
        if isinstance(world, dict)
    ]
    if len(observed_shapes) != len(measurement_worlds) or set(
        observed_shapes
    ) != expected_shapes:
        raise ValueError("measurement report does not cover all required world shapes")

    latency_by_shape = []
    required_summary_fields = {
        "p50_ms",
        "p95_ms",
        "budget_p50_ms",
        "budget_p95_ms",
        "disposition",
        "within_budget",
    }
    for world in measurement_worlds:
        stage_data = world.get("latency_ms")
        if not isinstance(stage_data, dict) or set(stage_data) != set(stage_names):
            raise ValueError("measurement report has an incomplete stage summary")
        copied_stages = {}
        for stage in stage_names:
            summary = stage_data.get(stage)
            if (
                not isinstance(summary, dict)
                or not required_summary_fields.issubset(summary)
                or summary.get("disposition")
                not in ("WITHIN_BUDGET", "BUDGET_MISS")
                or type(summary.get("within_budget")) is not bool
                or summary["within_budget"]
                != (summary["disposition"] == "WITHIN_BUDGET")
                or summary.get("budget_p50_ms") != budget[stage][0]
                or summary.get("budget_p95_ms") != budget[stage][1]
            ):
                raise ValueError("measurement report has an invalid stage summary")
            # Copy the pinned summary without recalculating rounded percentiles.
            copied_stages[stage] = dict(summary)
        latency_by_shape.append({
            "shape": world["shape"],
            "stages": copied_stages,
        })

    budget_comparison = measurement_report.get("budget_comparison")
    expected_latency_condition = latency_condition_by_status[measurement_status]
    if (
        not isinstance(budget_comparison, dict)
        or budget_comparison.get("status") != expected_latency_condition
        or not isinstance(budget_comparison.get("misses"), list)
        or any(not isinstance(miss, dict) for miss in budget_comparison["misses"])
    ):
        raise ValueError("measurement report budget comparison is invalid")
    engine_identity = measurement_report.get("engine")
    engine_fields = {
        "name",
        "path",
        "sha256",
        "release_sha256sums_sha256",
        "source_commit",
        "platform",
    }
    if not isinstance(engine_identity, dict) or not engine_fields.issubset(
        engine_identity
    ):
        raise ValueError("measurement report engine identity is incomplete")

    gap_record = manifest.get("gap_report")
    if not isinstance(gap_record, dict) or gap_record.get("path") != "gap-report.json":
        raise ValueError("run report requires a verified gap report")
    gap_report = _read_json(_manifest_path(root, gap_record["path"]))
    gap_rows = gap_report.get("gaps")
    if not isinstance(gap_rows, list) or len(gap_rows) != len(_G0_GAP_IDS):
        raise ValueError("gap report does not contain the complete G0 gap matrix")
    gaps = []
    for gap in gap_rows:
        if (
            not isinstance(gap, dict)
            or gap.get("id") not in _G0_GAP_IDS
            or gap.get("disposition") not in _G0_GAP_DISPOSITIONS
        ):
            raise ValueError("gap report contains an invalid gap summary")
        gaps.append({
            "id": gap["id"],
            "disposition": gap["disposition"],
        })
    if {gap["id"] for gap in gaps} != set(_G0_GAP_IDS):
        raise ValueError("gap report does not contain all seven G0 gaps")

    replay_records = manifest.get("replay_reports", {})
    if not isinstance(replay_records, dict):
        raise ValueError("corpus replay_reports must be an object")
    replay_statuses = []
    for source_id, record in sorted(replay_records.items()):
        replay = _read_json(_manifest_path(root, record["path"]))
        replay_statuses.append({
            "source_id": source_id,
            "path": record["path"],
            "sha256": record["sha256"],
            "status": replay["status"],
        })

    return {
        "schema_version": 1,
        "run_id": root.name,
        "frozen_method": {
            "path": frozen_record["path"],
            "sha256": frozen_record["sha256"],
            "sample_count": frozen_method["sample_count"],
            "warmup_count": frozen_method["warmup_count"],
            "budget_ms_p50_p95": {
                key: value.copy() if isinstance(value, list) else value
                for key, value in budget.items()
            },
        },
        "measurement_report": {
            "path": measurement_path_value,
            "sha256": measurement_sha256,
            "status": measurement_status,
        },
        "latency_by_shape": latency_by_shape,
        "misses": [dict(miss) for miss in budget_comparison["misses"]],
        "engine_identity": dict(engine_identity),
        "gap_report": {
            "path": gap_record["path"],
            "sha256": gap_record["sha256"],
            "gaps": gaps,
        },
        "replay_reports": replay_statuses,
        "gate_status": "PENDING_OWNER_REVIEW",
        "latency_condition": expected_latency_condition,
        "owner_review": {
            "reviewed": False,
            "verdict": None,
            "owner_action": None,
        },
        "gate_statement": (
            "The harness does not decide the G1 gate; an owner must review "
            "the evidence and record the gate verdict."
        ),
    }


def _verify_run_report(root: Path, manifest: Mapping[str, Any]) -> None:
    """Verify the write-once run report and its evidence-derived contents."""
    record = manifest.get("run_report")
    report_listed = "run-report.json" in manifest.get("artifact_sha256", {})
    if record is None:
        if report_listed:
            raise ValueError("run report artifact has no manifest record")
        return
    if (
        not isinstance(record, dict)
        or set(record) != {"path", "sha256", "status"}
        or record.get("path") != "run-report.json"
        or record.get("status") != "PENDING_OWNER_REVIEW"
    ):
        raise ValueError("corpus run report has an unexpected manifest record")

    report_path = _manifest_path(root, record["path"])
    report_sha256 = _sha256(report_path) if report_path.is_file() else None
    if (
        report_sha256 is None
        or record.get("sha256") != report_sha256
        or manifest.get("artifact_sha256", {}).get(record["path"]) != report_sha256
    ):
        raise ValueError("corpus run report checksum mismatch")

    report = _read_json(report_path)
    if report != _run_report_payload(root, manifest):
        raise ValueError("corpus run report content differs from verified evidence")


def verify_corpus(run_dir: str | Path) -> Dict[str, Any]:
    """Validate corpus hashes, source identities, party shapes, and path bounds."""
    root = _run_directory(run_dir)
    if not root.is_dir():
        raise ValueError("corpus run directory does not exist: %s" % root)
    manifest = _read_json(root / "manifest.json")
    if type(manifest.get("schema_version")) is not int or manifest.get(
        "schema_version"
    ) != 1 or manifest.get("corpus_kind") != (
        "firelight-g1-offline-corpus"
    ):
        raise ValueError("unsupported Firelight G1 corpus manifest")
    if manifest.get("run_id") != root.name:
        raise ValueError("corpus manifest run_id does not match its directory")
    _check_manifest_artifacts(root, manifest)

    source = manifest.get("capture_arena_source")
    if not isinstance(source, dict) or source.get("module_id") != CAPTURE_MODULE_ID:
        raise ValueError("corpus manifest is missing Capture Arena source identity")
    if not _SHA256_PATTERN.fullmatch(str(source.get("tree_sha256") or "")):
        raise ValueError("Capture Arena source tree checksum is invalid")
    seed_source = manifest.get("seed_source")
    if (
        not isinstance(seed_source, dict)
        or seed_source.get("seed_profile_id") != SEED_PROFILE_ID
        or not _SHA256_PATTERN.fullmatch(
            str(seed_source.get("seed_implementation_sha256") or "")
        )
    ):
        raise ValueError("corpus manifest is missing its seed/source identity")

    _verify_baseline_copies(root, manifest)
    capture_area_hydrations = _verify_capture_area_hydrations(root, manifest)
    party_shapes = manifest.get("party_shapes")
    if not isinstance(party_shapes, list):
        raise ValueError("corpus manifest is missing party_shapes")
    seen_party_sizes = set()
    for shape in party_shapes:
        if not isinstance(shape, dict):
            raise ValueError("corpus party shape must be an object")
        party_size = shape.get("party_size")
        if type(party_size) is not int or party_size not in (1, 4) or party_size in seen_party_sizes:
            raise ValueError("corpus must contain unique 1-PC and 4-PC shapes")
        seen_party_sizes.add(party_size)
        party_names = shape.get("party_names")
        if not isinstance(party_names, list) or len(party_names) != party_size:
            raise ValueError("corpus party roster does not match its party size")
        if shape.get("seed_profile_id") != SEED_PROFILE_ID:
            raise ValueError("corpus party shape uses an unrecognized seed profile")
        capture_copy_value = shape.get("capture_copy")
        capture_copy = _manifest_path(root, capture_copy_value)
        module_dir = _manifest_path(root, "%s/modules/Capture_Arena" % capture_copy_value)
        if not capture_copy.is_dir() or not module_dir.is_dir():
            raise ValueError("disposable Capture Arena party copy is incomplete")
        hydration = capture_area_hydrations.pop(capture_copy_value, None)
        module_tree_sha256 = (
            _tree_sha256(module_dir, exclude_paths=("areas/CTR001.json",))
            if hydration is not None
            else _tree_sha256(module_dir)
        )
        if module_tree_sha256 != source["tree_sha256"]:
            raise ValueError("disposable Capture Arena copy differs from its recorded source")
        if hydration is not None:
            _capture_reference(module_dir)
        tracker_path = _manifest_path(root, shape.get("party_tracker_path"))
        tracker = _read_json(tracker_path)
        if tracker.get("partyMembers") != party_names:
            raise ValueError("party tracker roster does not match the manifest")
        character_paths = shape.get("character_paths")
        if not isinstance(character_paths, dict) or set(character_paths) != set(party_names):
            raise ValueError("corpus character paths do not match the seeded party")
        for character_name, relative_path in character_paths.items():
            character_path = _manifest_path(root, relative_path)
            character = _read_json(character_path)
            if character.get("name") != character_name:
                raise ValueError("seeded character identity does not match its path")
        world_path = _manifest_path(root, shape.get("world_source"))
        world_source = world_path.read_text(encoding="utf-8")
        item_count = _count_items(world_source)
        if type(shape.get("item_count")) is not int or shape.get("item_count") != item_count:
            raise ValueError("party world item count does not match its manifest")
        route_ticks = [int(value) for value in _ROUTE_TICKS_PATTERN.findall(world_source)]
        if (
            shape.get("fixture_route_ticks") != FIXTURE_ROUTE_TICKS
            or not route_ticks
            or any(value != FIXTURE_ROUTE_TICKS for value in route_ticks)
        ):
            raise ValueError("disposable party world is missing positive fixture route times")
    if seen_party_sizes != {1, 4}:
        raise ValueError("corpus must contain both 1-PC and 4-PC shapes")
    if capture_area_hydrations:
        raise ValueError("Capture Arena area hydration is not tied to a party copy")

    stress = manifest.get("stress_world")
    if (
        not isinstance(stress, dict)
        or type(stress.get("item_count")) is not int
        or stress.get("item_count") != STRESS_ITEM_COUNT
    ):
        raise ValueError("corpus stress world must declare exactly 10000 items")
    stress_path = _manifest_path(root, stress.get("world_source"))
    if _count_items(stress_path.read_text(encoding="utf-8")) != STRESS_ITEM_COUNT:
        raise ValueError("synthetic stress world does not contain exactly 10000 items")
    if stress.get("seed_identity") != "synthetic-stress-world-v1":
        raise ValueError("synthetic stress world seed identity is invalid")

    if manifest.get("latency_budget_ms_p50_p95") != _LATENCY_BUDGET_MS_P50_P95:
        raise ValueError("corpus latency budget differs from the ratified values")
    frozen_method_payload = _verify_frozen_method(root, manifest)

    measurement_status = manifest.get("measurement_status")
    measurement_report_value = manifest.get("measurement_report")
    if measurement_report_value is None:
        if measurement_status != "NOT_STARTED":
            raise ValueError("measurement status requires a report artifact")
    else:
        if measurement_status not in ("COMPLETE", "BUDGET_MISS"):
            raise ValueError("measurement report has an invalid manifest status")
        measurement_report_path = _manifest_path(root, measurement_report_value)
        measurement_report = _read_json(measurement_report_path)
        frozen_record = manifest.get("frozen_method")
        if (
            frozen_method_payload is None
            or not isinstance(frozen_record, dict)
            or measurement_report.get("status") != measurement_status
            or measurement_report.get("frozen_method_sha256")
            != frozen_record.get("sha256")
        ):
            raise ValueError("measurement report provenance differs from the manifest")

    smoke_report_path = manifest.get("smoke_report")
    if smoke_report_path is not None:
        report_path = _manifest_path(root, smoke_report_path)
        report = _read_json(report_path)
        if report.get("status") != "passed":
            raise ValueError("corpus smoke report is not marked passed")
    _verify_replay_reports(root, manifest)
    _verify_gap_report(root, manifest)
    _verify_run_report(root, manifest)
    return manifest


def _host_platform() -> str:
    system_name = platform.system().lower()
    if system_name == "darwin":
        system_name = "darwin"
    elif system_name == "linux":
        system_name = "linux"
    else:
        return "%s/%s" % (system_name, platform.machine().lower())
    machine_name = platform.machine().lower()
    architecture = {
        "aarch64": "arm64",
        "arm64": "arm64",
        "x86_64": "amd64",
        "amd64": "amd64",
    }.get(machine_name, machine_name)
    return "%s/%s" % (system_name, architecture)


def _parse_sha256sums(path: Path) -> Dict[str, str]:
    entries = {}
    try:
        lines = path.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeError) as exc:
        raise ValueError("cannot read published SHA256SUMS file") from exc
    for line in lines:
        parts = line.split()
        if len(parts) != 2:
            continue
        digest, filename = parts
        filename = filename.lstrip("*")
        if not _SHA256_PATTERN.fullmatch(digest):
            raise ValueError("invalid digest in published SHA256SUMS")
        if filename in entries:
            raise ValueError("duplicate entry in published SHA256SUMS: %s" % filename)
        entries[filename] = digest
    return entries


def _verified_engine(engine_value: str | Path) -> Dict[str, Any]:
    engine_path = Path(engine_value)
    if not engine_path.is_absolute():
        engine_path = PROJECT_ROOT / engine_path
    if engine_path.is_symlink():
        raise ValueError("engine path must not be a symlink")
    engine_path = _contained_path(engine_path, FIRELIGHT_SOURCE_ROOT)
    engine_path = engine_path.resolve(strict=True)
    if (
        not stat.S_ISREG(os.lstat(engine_path).st_mode)
        or not engine_path.name.startswith("firelight-apply-")
        or engine_path.parent.name != "build"
    ):
        raise ValueError("engine must be a file in a local Firelight build directory")
    build_root = engine_path.parent.parent
    sums_path = _contained_path(build_root / "release" / "SHA256SUMS", build_root)
    build_record_path = _contained_path(
        engine_path.parent / "build-record.json", build_root
    )
    if not sums_path.is_file() or not build_record_path.is_file():
        raise ValueError("local engine build is missing release checksums or build record")
    sums_sha256 = _sha256(sums_path)
    if sums_sha256 != RELEASE_SHA256SUMS_SHA256:
        raise ValueError("published Firelight SHA256SUMS asset digest mismatch")
    entries = _parse_sha256sums(sums_path)
    expected_sha256 = entries.get(engine_path.name)
    if expected_sha256 is None:
        raise ValueError("published SHA256SUMS has no entry for the requested engine")
    actual_sha256 = _sha256(engine_path)
    if actual_sha256 != expected_sha256:
        raise ValueError("local Firelight engine checksum does not match SHA256SUMS")

    build_record = _read_json(build_record_path)
    if build_record.get("source_commit") != FIRELIGHT_COMMIT:
        raise ValueError("local Firelight build does not record the pinned source commit")
    if build_record.get("platform") != _host_platform():
        raise ValueError("local Firelight build platform does not match this host")
    outputs = build_record.get("outputs")
    if not isinstance(outputs, list):
        raise ValueError("local Firelight build record has no output list")
    matching_outputs = [
        entry for entry in outputs
        if isinstance(entry, dict) and entry.get("name") == engine_path.name
    ]
    if len(matching_outputs) != 1:
        raise ValueError("local Firelight build record does not uniquely identify the engine")
    output = matching_outputs[0]
    if (
        output.get("expected_sha256") != expected_sha256
        or output.get("actual_sha256") != actual_sha256
        or output.get("comparison") != "MATCH"
    ):
        raise ValueError("local build record does not agree with verified engine checksums")
    return {
        "engine_name": engine_path.name,
        "engine_sha256": actual_sha256,
        "release_sha256sums_sha256": sums_sha256,
        "source_commit": FIRELIGHT_COMMIT,
        "platform": build_record["platform"],
        "build_root": build_root,
        "engine_path": engine_path,
    }


def _validated_engine_path(path: str | Path, run_dir: str | Path) -> Path:
    """Validate a staged apply engine against its copied build record and sums."""
    root = _run_directory(run_dir).resolve(strict=True)
    project_tmp = (PROJECT_ROOT / "tmp").resolve(strict=True)
    run_build = root / "build"
    if run_build.is_symlink() or not run_build.is_dir():
        raise ValueError("verified run is missing its regular build directory")

    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    if candidate.is_symlink():
        raise ValueError("engine path must not be a symlink")
    _contained_path(candidate, run_build)
    resolved = candidate.resolve(strict=True)
    _contained_path(resolved, project_tmp)
    _contained_path(resolved, run_build)
    if not stat.S_ISREG(os.lstat(resolved).st_mode):
        raise ValueError("engine path must be a regular non-symlink file")
    if resolved.parent.name != "build" or not resolved.name.startswith(
        "firelight-apply-"
    ):
        raise ValueError("engine must be a staged Firelight apply build")

    staged_root = resolved.parent.parent
    _contained_path(staged_root, run_build)
    sums_path = _contained_path(
        staged_root / "release" / "SHA256SUMS", staged_root
    )
    build_record_path = _contained_path(
        resolved.parent / "build-record.json", staged_root
    )
    if not sums_path.is_file() or not build_record_path.is_file():
        raise ValueError("staged engine is missing build verification records")
    sums_sha256 = _sha256(sums_path)
    if sums_sha256 != RELEASE_SHA256SUMS_SHA256:
        raise ValueError("staged engine SHA256SUMS digest mismatch")
    expected_sha256 = _parse_sha256sums(sums_path).get(resolved.name)
    actual_sha256 = _sha256(resolved)
    if expected_sha256 is None or actual_sha256 != expected_sha256:
        raise ValueError("staged engine checksum does not match SHA256SUMS")

    build_record = _read_json(build_record_path)
    if (
        build_record.get("source_commit") != FIRELIGHT_COMMIT
        or build_record.get("platform") != _host_platform()
    ):
        raise ValueError("staged engine build provenance is not approved")
    outputs = build_record.get("outputs")
    matching_outputs = [
        entry for entry in outputs
        if isinstance(entry, dict) and entry.get("name") == resolved.name
    ] if isinstance(outputs, list) else []
    if len(matching_outputs) != 1:
        raise ValueError("staged build record does not uniquely identify the engine")
    output = matching_outputs[0]
    if (
        output.get("expected_sha256") != expected_sha256
        or output.get("actual_sha256") != actual_sha256
        or output.get("comparison") != "MATCH"
    ):
        raise ValueError("staged build record does not match verified engine hashes")
    return resolved


@contextmanager
def _staged_engine_for_run(
    engine_info: Mapping[str, Any], run_dir: str | Path
) -> Iterator[Dict[str, Any]]:
    """Copy one already-verified build into a disposable run-local build dir."""
    root = _run_directory(run_dir)
    verify_corpus(root)
    source_info = _verified_engine(engine_info["engine_path"])
    for key in (
        "engine_name",
        "engine_sha256",
        "release_sha256sums_sha256",
        "source_commit",
        "platform",
    ):
        if engine_info.get(key) != source_info[key]:
            raise ValueError("verified engine metadata changed before staging")

    run_build = root / "build"
    if run_build.is_symlink():
        raise ValueError("run build directory must not be a symlink")
    run_build.mkdir(parents=True, exist_ok=True)
    run_build = _contained_path(run_build, root)
    source_build_dir = source_info["engine_path"].parent
    source_build_root = source_info["build_root"]

    with tempfile.TemporaryDirectory(
        prefix=".firelight-build-", dir=str(run_build)
    ) as temporary_directory:
        staged_root = Path(temporary_directory)
        staged_build_dir = staged_root / "build"
        staged_release_dir = staged_root / "release"
        staged_build_dir.mkdir()
        staged_release_dir.mkdir()
        staged_engine = staged_build_dir / source_info["engine_name"]
        shutil.copy2(source_info["engine_path"], staged_engine)
        shutil.copy2(
            source_build_dir / "build-record.json",
            staged_build_dir / "build-record.json",
        )
        shutil.copy2(
            source_build_root / "release" / "SHA256SUMS",
            staged_release_dir / "SHA256SUMS",
        )
        run_engine_info = dict(source_info)
        run_engine_info["engine_path"] = _validated_engine_path(
            staged_engine, root
        )
        yield run_engine_info


def _run_engine(
    argv: List[str],
    run_dir: str | Path,
    *,
    input_text: str,
    timeout: int = 90,
) -> subprocess.CompletedProcess[str]:
    """Run only a checksum-verified run-local engine with a fixed environment."""
    if not isinstance(argv, list):
        raise TypeError("engine argv must be a list")
    if not argv or any(type(argument) is not str for argument in argv):
        raise ValueError("engine argv must contain only strings and an engine path")
    if any(
        "\0" in argument or "\n" in argument or "\r" in argument
        for argument in argv
    ):
        raise ValueError("engine argv must not contain NUL or newline characters")
    if type(timeout) is not int or timeout < 1:
        raise ValueError("engine timeout must be a positive integer")
    if len(argv) != 1:
        if argv[1].startswith("-"):
            raise ValueError("engine argv contains an unapproved flag")
        raise ValueError("engine argv contains an unapproved subcommand or path")

    root = _run_directory(run_dir).resolve(strict=True)
    engine_path = _validated_engine_path(argv[0], root)
    return subprocess.run(
        [str(engine_path)],
        input=input_text,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(root),
        env=_scrubbed_environment(root),
        timeout=timeout,
        check=False,
        shell=False,
    )


def smoke_corpus(run_dir: str | Path, engine: str | Path) -> Dict[str, Any]:
    """Execute three read-only world-build smoke calls with no inherited env."""
    root = _run_directory(run_dir)
    manifest = verify_corpus(root)
    engine_info = _verified_engine(engine)
    if manifest.get("smoke_report"):
        raise ValueError("corpus already has a smoke report; preserve this run unchanged")

    worlds = []
    for entry in manifest["party_shapes"]:
        worlds.append({
            "shape": "party-%d" % entry["party_size"],
            "world_source": entry["world_source"],
        })
    worlds.append({
        "shape": "stress-10000",
        "world_source": manifest["stress_world"]["world_source"],
    })
    environment = _scrubbed_environment(root)
    observations = []
    for world in worlds:
        world_path = _manifest_path(root, world["world_source"])
        request = {
            "world": world_path.read_text(encoding="utf-8"),
            "world_name": world["world_source"],
        }
        try:
            with _staged_engine_for_run(engine_info, root) as run_engine_info:
                completed = _run_engine(
                    [str(run_engine_info["engine_path"])],
                    root,
                    input_text=json.dumps(
                        request, ensure_ascii=True, separators=(",", ":")
                    ),
                    timeout=90,
                )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Firelight smoke call timed out for %s" % world["shape"]) from exc
        if completed.returncode != 0:
            raise RuntimeError(
                "Firelight smoke call failed for %s (exit %d): %s" % (
                    world["shape"], completed.returncode, completed.stderr[:500]
                )
            )
        try:
            response = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "Firelight smoke call returned invalid JSON for %s" % world["shape"]
            ) from exc
        if (
            not isinstance(response, dict)
            or response.get("ok") is not True
            or response.get("phase") != "ready"
            or not isinstance(response.get("checkpoint"), dict)
        ):
            detail = response.get("error", "") if isinstance(response, dict) else ""
            raise RuntimeError(
                "Firelight smoke call did not build %s: %s" % (world["shape"], detail)
            )
        observations.append({
            "shape": world["shape"],
            "world_source": world["world_source"],
            "status": "passed",
            "phase": response["phase"],
            "revision": response.get("revision"),
            "checkpoint_returned": True,
            "response_sha256": hashlib.sha256(
                completed.stdout.encode("utf-8")
            ).hexdigest(),
        })

    report = {
        "schema_version": 1,
        "status": "passed",
        "engine_name": engine_info["engine_name"],
        "engine_sha256": engine_info["engine_sha256"],
        "release_sha256sums_sha256": engine_info["release_sha256sums_sha256"],
        "source_commit": engine_info["source_commit"],
        "platform": engine_info["platform"],
        "execution_cwd": ".",
        "environment_scrubbed": True,
        "environment_variables": sorted(environment),
        "calls": observations,
    }
    report_path = root / "smoke-report.json"
    _write_json(report_path, report)
    manifest["smoke_report"] = "smoke-report.json"
    manifest["artifact_sha256"]["smoke-report.json"] = _sha256(report_path)
    _write_json(root / "manifest.json", manifest)
    verify_corpus(root)
    return report


def freeze_method(
    run_dir: str | Path, sample_count: int, warmup_count: int
) -> Dict[str, Any]:
    """Write and pin the owner-ratified method once; never replace its file."""
    sample_count = _positive_count(sample_count, "sample count")
    warmup_count = _positive_count(warmup_count, "warm-up count", allow_zero=True)
    root = _run_directory(run_dir)
    manifest = verify_corpus(root)
    if manifest.get("measurement_status") != "NOT_STARTED":
        raise ValueError("cannot freeze a method after measurement has started")
    if manifest.get("sampling_method") != _UNFROZEN_SAMPLING_METHOD:
        raise FileExistsError("refusing to overwrite the frozen sampling method")

    method_path = _manifest_path(root, "frozen-method.json")
    if method_path.exists() or method_path.is_symlink():
        raise FileExistsError("refusing to overwrite existing frozen-method.json")
    payload: Dict[str, Any] = {
        "schema_version": 1,
        "run_id": root.name,
        "sample_count": sample_count,
        "warmup_count": warmup_count,
        "frozen_at_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        ),
        "budget_ms_p50_p95": _copy_latency_budget(),
        "percentile_method": "nearest-rank",
    }
    method_sha256 = hashlib.sha256(_json_bytes(payload)).hexdigest()
    payload["method_sha256"] = method_sha256
    _write_json_once(method_path, payload)
    file_sha256 = _sha256(method_path)

    updated_manifest = dict(manifest)
    updated_artifacts = dict(manifest["artifact_sha256"])
    updated_artifacts["frozen-method.json"] = file_sha256
    updated_manifest["artifact_sha256"] = updated_artifacts
    updated_manifest["frozen_method"] = {
        "path": "frozen-method.json",
        "sha256": file_sha256,
    }
    updated_manifest["sampling_method"] = {
        "status": "FROZEN",
        "sample_count": sample_count,
        "warmup_count": warmup_count,
        "frozen": True,
        "frozen_at_utc": payload["frozen_at_utc"],
        "method_sha256": method_sha256,
    }
    _write_json(root / "manifest.json", updated_manifest)
    verify_corpus(root)
    return updated_manifest


def verify_corpus_for_measurement(run_dir: str | Path) -> Dict[str, Any]:
    """Verify that a corpus has an intact frozen method and is ready to measure."""
    root = _run_directory(run_dir)
    manifest = verify_corpus(root)
    if _verify_frozen_method(root, manifest) is None:
        raise ValueError(
            "measurement requires frozen-method.json; freeze the ratified method first"
        )
    if manifest.get("measurement_status") != "NOT_STARTED":
        raise ValueError("measurement has already been recorded for this corpus")
    return manifest


def _scrubbed_environment(root: Path) -> Dict[str, str]:
    return {
        "HOME": str(root),
        "TMPDIR": str(root),
        "LANG": "C",
        "LC_ALL": "C",
    }


def _percentile_nearest_rank(values: Sequence[int], percentile: int) -> int:
    if not values:
        raise ValueError("percentile requires at least one sample")
    if type(percentile) is not int or percentile < 1 or percentile > 100:
        raise ValueError("percentile must be an integer from 1 through 100")
    rank = int(math.ceil((percentile / 100.0) * len(values)))
    return sorted(values)[rank - 1]


def _run_measured_call(
    root: Path,
    engine_info: Mapping[str, Any],
    world_name: str,
    project_world: Callable[[], Tuple[str, int]],
) -> Dict[str, Any]:
    """Time one projection, one engine transaction, and disposable host writes."""
    total_started_ns = time.perf_counter_ns()
    projection_started_ns = total_started_ns
    world_source, item_count = project_world()
    source_bytes = world_source.encode("utf-8")
    projection_ns = time.perf_counter_ns() - projection_started_ns

    process_started_ns = time.perf_counter_ns()
    request_text = json.dumps(
        {"world": world_source, "world_name": world_name},
        ensure_ascii=True,
        separators=(",", ":"),
    )
    try:
        completed = _run_engine(
            [str(engine_info["engine_path"])],
            root,
            input_text=request_text,
            timeout=90,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Firelight measurement call timed out for %s" % world_name) from exc
    if completed.returncode != 0:
        raise RuntimeError(
            "Firelight measurement call failed for %s (exit %d): %s" % (
                world_name, completed.returncode, completed.stderr[:500]
            )
        )
    try:
        response = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "Firelight measurement call returned invalid JSON for %s" % world_name
        ) from exc
    if (
        not isinstance(response, dict)
        or response.get("ok") is not True
        or response.get("phase") != "ready"
        or not isinstance(response.get("checkpoint"), dict)
    ):
        detail = response.get("error", "") if isinstance(response, dict) else ""
        raise RuntimeError(
            "Firelight measurement call did not build %s: %s" % (world_name, detail)
        )
    process_call_ns = time.perf_counter_ns() - process_started_ns

    writeback_started_ns = time.perf_counter_ns()
    with tempfile.TemporaryDirectory(
        prefix=".firelight-measure-writeback-", dir=str(root)
    ) as temporary_directory:
        writeback_root = Path(temporary_directory)
        checkpoint_path = writeback_root / "canonical-checkpoint.json"
        _write_json(checkpoint_path, response["checkpoint"])
        document_payload = {
            "world_name": world_name,
            "phase": response["phase"],
            "revision": response.get("revision"),
            "checkpoint_path": checkpoint_path.name,
        }
        _write_text(
            writeback_root / "document.json",
            json.dumps(document_payload, ensure_ascii=True, indent=2, sort_keys=True)
            + "\n",
        )
    writeback_document_ns = time.perf_counter_ns() - writeback_started_ns
    total_ns = time.perf_counter_ns() - total_started_ns
    return {
        "timings_ns": {
            "projection": projection_ns,
            "process_call": process_call_ns,
            "writeback_document": writeback_document_ns,
            "total": total_ns,
        },
        "item_count": item_count,
        "world_source_size_utf8_bytes": len(source_bytes),
        "world_source_sha256": hashlib.sha256(source_bytes).hexdigest(),
    }


def _summarize_stage(
    stage: str, samples_ns: Sequence[int], budget: Sequence[int]
) -> Dict[str, Any]:
    p50_ns = _percentile_nearest_rank(samples_ns, 50)
    p95_ns = _percentile_nearest_rank(samples_ns, 95)
    p50_ms = round(p50_ns / 1_000_000.0, 3)
    p95_ms = round(p95_ns / 1_000_000.0, 3)
    within_budget = (
        p50_ns <= budget[0] * 1_000_000
        and p95_ns <= budget[1] * 1_000_000
    )
    return {
        "sample_count": len(samples_ns),
        "p50_ms": p50_ms,
        "p95_ms": p95_ms,
        "p50_ns": p50_ns,
        "p95_ns": p95_ns,
        "budget_p50_ms": budget[0],
        "budget_p95_ms": budget[1],
        "within_budget": within_budget,
        "disposition": "WITHIN_BUDGET" if within_budget else "BUDGET_MISS",
    }


def _measurement_worlds(
    root: Path, manifest: Mapping[str, Any]
) -> List[Dict[str, Any]]:
    worlds = []
    for shape in manifest["party_shapes"]:
        capture_copy = _manifest_path(root, shape["capture_copy"])
        module_dir = _manifest_path(
            root, "%s/modules/Capture_Arena" % shape["capture_copy"]
        )
        reference = _capture_reference(module_dir)
        party_names = tuple(shape["party_names"])

        def project_party(
            party_root: Path = capture_copy,
            capture_reference: Mapping[str, str] = reference,
            roster: Sequence[str] = party_names,
        ) -> Tuple[str, int]:
            return _party_world_source(party_root, capture_reference, roster)

        worlds.append({
            "shape": "party-%d" % shape["party_size"],
            "party_size": shape["party_size"],
            "world_source": shape["world_source"],
            "expected_item_count": shape["item_count"],
            "project_world": project_party,
        })

    def project_stress() -> Tuple[str, int]:
        return _stress_world_source(), STRESS_ITEM_COUNT

    worlds.append({
        "shape": "stress-10000",
        "party_size": None,
        "world_source": manifest["stress_world"]["world_source"],
        "expected_item_count": STRESS_ITEM_COUNT,
        "project_world": project_stress,
    })
    return worlds


def measure_corpus(run_dir: str | Path, engine: str | Path) -> Dict[str, Any]:
    """Measure the frozen corpus method without relaxing its ratified budget."""
    root = _run_directory(run_dir)
    manifest = verify_corpus_for_measurement(root)
    method = _verify_frozen_method(root, manifest)
    if method is None:
        raise ValueError("measurement requires an intact frozen method")
    engine_info = _verified_engine(engine)
    with _staged_engine_for_run(engine_info, root) as run_engine_info:
        report = _measure_verified_corpus(
            root, manifest, method, engine_info, run_engine_info
        )
    report_path = _manifest_path(root, "measurement-report.json")
    _write_json_once(report_path, report)
    updated_manifest = dict(manifest)
    updated_artifacts = dict(manifest["artifact_sha256"])
    updated_artifacts["measurement-report.json"] = _sha256(report_path)
    updated_manifest["artifact_sha256"] = updated_artifacts
    updated_manifest["measurement_report"] = "measurement-report.json"
    updated_manifest["measurement_status"] = report["status"]
    _write_json(root / "manifest.json", updated_manifest)
    verify_corpus(root)
    return report


def _measure_verified_corpus(
    root: Path,
    manifest: Mapping[str, Any],
    method: Mapping[str, Any],
    engine_info: Mapping[str, Any],
    run_engine_info: Mapping[str, Any],
) -> Dict[str, Any]:
    """Measure a verified corpus using one staged run-local engine copy."""
    method_file_sha256 = manifest["frozen_method"]["sha256"]
    sample_count = method["sample_count"]
    warmup_count = method["warmup_count"]
    max_calls_per_turn = _LATENCY_BUDGET_MS_P50_P95[
        "max_engine_calls_per_player_turn_outside_combat"
    ]
    measurement_started = datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    results = []
    every_world_within_budget = True
    for world in _measurement_worlds(root, manifest):
        stage_samples: Dict[str, List[int]] = {
            "projection": [],
            "process_call": [],
            "writeback_document": [],
            "total": [],
        }
        sample_rows = []
        source_identity = None
        total_engine_calls = 0
        total_turns = sample_count + warmup_count
        calls_per_turn = 1
        if calls_per_turn > max_calls_per_turn:
            raise ValueError("measurement turn model exceeds the ratified engine-call limit")
        for call_index in range(total_turns):
            observation = _run_measured_call(
                root,
                run_engine_info,
                world["world_source"],
                world["project_world"],
            )
            total_engine_calls += 1
            if observation["item_count"] != world["expected_item_count"]:
                raise ValueError(
                    "projected item count changed for %s" % world["shape"]
                )
            identity = (
                observation["world_source_size_utf8_bytes"],
                observation["world_source_sha256"],
            )
            if source_identity is None:
                source_identity = identity
            elif source_identity != identity:
                raise ValueError("projected world source changed between samples")
            if call_index < warmup_count:
                continue
            timing = observation["timings_ns"]
            sample_rows.append({
                "sample": call_index - warmup_count + 1,
                "projection_ns": timing["projection"],
                "process_call_ns": timing["process_call"],
                "writeback_document_ns": timing["writeback_document"],
                "total_ns": timing["total"],
            })
            for stage in stage_samples:
                stage_samples[stage].append(timing[stage])

        latency = {
            stage: _summarize_stage(
                stage, values, _LATENCY_BUDGET_MS_P50_P95[stage]
            )
            for stage, values in stage_samples.items()
        }
        within_budget = all(
            summary["within_budget"] for summary in latency.values()
        )
        every_world_within_budget = every_world_within_budget and within_budget
        results.append({
            "shape": world["shape"],
            "party_size": world["party_size"],
            "world_source": world["world_source"],
            "item_count": world["expected_item_count"],
            "projected_source_size_utf8_bytes": source_identity[0],
            "projected_source_sha256": source_identity[1],
            "sample_count": sample_count,
            "warmup_count": warmup_count,
            "engine_call_count": total_engine_calls,
            "turn_call_check": {
                "model": (
                    "one engine call per synthetic non-combat turn; "
                    "no retries or correction calls"
                ),
                "turn_count": total_turns,
                "engine_call_count": total_engine_calls,
                "calls_per_turn": calls_per_turn,
                "maximum_calls_per_turn": max_calls_per_turn,
                "status": "PASS" if total_engine_calls == total_turns else "FAIL",
            },
            "latency_ms": latency,
            "sample_timings_ns": sample_rows,
            "within_budget": within_budget,
        })

    status = "COMPLETE" if every_world_within_budget else "BUDGET_MISS"
    report = {
        "schema_version": 1,
        "status": status,
        "run_id": root.name,
        "measurement_started_at_utc": measurement_started,
        "measurement_completed_at_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        ),
        "host": {
            "platform": _host_platform(),
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "environment_scrubbed": True,
        "environment_variables": ["HOME", "LANG", "LC_ALL", "TMPDIR"],
        "frozen_method_sha256": method_file_sha256,
        "engine": {
            "name": engine_info["engine_name"],
            "path": Path(engine_info["engine_path"]).relative_to(
                PROJECT_ROOT
            ).as_posix(),
            "sha256": engine_info["engine_sha256"],
            "release_sha256sums_sha256": engine_info[
                "release_sha256sums_sha256"
            ],
            "source_commit": engine_info["source_commit"],
            "platform": engine_info["platform"],
        },
        "frozen_method": {
            "path": "frozen-method.json",
            "sha256": method_file_sha256,
            "method_sha256": method["method_sha256"],
            "frozen_at_utc": method["frozen_at_utc"],
            "sample_count": sample_count,
            "warmup_count": warmup_count,
            "percentile_method": method["percentile_method"],
        },
        "budget_ms_p50_p95": _copy_latency_budget(),
        "worlds": results,
        "budget_comparison": {
            "status": "WITHIN_BUDGET" if every_world_within_budget else "BUDGET_MISS",
            "within_budget": every_world_within_budget,
            "misses": [
                {
                    "shape": world["shape"],
                    "stage": stage,
                    "observed_p50_ms": summary["p50_ms"],
                    "observed_p50_ns": summary["p50_ns"],
                    "budget_p50_ms": summary["budget_p50_ms"],
                    "observed_p95_ms": summary["p95_ms"],
                    "observed_p95_ns": summary["p95_ns"],
                    "budget_p95_ms": summary["budget_p95_ms"],
                }
                for world in results
                for stage, summary in world["latency_ms"].items()
                if not summary["within_budget"]
            ],
        },
    }

    return report


def _resolve_replay_session(session_value: str | Path) -> Tuple[str, int, Path]:
    """Resolve only one of the two explicitly approved baseline directories."""
    candidate = Path(session_value)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    candidate = _contained_path(candidate, BASELINE_SOURCE_ROOT)
    for party_size, source_id in BASELINE_IDS.items():
        approved_path = _contained_path(
            BASELINE_SOURCE_ROOT / source_id, BASELINE_SOURCE_ROOT
        )
        if candidate == approved_path:
            return source_id, party_size, approved_path
    raise ValueError("replay source is not an approved FR-12 baseline directory")


def _verify_artifact_inventory(
    root: Path, artifact_hashes: Mapping[str, Any], source_id: str
) -> Dict[str, str]:
    """Verify every source artifact path, checksum, and the complete file set."""
    if not isinstance(artifact_hashes, dict) or not artifact_hashes:
        raise ValueError("FR-12 baseline manifest has no artifact hashes: %s" % source_id)
    verified: Dict[str, str] = {}
    for relative_name, expected_hash in artifact_hashes.items():
        path = _manifest_path(root, relative_name)
        if (
            not isinstance(expected_hash, str)
            or not _SHA256_PATTERN.fullmatch(expected_hash)
        ):
            raise ValueError("invalid FR-12 artifact checksum: %s" % relative_name)
        if not path.is_file() or _sha256(path) != expected_hash:
            raise ValueError(
                "FR-12 baseline checksum mismatch: %s/%s" % (
                    source_id, relative_name
                )
            )
        verified[relative_name] = expected_hash
    actual = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != "manifest.json"
    }
    if actual != set(verified):
        raise ValueError("FR-12 baseline manifest file set does not match: %s" % source_id)
    return dict(sorted(verified.items()))


def _baseline_replay_inputs(
    run_root: Path,
    corpus_manifest: Mapping[str, Any],
    source_id: str,
    party_size: int,
    source_root: Path,
) -> Dict[str, Any]:
    """Validate the approved source and its run-local disposable copy."""
    source_manifest_path = _contained_path(
        source_root / "manifest.json", source_root
    )
    source_manifest = _read_json(source_manifest_path)
    source_hashes = _verify_artifact_inventory(
        source_root, source_manifest.get("artifact_sha256"), source_id
    )
    source_manifest_sha256 = _sha256(source_manifest_path)

    copied_entry = next(
        (
            item for item in corpus_manifest.get("baseline_sources", [])
            if isinstance(item, dict)
            and item.get("source_id") == source_id
            and item.get("party_size") == party_size
        ),
        None,
    )
    if not isinstance(copied_entry, dict):
        raise ValueError("corpus does not contain the approved FR-12 baseline copy")
    copy_root = _manifest_path(run_root, copied_entry.get("copy_root"))
    copy_manifest_path = _manifest_path(
        run_root, "%s/manifest.json" % copied_entry["copy_root"]
    )
    copy_manifest = _read_json(copy_manifest_path)
    copy_hashes = _verify_artifact_inventory(
        copy_root, copy_manifest.get("artifact_sha256"), source_id
    )
    if (
        _sha256(copy_manifest_path) != source_manifest_sha256
        or copy_hashes != source_hashes
        or copied_entry.get("manifest_sha256") != source_manifest_sha256
        or copied_entry.get("artifact_sha256") != source_hashes
    ):
        raise ValueError("disposable FR-12 baseline copy differs from its approved source")

    artifact_records = source_manifest.get("artifacts")
    if not isinstance(artifact_records, dict):
        raise ValueError("FR-12 baseline manifest has no artifact map")
    before_path = artifact_records.get("before_snapshot")
    after_path = artifact_records.get("after_snapshot")
    step_paths = artifact_records.get("step_snapshots")
    checks_path = artifact_records.get("checks")
    trace_path = artifact_records.get("trace")
    if (
        not isinstance(before_path, str)
        or not isinstance(after_path, str)
        or not isinstance(step_paths, list)
        or len(step_paths) % 2
        or not isinstance(checks_path, str)
        or not isinstance(trace_path, str)
    ):
        raise ValueError("FR-12 baseline manifest has incomplete replay evidence paths")
    ordered_paths = [before_path, *step_paths, after_path]
    for relative_name in ordered_paths + [checks_path, trace_path]:
        if relative_name not in source_hashes:
            raise ValueError("FR-12 replay evidence is not checksum-pinned: %s" % relative_name)

    checks = _read_json(_manifest_path(copy_root, checks_path))
    check_rows = checks.get("checks")
    if not isinstance(check_rows, list):
        raise ValueError("FR-12 checks artifact has no checks array")
    required_checks = [
        row for row in check_rows
        if isinstance(row, dict) and row.get("required") is True
    ]
    if not required_checks or any(row.get("status") != "PASS" for row in required_checks):
        raise ValueError("FR-12 baseline has a missing or failed required check")

    trace_events = []
    trace_file = _manifest_path(copy_root, trace_path)
    try:
        trace_lines = trace_file.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise ValueError("cannot read checksum-verified FR-12 trace") from exc
    for line_number, line in enumerate(trace_lines, start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                "invalid JSON in FR-12 trace at line %d" % line_number
            ) from exc
        if not isinstance(event, dict) or not isinstance(event.get("event_type"), str):
            raise ValueError("FR-12 trace event is missing its type")
        trace_events.append(event)

    snapshots: Dict[str, Dict[str, Any]] = {}
    for relative_name in ordered_paths:
        snapshot_path = _manifest_path(copy_root, relative_name)
        snapshots[relative_name] = _read_json(snapshot_path)
    return {
        "source_id": source_id,
        "party_size": party_size,
        "source_path": "tmp/baseline-inputs/%s" % source_id,
        "copy_root": copied_entry["copy_root"],
        "source_manifest_sha256": source_manifest_sha256,
        "artifact_sha256": source_hashes,
        "read_artifact_sha256": {
            relative_name: source_hashes[relative_name]
            for relative_name in sorted(
                set(ordered_paths + [checks_path, trace_path])
            )
        },
        "before_snapshot": before_path,
        "after_snapshot": after_path,
        "step_snapshots": step_paths,
        "checks_path": checks_path,
        "trace_path": trace_path,
        "checks": checks,
        "trace_events": trace_events,
        "snapshots": snapshots,
    }


def _snapshot_replay_facts(snapshot: Mapping[str, Any]) -> Dict[Tuple[str, ...], Any]:
    """Project only canonical party inventory and resource facts from a snapshot."""
    records = snapshot.get("records")
    projection = snapshot.get("mechanical_projection")
    if not isinstance(records, dict) or not isinstance(projection, dict):
        raise ValueError("FR-12 snapshot is missing canonical records or projection")
    tracker = records.get("party_tracker.json")
    party_names = tracker.get("partyMembers") if isinstance(tracker, dict) else None
    projection_names = projection.get("partyMembers")
    if (
        not isinstance(party_names, list)
        or not party_names
        or party_names != projection_names
    ):
        raise ValueError("FR-12 snapshot party roster is missing or inconsistent")

    projection_characters = projection.get("characters")
    if not isinstance(projection_characters, dict):
        raise ValueError("FR-12 snapshot mechanical character projection is missing")
    facts: Dict[Tuple[str, ...], Any] = {}

    def add_resource(
        character_name: str, resource_path: str, value: Any
    ) -> None:
        if isinstance(value, bool) or not isinstance(value, int):
            facts[("opaque", character_name, resource_path)] = value
            return
        facts[("resource", character_name, resource_path)] = value

    def flatten_resource_state(
        character_name: str, value: Any, path: Tuple[str, ...]
    ) -> None:
        if isinstance(value, dict):
            for key in sorted(value):
                flatten_resource_state(
                    character_name, value[key], path + (str(key),)
                )
        elif isinstance(value, int) and not isinstance(value, bool):
            add_resource(
                character_name, "resource_state." + ".".join(path), value
            )
        elif isinstance(value, list):
            if value:
                facts[("opaque", character_name, "resource_state." + ".".join(path))] = value
        else:
            facts[("opaque", character_name, "resource_state." + ".".join(path))] = value

    def add_inventory_rows(
        character_name: str,
        character_id: str,
        field_name: str,
        value: Any,
    ) -> None:
        if value in (None, []):
            return
        if not isinstance(value, list):
            facts[("opaque", character_name, field_name)] = value
            return
        seen_item_ids = set()
        for index, row in enumerate(value):
            if not isinstance(row, dict):
                facts[("opaque", character_name, "%s.%d" % (field_name, index))] = row
                continue
            item_id = row.get("item_id") or row.get("id")
            owner_id = row.get("owner_id") or row.get("owner") or character_id
            name = row.get("item_name") or row.get("name")
            quantity = row.get("quantity", 1)
            if (
                not isinstance(item_id, str)
                or not item_id
                or not isinstance(owner_id, str)
                or not owner_id
                or not isinstance(name, str)
                or not name.strip()
                or isinstance(quantity, bool)
                or not isinstance(quantity, int)
                or quantity < 0
                or item_id in seen_item_ids
            ):
                facts[("opaque", character_name, "%s.%d" % (field_name, index))] = row
                continue
            seen_item_ids.add(item_id)
            facts[("inventory", character_name, field_name, item_id)] = {
                "item_id": item_id,
                "owner_id": owner_id,
                "name": name,
                "quantity": quantity,
                "record": row,
            }

    for character_name in party_names:
        if not isinstance(character_name, str) or not character_name.strip():
            raise ValueError("FR-12 snapshot has an invalid party member identity")
        character_key = "characters/%s.json" % character_name.lower().replace(" ", "_")
        record = records.get(character_key)
        projected = projection_characters.get(character_key)
        if not isinstance(record, dict) or not isinstance(projected, dict):
            raise ValueError("FR-12 snapshot is missing a party character record")
        if record.get("character_type") != "player" or record.get("type") != "player":
            raise ValueError("FR-12 party roster contains a non-player character record")
        character_id = "char:%s/%s" % (
            CAPTURE_MODULE_ID, character_name.lower().replace(" ", "_")
        )
        for field_name in (
            "hitPoints",
            "currency",
            "resource_state",
            "experience_points",
        ):
            if field_name in record and field_name in projected:
                if record[field_name] != projected[field_name]:
                    raise ValueError(
                        "FR-12 canonical record differs from mechanical projection: %s" %
                        character_key
                    )
        if "hitPoints" in record:
            add_resource(character_name, "hp", record["hitPoints"])
        currency = record.get("currency")
        if currency is not None:
            if not isinstance(currency, dict):
                facts[("opaque", character_name, "currency")] = currency
            else:
                for currency_name, amount in sorted(currency.items()):
                    add_resource(
                        character_name, "currency." + str(currency_name), amount
                    )
        resource_state = record.get("resource_state")
        if resource_state is not None:
            flatten_resource_state(character_name, resource_state, ())
        if "experience_points" in record:
            add_resource(
                character_name, "experience_points", record["experience_points"]
            )
        elif "experiencePoints" in record:
            add_resource(
                character_name, "experience_points", record["experiencePoints"]
            )
        for field_name in ("inventory", "items", "equipment", "ammunition"):
            if field_name in record:
                add_inventory_rows(
                    character_name, character_id, field_name, record[field_name]
                )
    return facts


def _snapshot_pair_changes(
    before_name: str,
    before: Mapping[str, Any],
    after_name: str,
    after: Mapping[str, Any],
    *,
    replay_step: bool,
) -> List[Dict[str, Any]]:
    """Diff one manifest-ordered snapshot edge; refuse unattributed state jumps."""
    before_facts = _snapshot_replay_facts(before)
    after_facts = _snapshot_replay_facts(after)
    changes = []
    changed_keys = [
        key for key in sorted(set(before_facts) | set(after_facts))
        if before_facts.get(key) != after_facts.get(key)
    ]
    if changed_keys and not replay_step:
        raise ValueError(
            "FR-12 inventory/resource state changed outside a paired step snapshot"
        )
    for key in changed_keys:
        kind = key[0]
        old = before_facts.get(key)
        new = after_facts.get(key)
        if kind == "opaque":
            raise ValueError(
                "FR-12 contains an inventory/resource delta without a safe replay mapping: %s" %
                ".".join(key[1:])
            )
        if kind == "resource":
            if old is None:
                old = 0
            if new is None:
                new = 0
            if (
                isinstance(old, bool)
                or not isinstance(old, int)
                or isinstance(new, bool)
                or not isinstance(new, int)
                or old < 0
                or new < 0
                or old > _MAX_RESOURCE_VALUE
                or new > _MAX_RESOURCE_VALUE
            ):
                raise ValueError("FR-12 resource delta is outside the replayable range")
            if old != new:
                character_name, resource_path = key[1], key[2]
                character_id = "char:%s/%s" % (
                    CAPTURE_MODULE_ID,
                    character_name.lower().replace(" ", "_"),
                )
                changes.append({
                    "kind": "resource",
                    "character_name": character_name,
                    "character_id": character_id,
                    "resource_path": resource_path,
                    "resource": (
                        "hp" if resource_path == "hp"
                        else "g1-replay-" + hashlib.sha256(
                            (character_id + "\0" + resource_path).encode("utf-8")
                        ).hexdigest()[:20]
                    ),
                    "before": old,
                    "after": new,
                    "source_snapshot_before": before_name,
                    "source_snapshot_after": after_name,
                })
            continue

        if kind != "inventory":
            raise ValueError("FR-12 snapshot produced an unknown replay fact")
        character_name, field_name, item_id = key[1], key[2], key[3]
        old_record = old if isinstance(old, dict) else None
        new_record = new if isinstance(new, dict) else None
        reference = new_record or old_record
        if reference is None:
            raise ValueError("FR-12 inventory delta is missing its item identity")
        for immutable_field in ("owner_id", "name"):
            if (
                old_record is not None
                and new_record is not None
                and old_record[immutable_field] != new_record[immutable_field]
            ):
                raise ValueError(
                    "FR-12 inventory identity changed; refusing to infer a transfer"
                )
        old_quantity = old_record["quantity"] if old_record else 0
        new_quantity = new_record["quantity"] if new_record else 0
        if old_quantity != new_quantity:
            changes.append({
                "kind": "inventory",
                "character_name": character_name,
                "character_id": "char:%s/%s" % (
                    CAPTURE_MODULE_ID,
                    character_name.lower().replace(" ", "_"),
                ),
                "field": field_name,
                "item_id": item_id,
                "owner_id": reference["owner_id"],
                "name": reference["name"],
                "before": old_quantity,
                "after": new_quantity,
                "source_snapshot_before": before_name,
                "source_snapshot_after": after_name,
            })
    return changes


def _replay_changes(
    source: Mapping[str, Any]
) -> List[Dict[str, Any]]:
    """Reconcile all ordered snapshots, allowing changes only inside step pairs."""
    before_path = source["before_snapshot"]
    step_paths = source["step_snapshots"]
    after_path = source["after_snapshot"]
    ordered = [before_path, *step_paths, after_path]
    changes = []
    for index in range(len(ordered) - 1):
        current_name = ordered[index]
        next_name = ordered[index + 1]
        is_step_pair = (
            Path(current_name).name.startswith("step-")
            and Path(current_name).name.endswith("-before.json")
            and Path(next_name).name
            == Path(current_name).name.replace("-before.json", "-after.json")
        )
        step_id = (
            Path(current_name).name.removesuffix("-before.json")
            if is_step_pair else None
        )
        edge_changes = _snapshot_pair_changes(
            current_name,
            source["snapshots"][current_name],
            next_name,
            source["snapshots"][next_name],
            replay_step=is_step_pair,
        )
        for change in edge_changes:
            change["step_id"] = step_id
        changes.extend(edge_changes)
    return changes


def _item_declarations(world_source: str) -> Dict[str, Dict[str, Any]]:
    declarations = {}
    for line in world_source.splitlines():
        parsed = _parse_item_line(line)
        if parsed is None:
            continue
        item_literal, name_literal, body = parsed
        try:
            item_id = json.loads(item_literal)
            name = json.loads(name_literal)
        except json.JSONDecodeError as exc:
            raise ValueError("disposable Firelight world has an invalid item literal") from exc
        owner_literal, quantity_value = _parse_item_fields(body)
        owner_id = json.loads(owner_literal) if owner_literal else None
        quantity = quantity_value if quantity_value is not None else 1
        if item_id in declarations:
            raise ValueError("disposable Firelight world repeats an item identity")
        declarations[item_id] = {
            "name": name,
            "owner_id": owner_id,
            "quantity": quantity,
        }
    return declarations


def _replay_actions(
    changes: Sequence[Mapping[str, Any]], world_source: str
) -> List[str]:
    """Translate only observed scalar-resource and stable stock deltas to NQL."""
    declarations = _item_declarations(world_source)
    actions = []
    for change in changes:
        if change.get("kind") == "resource":
            before = change.get("before")
            after = change.get("after")
            if type(before) is not int or type(after) is not int or before == after:
                raise ValueError("replay resource change must have distinct integer values")
            operation = "heal" if after > before else "damage"
            amount = abs(after - before)
            actions.append(
                '%s %s resource %s by %d;' % (
                    operation,
                    _q(str(change["character_id"])),
                    _q(str(change["resource"])),
                    amount,
                )
            )
            continue

        if change.get("kind") != "inventory":
            raise ValueError("replay change has an unsupported kind")
        item_id = str(change["item_id"])
        owner_id = str(change["owner_id"])
        before = change["before"]
        after = change["after"]
        if type(before) is not int or type(after) is not int or before == after:
            raise ValueError("replay inventory change must have distinct integer quantities")
        declaration = declarations.get(item_id)
        if before > 0:
            if (
                declaration is None
                or declaration.get("owner_id") != owner_id
                or declaration.get("quantity") != before
            ):
                raise ValueError(
                    "disposable Firelight item does not match the recorded before quantity"
                )
        elif declaration is not None:
            raise ValueError("new recorded inventory item already exists in Firelight world")

        if before == 0 and after > 0:
            actions.append(
                "create item %s named %s { owner %s; quantity %d; };" % (
                    _q(item_id), _q(str(change["name"])), _q(owner_id), after
                )
            )
        elif after > before:
            actions.append(
                "add %s to %s by %d;" % (
                    _q(item_id), _q(owner_id), after - before
                )
            )
        else:
            actions.append(
                "consume %s from %s by %d;" % (
                    _q(item_id), _q(owner_id), before - after
                )
            )
    return actions


def _augment_replay_world(
    world_source: str, changes: Sequence[Mapping[str, Any]]
) -> str:
    """Declare bounded replay-only scalar resources from their observed starts."""
    resources: Dict[Tuple[str, str], Dict[str, int]] = {}
    for change in changes:
        if change.get("kind") != "resource" or change.get("resource") == "hp":
            continue
        key = (str(change["character_id"]), str(change["resource"]))
        current = resources.get(key)
        before = change["before"]
        after = change["after"]
        if (
            type(before) is not int
            or type(after) is not int
            or before < 0
            or after < 0
            or before > _MAX_RESOURCE_VALUE
            or after > _MAX_RESOURCE_VALUE
        ):
            raise ValueError("replay-only resource is outside the supported range")
        if current is None:
            resources[key] = {"initial": before, "maximum": max(before, after, 1)}
        else:
            current["maximum"] = max(current["maximum"], before, after, 1)

    if not resources:
        return world_source
    lines = world_source.splitlines()
    additions: Dict[int, List[str]] = {}
    for (character_id, resource_name), values in resources.items():
        header = "character %s named " % _q(character_id)
        start_index = next(
            (i for i, line in enumerate(lines) if line.startswith(header)), None
        )
        if start_index is None:
            raise ValueError("replay resource target is not in the disposable world")
        end_index = next(
            (
                i for i in range(start_index + 1, len(lines))
                if lines[i].strip() == "}"
            ),
            None,
        )
        if end_index is None:
            raise ValueError("disposable Firelight character block is incomplete")
        block = "\n".join(lines[start_index:end_index + 1])
        if re.search(r'\bresource %s\s*=' % re.escape(_q(resource_name)), block):
            raise ValueError("replay-only resource collides with a declared resource")
        additions.setdefault(end_index, []).append(
            '  resource %s = %d min 0 max %d;' % (
                _q(resource_name), values["initial"], values["maximum"]
            )
        )
    for index in sorted(additions, reverse=True):
        lines[index:index] = additions[index]
    return "\n".join(lines) + "\n"


def _run_replay_transaction(
    root: Path,
    engine_info: Mapping[str, Any],
    world_source: str | None,
    checkpoint: Mapping[str, Any] | None,
    actions: Sequence[str],
    actor_id: str,
    request_id: str,
) -> Dict[str, Any]:
    """Apply one observed step with the verified engine inside the disposable run."""
    if not actions:
        raise ValueError("cannot invoke Firelight for an empty replay step")
    request: Dict[str, Any] = {
        "actions": "\n".join(actions) + "\n",
        "actor": {"kind": "character", "id": actor_id},
        "request": request_id,
        "expected_revision": (
            checkpoint.get("revision", 0) if checkpoint is not None else 0
        ),
    }
    if checkpoint is None:
        if not isinstance(world_source, str):
            raise ValueError("first replay transaction requires a disposable world source")
        request["world"] = world_source
        request["world_name"] = "fr12-replay/world.nql"
    else:
        request["checkpoint"] = checkpoint
    request_text = json.dumps(request, ensure_ascii=True, separators=(",", ":"))
    try:
        with _staged_engine_for_run(engine_info, root) as run_engine_info:
            completed = _run_engine(
                [str(run_engine_info["engine_path"])],
                root,
                input_text=request_text,
                timeout=90,
            )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Firelight replay timed out") from exc
    if completed.returncode != 0:
        raise RuntimeError(
            "Firelight replay failed (exit %d): %s" % (
                completed.returncode, completed.stderr[:500]
            )
        )
    try:
        response = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Firelight replay returned invalid JSON") from exc
    receipt = response.get("receipt") if isinstance(response, dict) else None
    if (
        not isinstance(response, dict)
        or response.get("ok") is not True
        or response.get("phase") != "executed"
        or not isinstance(response.get("checkpoint"), dict)
        or not isinstance(receipt, dict)
        or not isinstance(receipt.get("events"), list)
    ):
        raise RuntimeError(
            "Firelight did not commit the observed replay step: %s" % (
                response.get("error", "missing receipt") if isinstance(response, dict)
                else "invalid response"
            )
        )
    return {
        "request": request,
        "response": response,
        "response_sha256": hashlib.sha256(
            completed.stdout.encode("utf-8")
        ).hexdigest(),
    }


def replay_session(
    run_dir: str | Path,
    session: str | Path,
    engine: str | Path | None = None,
) -> Dict[str, Any]:
    """Record or replay only changes proven by an approved FR-12 source."""
    root = _run_directory(run_dir)
    corpus_manifest = verify_corpus(root)
    source_id, party_size, source_root = _resolve_replay_session(session)
    source = _baseline_replay_inputs(
        root, corpus_manifest, source_id, party_size, source_root
    )
    changes = _replay_changes(source)
    replay_report_path = "replay_reports/%s.json" % source_id
    existing_record = corpus_manifest.get("replay_reports", {}).get(source_id)
    if existing_record is not None:
        existing_path = _manifest_path(root, replay_report_path)
        existing_report = _read_json(existing_path)
        if (
            existing_report.get("source_manifest_sha256")
            != source["source_manifest_sha256"]
            or existing_report.get("source_artifact_sha256")
            != source["artifact_sha256"]
        ):
            raise ValueError("refusing to replace replay evidence for a changed source")
        return existing_report
    if (root / replay_report_path).exists() or (root / replay_report_path).is_symlink():
        raise ValueError("refusing to overwrite an untracked replay report")

    transactions = []
    replayed_changes = []
    engine_info = None
    if changes:
        if engine is None:
            raise ValueError(
                "replayable FR-12 changes require the checksum-verified --engine build"
            )
        engine_info = _verified_engine(engine)
        shape = next(
            (
                row for row in corpus_manifest.get("party_shapes", [])
                if isinstance(row, dict) and row.get("party_size") == party_size
            ),
            None,
        )
        if not isinstance(shape, dict):
            raise ValueError("disposable corpus is missing the matching party shape")
        world_path = _manifest_path(root, shape.get("world_source"))
        world_source = world_path.read_text(encoding="utf-8")
        world_source_hash = hashlib.sha256(world_source.encode("utf-8")).hexdigest()
        world_source = _augment_replay_world(world_source, changes)

        by_step: Dict[str, List[Dict[str, Any]]] = {}
        for change in changes:
            step_id = change.get("step_id")
            if not isinstance(step_id, str):
                raise ValueError("FR-12 change has no paired step provenance")
            by_step.setdefault(step_id, []).append(change)
        checkpoint = None
        for step_index, step_id in enumerate(sorted(by_step), start=1):
            step_changes = by_step[step_id]
            actions = _replay_actions(step_changes, world_source)
            actor_id = str(step_changes[0]["character_id"])
            request_id = "fr12-replay-%s-%03d-%s" % (
                source_id,
                step_index,
                hashlib.sha256(
                    json.dumps(step_changes, sort_keys=True).encode("utf-8")
                ).hexdigest()[:12],
            )
            transaction = _run_replay_transaction(
                root,
                engine_info,
                world_source if checkpoint is None else None,
                checkpoint,
                actions,
                actor_id,
                request_id,
            )
            checkpoint = transaction["response"]["checkpoint"]
            receipt_events = transaction["response"]["receipt"]["events"]
            transaction_record = {
                "step_id": step_id,
                "request_id": request_id,
                "actions": actions,
                "response_sha256": transaction["response_sha256"],
                "receipt": transaction["response"]["receipt"],
            }
            transactions.append(transaction_record)
            for operation_index, change in enumerate(step_changes):
                observed_events = [
                    event for event in receipt_events
                    if isinstance(event, dict)
                    and event.get("operation") == operation_index
                ]
                if not observed_events:
                    raise RuntimeError(
                        "Firelight receipt omitted replay operation %d" % operation_index
                    )
                replayed_changes.append({
                    **change,
                    "action": actions[operation_index],
                    "engine_observed_events": observed_events,
                })
        engine_record = {
            "name": engine_info["engine_name"],
            "path": Path(engine_info["engine_path"]).relative_to(
                PROJECT_ROOT
            ).as_posix(),
            "sha256": engine_info["engine_sha256"],
            "source_commit": engine_info["source_commit"],
            "platform": engine_info["platform"],
            "release_sha256sums_sha256": engine_info[
                "release_sha256sums_sha256"
            ],
        }
        status = "COMPLETE"
        no_change_message = None
    else:
        world_source_hash = None
        engine_record = None
        status = "NO_REPLAYABLE_CHANGES"
        no_change_message = _NO_REPLAYABLE_CHANGES

    trace_types: Dict[str, int] = {}
    for event in source["trace_events"]:
        event_type = event["event_type"]
        trace_types[event_type] = trace_types.get(event_type, 0) + 1
    required_checks = [
        {
            "id": check.get("id"),
            "status": check.get("status"),
        }
        for check in source["checks"]["checks"]
        if isinstance(check, dict) and check.get("required") is True
    ]
    report = {
        "schema_version": 1,
        "status": status,
        "source_session_id": source_id,
        "party_size": party_size,
        "source_path": source["source_path"],
        "disposable_copy_path": source["copy_root"],
        "source_manifest_sha256": source["source_manifest_sha256"],
        "source_artifact_sha256": source["artifact_sha256"],
        "read_artifact_sha256": source["read_artifact_sha256"],
        "trace": {
            "path": source["trace_path"],
            "event_type_counts": dict(sorted(trace_types.items())),
        },
        "checks": {
            "path": source["checks_path"],
            "required_statuses": required_checks,
        },
        "snapshot_paths": [
            source["before_snapshot"],
            *source["step_snapshots"],
            source["after_snapshot"],
        ],
        "world_source_sha256": world_source_hash,
        "observed_change_count": len(changes),
        "replayed_change_count": len(replayed_changes),
        "replayed_changes": replayed_changes,
        "transactions": transactions,
        "engine": engine_record,
        "message": no_change_message,
    }
    report_path = _manifest_path(root, replay_report_path)
    _write_json_once(report_path, report)
    report_sha256 = _sha256(report_path)
    updated_manifest = dict(corpus_manifest)
    updated_artifacts = dict(corpus_manifest["artifact_sha256"])
    updated_artifacts[replay_report_path] = report_sha256
    updated_manifest["artifact_sha256"] = updated_artifacts
    replay_records = dict(corpus_manifest.get("replay_reports", {}))
    replay_records[source_id] = {
        "path": replay_report_path,
        "sha256": report_sha256,
        "status": status,
    }
    updated_manifest["replay_reports"] = replay_records
    _write_json(root / "manifest.json", updated_manifest)
    verify_corpus(root)
    return report


def _evidence_record(path: str | Path, description: str) -> Dict[str, str]:
    """Return a hashed, project-relative pointer to one existing evidence file."""
    evidence_path = _project_file(path)
    if not evidence_path.is_file():
        raise ValueError("gap report evidence file is missing: %s" % path)
    return {
        "path": evidence_path.relative_to(PROJECT_ROOT).as_posix(),
        "sha256": _sha256(evidence_path),
        "description": description,
    }


def _firelight_source_file(
    engine_info: Mapping[str, Any], relative_path: str
) -> Path:
    source_root = _contained_path(
        Path(engine_info["build_root"]) / "source",
        FIRELIGHT_SOURCE_ROOT,
    )
    return _contained_path(source_root / relative_path, source_root)


def _verified_smoke_engine(
    root: Path, manifest: Mapping[str, Any]
) -> Tuple[Dict[str, Any] | None, str | None]:
    """Re-verify the smoke engine before using it for report probes."""
    smoke_path_value = manifest.get("smoke_report")
    if not isinstance(smoke_path_value, str):
        return None, "the corpus has no verified smoke report"
    smoke_path = _manifest_path(root, smoke_path_value)
    smoke = _read_json(smoke_path)
    engine_name = smoke.get("engine_name")
    if (
        smoke.get("status") != "passed"
        or not isinstance(engine_name, str)
        or not engine_name.startswith("firelight-apply-")
        or smoke.get("source_commit") != FIRELIGHT_COMMIT
        or smoke.get("release_sha256sums_sha256")
        != RELEASE_SHA256SUMS_SHA256
    ):
        return None, "the smoke report does not identify the approved apply build"

    candidates = sorted(
        FIRELIGHT_SOURCE_ROOT.glob("*/build/%s" % engine_name),
        key=lambda path: path.as_posix(),
    )
    matches = []
    failures = []
    for candidate in candidates:
        try:
            info = _verified_engine(candidate)
        except (OSError, ValueError) as exc:
            failures.append("%s: %s" % (candidate.name, exc))
            continue
        if (
            info["engine_sha256"] == smoke.get("engine_sha256")
            and info["source_commit"] == smoke.get("source_commit")
            and info["release_sha256sums_sha256"]
            == smoke.get("release_sha256sums_sha256")
            and info["platform"] == smoke.get("platform")
        ):
            matches.append(info)
    if len(matches) != 1:
        detail = "; ".join(failures[:3])
        if not candidates:
            detail = "no local candidate matches %s" % engine_name
        elif not detail:
            detail = "found %d checksum-matching candidates" % len(matches)
        return None, "could not uniquely re-verify the smoke engine: %s" % detail
    return matches[0], None


def _run_g0_engine_call(
    root: Path, engine_info: Mapping[str, Any], request: Mapping[str, Any]
) -> Dict[str, Any]:
    """Run one provider-free probe through the verified local apply binary."""
    request_text = json.dumps(
        request, ensure_ascii=True, separators=(",", ":")
    )
    try:
        with _staged_engine_for_run(engine_info, root) as run_engine_info:
            completed = _run_engine(
                [str(run_engine_info["engine_path"])],
                root,
                input_text=request_text,
                timeout=90,
            )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("G0 offline engine probe timed out") from exc
    if completed.returncode != 0:
        raise RuntimeError(
            "G0 offline engine probe failed (exit %d): %s"
            % (completed.returncode, completed.stderr[:500])
        )
    try:
        response = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("G0 offline engine probe returned invalid JSON") from exc
    if not isinstance(response, dict):
        raise RuntimeError("G0 offline engine probe returned a non-object response")
    return {
        "response": response,
        "request_sha256": hashlib.sha256(
            request_text.encode("utf-8")
        ).hexdigest(),
        "response_sha256": hashlib.sha256(
            completed.stdout.encode("utf-8")
        ).hexdigest(),
    }


def _probe_coin_representations(
    root: Path, engine_info: Mapping[str, Any]
) -> Dict[str, Any]:
    character_id = "char:g0-probe"
    item_id = "item:g0-probe/gold-coin"
    world = (
        'rules { transfer unequips; wear any; }\n'
        'location "loc:g0-probe" named "Probe";\n'
        'character %s named "Probe" at "loc:g0-probe" { '
        'resource "gold" = 1 min 0 max 100; }\n'
        'item %s named "Gold coin" { owner %s; custody character %s; '
        'quantity 1; }\n'
    ) % (
        _q(character_id),
        _q(item_id),
        _q(character_id),
        _q(character_id),
    )
    call = _run_g0_engine_call(
        root, engine_info, {"world": world, "include_state": True}
    )
    response = call["response"]
    if (
        response.get("ok") is not True
        or response.get("phase") != "ready"
        or not isinstance(response.get("checkpoint"), dict)
    ):
        raise RuntimeError("engine did not accept the separate Resource and coin Item")
    return {
        "status": "passed",
        "summary": "A gold Resource and a physical gold-coin Item coexist in one accepted world.",
        "request_sha256": call["request_sha256"],
        "response_sha256": call["response_sha256"],
        "observation": {
            "phase": response["phase"],
            "resource_id": "gold",
            "item_id": item_id,
            "both_representations_accepted": True,
        },
    }


def _probe_fixture_route(
    root: Path,
    engine_info: Mapping[str, Any],
    world_source: str,
    expected_ticks: int,
) -> Dict[str, Any]:
    character_id = "char:capture_arena/acheron"
    call = _run_g0_engine_call(
        root,
        engine_info,
        {"world": world_source, "map": [character_id]},
    )
    response = call["response"]
    map_views = response.get("map")
    if (
        response.get("ok") is not True
        or response.get("phase") != "ready"
        or not isinstance(map_views, list)
        or len(map_views) != 1
    ):
        raise RuntimeError("engine did not return the Capture Arena map view")
    destinations = map_views[0].get("destinations")
    if not isinstance(destinations, list):
        raise RuntimeError("Capture Arena map view has no destinations")
    destination = next(
        (
            item for item in destinations
            if isinstance(item, dict)
            and isinstance(item.get("to"), dict)
            and item["to"].get("id") == "loc:capture_arena/CA02"
        ),
        None,
    )
    if not isinstance(destination, dict) or destination.get("ticks") != expected_ticks:
        raise RuntimeError("engine route view differs from fixture-only route ticks")
    return {
        "status": "passed",
        "summary": "The verified map view reports the fixture route duration.",
        "request_sha256": call["request_sha256"],
        "response_sha256": call["response_sha256"],
        "observation": {
            "character_id": character_id,
            "destination_id": "loc:capture_arena/CA02",
            "ticks": destination["ticks"],
            "clock_unit": map_views[0].get("clock", {}).get("unit"),
        },
    }


def _probe_rest_scheduler(
    root: Path,
    engine_info: Mapping[str, Any],
    world_source: str,
) -> Dict[str, Any]:
    character_id = "char:capture_arena/acheron"
    call = _run_g0_engine_call(
        root,
        engine_info,
        {
            "world": world_source,
            "actions": "rest %s;\n" % _q(character_id),
            "actor": {"kind": "character", "id": character_id},
            "request": "g0-rest-scheduler-probe",
        },
    )
    response = call["response"]
    diagnostics = response.get("diagnostics")
    rest_rejected = (
        response.get("ok") is False
        and response.get("phase") == "compile"
        and isinstance(diagnostics, list)
        and any(
            isinstance(item, dict)
            and item.get("code") == "E_PARSE"
            and item.get("actual") == "rest"
            for item in diagnostics
        )
    )
    if not rest_rejected:
        raise RuntimeError(
            "engine did not produce the expected parser refusal for a generic rest action"
        )
    return {
        "status": "passed",
        "summary": "The verified engine refused a generic rest action at compile.",
        "request_sha256": call["request_sha256"],
        "response_sha256": call["response_sha256"],
        "observation": {
            "phase": response["phase"],
            "diagnostic_code": "E_PARSE",
            "generic_rest_action_supported": False,
        },
    }


def _probe_derived_totals(
    root: Path, engine_info: Mapping[str, Any]
) -> Dict[str, Any]:
    example_path = _firelight_source_file(
        engine_info, "examples/srd-stats/world.nql"
    )
    if not example_path.is_file():
        raise RuntimeError("pinned SRD stats example is unavailable")
    call = _run_g0_engine_call(
        root,
        engine_info,
        {
            "world": example_path.read_text(encoding="utf-8"),
            "explain": [{"character": "char:fighter", "stat": "proficiency"}],
        },
    )
    response = call["response"]
    explanations = response.get("explain")
    if (
        response.get("ok") is not True
        or response.get("phase") != "ready"
        or not isinstance(explanations, list)
        or len(explanations) != 1
        or explanations[0].get("stat") != "proficiency"
        or explanations[0].get("base") != 0
        or explanations[0].get("effective") != 2
    ):
        raise RuntimeError("pinned derived-proficiency example did not explain as expected")
    return {
        "status": "passed",
        "summary": "The pinned SRD example derives proficiency 2 from its level-1 facts.",
        "request_sha256": call["request_sha256"],
        "response_sha256": call["response_sha256"],
        "input_path": example_path.relative_to(PROJECT_ROOT).as_posix(),
        "input_sha256": _sha256(example_path),
        "observation": {
            "character_id": "char:fighter",
            "stat": "proficiency",
            "base": explanations[0]["base"],
            "effective": explanations[0]["effective"],
            "explanation": explanations[0],
        },
    }


def _probe_clock_retry(
    root: Path,
    engine_info: Mapping[str, Any],
    world_source: str,
) -> Dict[str, Any]:
    character_id = "char:capture_arena/acheron"
    clock_match = re.search(
        r'^\s*clock "([^"]+)" at ([0-9]+);', world_source, re.MULTILINE
    )
    if clock_match is None:
        raise RuntimeError("fixture world has no declared Firelight clock")
    initial_tick = int(clock_match.group(2))
    request_id = "g0-clock-retry-%s" % hashlib.sha256(
        root.name.encode("utf-8")
    ).hexdigest()[:12]
    first_call = _run_g0_engine_call(
        root,
        engine_info,
        {
            "world": world_source,
            "actions": "advance time by 1;\n",
            "actor": {"kind": "character", "id": character_id},
            "request": request_id,
            "new_live_state": True,
        },
    )
    first = first_call["response"]
    live_state = first.get("live_state")
    clock = live_state.get("clock") if isinstance(live_state, dict) else None
    if (
        first.get("ok") is not True
        or first.get("phase") != "executed"
        or not isinstance(first.get("receipt"), dict)
        or not isinstance(clock, dict)
        or clock.get("unit") != clock_match.group(1)
        or clock.get("tick") != initial_tick + 1
    ):
        raise RuntimeError("clock probe did not advance one declared Firelight tick")

    retry_call = _run_g0_engine_call(
        root,
        engine_info,
        {
            "world": world_source,
            "actions": "advance time by 1;\n",
            "actor": {"kind": "character", "id": character_id},
            "request": request_id,
            "live_state": live_state,
        },
    )
    retry = retry_call["response"]
    if (
        retry.get("ok") is not True
        or retry.get("phase") != "executed"
        or retry.get("historical") is not True
        or retry.get("receipt") is not None
    ):
        raise RuntimeError("live-state retry did not return historical without a receipt")
    return {
        "status": "passed",
        "summary": "A kept clock request advances one tick; its exact live-state retry is historical without a receipt.",
        "request_sha256": [
            first_call["request_sha256"],
            retry_call["request_sha256"],
        ],
        "response_sha256": [
            first_call["response_sha256"],
            retry_call["response_sha256"],
        ],
        "observation": {
            "clock_unit": clock["unit"],
            "first_tick": clock["tick"],
            "retry_historical": True,
            "retry_receipt_present": False,
        },
    }


def _probe_item_only_retry(
    root: Path, engine_info: Mapping[str, Any]
) -> Dict[str, Any]:
    character_id = "char:g0-item-probe"
    item_id = "item:g0-item-probe/coin"
    request_id = "g0-item-only-%s" % hashlib.sha256(
        root.name.encode("utf-8")
    ).hexdigest()[:12]
    world = (
        'rules { transfer unequips; wear any; }\n'
        'location "loc:g0-item-probe" named "Probe";\n'
        'character %s named "Probe" at "loc:g0-item-probe" { }\n'
    ) % _q(character_id)
    actions = (
        "create item %s named %s { owner %s; custody character %s; quantity 1; };\n"
        % (_q(item_id), _q("Gold coin"), _q(character_id), _q(character_id))
    )
    first_call = _run_g0_engine_call(
        root,
        engine_info,
        {
            "world": world,
            "actions": actions,
            "actor": {"kind": "character", "id": character_id},
            "request": request_id,
            "new_live_state": True,
        },
    )
    first = first_call["response"]
    live_state = first.get("live_state")
    requests = live_state.get("requests") if isinstance(live_state, dict) else None
    if (
        first.get("ok") is not True
        or first.get("phase") != "executed"
        or not isinstance(first.get("receipt"), dict)
        or not isinstance(requests, list)
        or any(
            isinstance(item, dict) and item.get("id") == request_id
            for item in requests
        )
    ):
        raise RuntimeError("item-only request was unexpectedly retained in live_state")

    item_declaration = (
        "item %s named %s { owner %s; custody character %s; quantity 1; }\n"
        % (_q(item_id), _q("Gold coin"), _q(character_id), _q(character_id))
    )
    retry_call = _run_g0_engine_call(
        root,
        engine_info,
        {
            "world": world + item_declaration,
            "actions": actions,
            "actor": {"kind": "character", "id": character_id},
            "request": request_id,
            "live_state": live_state,
        },
    )
    retry = retry_call["response"]
    diagnostics = retry.get("diagnostics")
    duplicate_refusal = (
        retry.get("ok") is False
        and retry.get("phase") == "compile"
        and isinstance(diagnostics, list)
        and any(
            isinstance(item, dict) and item.get("code") == "E_DUPLICATE"
            for item in diagnostics
        )
    )
    if not duplicate_refusal:
        raise RuntimeError(
            "item-only retry after canonical writeback did not refuse the duplicate ID"
        )
    return {
        "status": "passed",
        "summary": "Item-only change is absent from live_state requests; after source writeback, retry refuses the existing item ID.",
        "request_sha256": [
            first_call["request_sha256"],
            retry_call["request_sha256"],
        ],
        "response_sha256": [
            first_call["response_sha256"],
            retry_call["response_sha256"],
        ],
        "observation": {
            "live_state_request_count": len(requests),
            "item_only_request_retained": False,
            "retry_phase": retry["phase"],
            "retry_diagnostic_code": "E_DUPLICATE",
        },
    }


def report_gaps(run_dir: str | Path) -> Dict[str, Any]:
    """Create the write-once evidence-backed G0 gap matrix for a verified run."""
    root = _run_directory(run_dir)
    report_path = root / "gap-report.json"
    if report_path.exists() or report_path.is_symlink():
        raise FileExistsError("refusing to overwrite existing gap-report.json")
    manifest = verify_corpus(root)
    engine_info, engine_blocker = _verified_smoke_engine(root, manifest)

    shape_by_party = {
        row["party_size"]: row for row in manifest["party_shapes"]
    }
    p1_shape = shape_by_party[1]
    p4_shape = shape_by_party[4]
    p1_world_path = _manifest_path(root, p1_shape["world_source"])
    p1_world = p1_world_path.read_text(encoding="utf-8")
    replay_records = manifest.get("replay_reports", {})
    replay_paths = {}
    replay_pairs = 0
    observed_changes = 0
    replayed_changes = 0
    replay_statuses = {}
    for source_id in BASELINE_IDS.values():
        record = replay_records.get(source_id)
        if not isinstance(record, dict):
            continue
        relative_path = record.get("path")
        if not isinstance(relative_path, str):
            continue
        replay_path = _manifest_path(root, relative_path)
        replay_report = _read_json(replay_path)
        replay_paths[source_id] = relative_path
        replay_statuses[source_id] = replay_report.get("status")
        snapshots = replay_report.get("snapshot_paths")
        if isinstance(snapshots, list) and len(snapshots) >= 2:
            replay_pairs += max(0, (len(snapshots) - 2) // 2)
        observed_changes += int(replay_report.get("observed_change_count", 0))
        replayed_changes += int(replay_report.get("replayed_change_count", 0))
    replay_complete = set(replay_paths) == set(BASELINE_IDS.values())
    no_replay_changes = (
        replay_complete
        and all(
            replay_statuses.get(source_id) == "NO_REPLAYABLE_CHANGES"
            for source_id in BASELINE_IDS.values()
        )
        and observed_changes == 0
        and replayed_changes == 0
    )
    replay_basis = {
        "status": "NO_REPLAYABLE_CHANGES" if no_replay_changes else "INCOMPLETE",
        "source_ids": sorted(replay_paths),
        "report_paths": {
            source_id: replay_paths[source_id] for source_id in sorted(replay_paths)
        },
        "paired_step_snapshots": replay_pairs,
        "observed_change_count": observed_changes,
        "replayed_change_count": replayed_changes,
        "finding": (
            "Both approved FR-12 reports record zero observed and replayed deltas "
            "across %d paired step snapshots." % replay_pairs
            if no_replay_changes
            else "The approved FR-12 replay evidence is incomplete or includes changes."
        ),
    }

    probes: Dict[str, Dict[str, Any]] = {}
    probe_functions: Dict[str, Callable[[], Dict[str, Any]]] = {
        "coin_resource_item_coexistence": lambda: _probe_coin_representations(
            root, engine_info
        ),
        "fixture_route_duration": lambda: _probe_fixture_route(
            root,
            engine_info,
            p1_world,
            p1_shape["fixture_route_ticks"],
        ),
        "generic_rest_action": lambda: _probe_rest_scheduler(
            root, engine_info, p1_world
        ),
        "derived_proficiency": lambda: _probe_derived_totals(root, engine_info),
        "clock_live_state_retry": lambda: _probe_clock_retry(
            root, engine_info, p1_world
        ),
        "item_only_live_state_retry": lambda: _probe_item_only_retry(
            root, engine_info
        ),
    }
    for probe_id, probe_function in probe_functions.items():
        if engine_info is None:
            probes[probe_id] = {
                "status": "blocked",
                "reason": engine_blocker or "no checksum-verified local engine",
            }
            continue
        try:
            probes[probe_id] = probe_function()
        except Exception as exc:
            probes[probe_id] = {
                "status": "failed",
                "error_type": type(exc).__name__,
                "error": str(exc)[:500],
            }
    probe_failures = [
        {
            "probe_id": probe_id,
            "error_type": probe["error_type"],
            "error": probe["error"],
        }
        for probe_id, probe in probes.items()
        if probe.get("status") == "failed"
    ]

    def evidence(
        specifications: Sequence[Tuple[str | Path, str]],
        firelight_sources: Sequence[Tuple[str, str]] = (),
    ) -> List[Dict[str, str]]:
        records = [
            _evidence_record(path, description)
            for path, description in specifications
        ]
        if engine_info is not None:
            records.extend(
                _evidence_record(
                    _firelight_source_file(engine_info, source_path),
                    description,
                )
                for source_path, description in firelight_sources
            )
        return records

    gap_inventory = Path("plans/v2-firelight-g0/gap-inventory.md")
    p1_character = _manifest_path(
        root, p1_shape["character_paths"]["Acheron"]
    )
    p1_tracker = _manifest_path(root, p1_shape["party_tracker_path"])
    p1_capture_map = _manifest_path(
        root,
        "%s/modules/Capture_Arena/map_CTR001.json"
        % p1_shape["capture_copy"],
    )
    p4_snapshot = _manifest_path(
        root,
        "%s/snapshots/before-run.json"
        % next(
            row["copy_root"] for row in manifest["baseline_sources"]
            if row["source_id"] == BASELINE_IDS[4]
        ),
    )
    p1_snapshot = _manifest_path(
        root,
        "%s/snapshots/before-run.json"
        % next(
            row["copy_root"] for row in manifest["baseline_sources"]
            if row["source_id"] == BASELINE_IDS[1]
        ),
    )
    replay_evidence = [
        (root / replay_paths[source_id],
         "Task 3.3 replay report for %s; %s."
         % (source_id, replay_statuses[source_id]))
        for source_id in sorted(replay_paths)
    ]
    replay_finding = replay_basis["finding"]

    rest_probe_passed = probes["generic_rest_action"].get("status") == "passed"
    gaps = [
        {
            "id": "calendar_28_vs_30",
            "gap": "28-day campaign calendar vs. 30-day effect counter",
            "disposition": "unresolved",
            "finding": (
                "The fork calendar advances in 28-day months while the effects "
                "helper counts 30-day months using process-local counters. The "
                "disposable Firelight world declares a second clock; its probe "
                "checks tick advancement and receipt-less retry, not a host "
                "calendar/expiry conversion. No conversion or epoch is ratified."
            ),
            "probe_ids": ["clock_live_state_retry"],
            "evidence": evidence(
                [
                    (gap_inventory, "G0 audit, calendar/effect mismatch section."),
                    ("updates/update_world_time.py",
                     "Fork campaign calendar rollover uses 28 days per month."),
                    ("updates/update_character_effects.py",
                     "Effect-time helper uses a process-local 30-day month counter."),
                    (p1_tracker, "Disposable Capture Arena campaign date/time fields."),
                    (p1_world_path,
                     "Disposable Firelight world declares its clock unit and starting tick."),
                ],
                [
                    ("docs/TIMED_EFFECTS.md",
                     "Pinned Firelight timed effects are expressed in clock ticks."),
                    ("docs/LIVE_STATE.md",
                     "Pinned live-state clock semantics and source-unit restrictions."),
                ],
            ),
        },
        {
            "id": "coin_double_count",
            "gap": "Coin double-count between currency Resources and physical items",
            "disposition": "unresolved",
            "finding": (
                "The engine probe accepted a world with a gold Resource and a "
                "separate physical gold-coin Item, so Firelight does not enforce "
                "single representation. The seeded Acheron record has zero "
                "currency and no coin item. %s This does not establish the host's "
                "canonical reconciliation rule."
            ) % replay_finding,
            "probe_ids": ["coin_resource_item_coexistence"],
            "evidence": evidence(
                [
                    (gap_inventory, "G0 audit, currency reconciliation section."),
                    ("openspec/specs/tt-currency-correction-state-sync/spec.md",
                     "Committed currency corrections require matching character updates."),
                    (p1_character,
                     "Seeded Acheron currency totals and physical inventory rows."),
                    (p1_snapshot,
                     "Approved 1-PC baseline before-run canonical records."),
                    (p4_snapshot,
                     "Approved 4-PC baseline before-run canonical records."),
                    *replay_evidence,
                ],
                [
                    ("docs/ITEM_CATALOG.md",
                     "Pinned catalog pricing leaves currency arithmetic and authorization to the host."),
                ],
            ),
        },
        {
            "id": "missing_rest_scheduler",
            "gap": "Missing Firelight rest scheduler",
            "disposition": "answered" if rest_probe_passed else "unresolved",
            "finding": (
                "The pinned engine has no generic rest action: the offline action "
                "probe returned E_PARSE. Native resource restoration is a "
                "primitive, not a rest scheduler; the host must compose duration, "
                "eligibility, resource restoration and condition changes. "
                "The verified host rest handler remains in Python."
                if rest_probe_passed
                else
                "Pinned documentation describes restoration as a primitive, not "
                "a rest scheduler, but the offline generic-rest probe did not "
                "confirm that behavior. Keep the gap unresolved; host-side "
                "duration, eligibility, resources and conditions still need composition."
            ),
            "probe_ids": ["generic_rest_action"],
            "evidence": evidence(
                [
                    (gap_inventory, "G0 audit, rest behavior and host-composition section."),
                    ("core/ai/action_handler.py",
                     "Host rest policy and eligibility/resource update implementation."),
                ],
                [
                    ("docs/GRAMMAR.md",
                     "Pinned grammar says Restore is not a rest scheduler."),
                    ("docs/TIMED_EFFECTS.md",
                     "Pinned timed effects require authored/host composition."),
                ],
            ),
        },
        {
            "id": "route_durations",
            "gap": "Missing authored route durations",
            "disposition": "unresolved",
            "finding": (
                "The copied Capture Arena map contains links without durations. "
                "Only the disposable NQL fixture supplies three 300-tick routes, "
                "and the offline map view reports 300 ticks to CA02. These values "
                "are fixture scaffolding, not ratified campaign travel times."
            ),
            "probe_ids": ["fixture_route_duration"],
            "evidence": evidence(
                [
                    (gap_inventory, "G0 audit, Capture Arena route-duration section."),
                    (p1_capture_map, "Disposable copy of authored Capture Arena map links."),
                    (p1_world_path,
                     "Disposable Firelight fixture with the three synthetic route durations."),
                ],
                [
                    ("docs/WORLD_MAP.md",
                     "Pinned map contract requires route durations in clock ticks."),
                ],
            ),
        },
        {
            "id": "derived_vs_stored_totals",
            "gap": "Derived Firelight totals vs. stored fork-sheet totals",
            "disposition": "unresolved",
            "finding": (
                "The seeded fork sheet stores proficiencyBonus=2 and initiative, "
                "while its Firelight world projects only defense and HP. The "
                "pinned SRD example probe derives proficiency 2 from level 1, "
                "but the full source-fact/derived-total projection and conflict "
                "policy for fork sheets is not established."
            ),
            "probe_ids": ["derived_proficiency"],
            "evidence": evidence(
                [
                    (gap_inventory, "G0 audit, character-sheet projection section."),
                    (p1_character, "Seeded fork sheet with stored proficiency and initiative totals."),
                    (p1_world_path, "Current Firelight projection for the seeded party."),
                ],
                [
                    ("docs/CHARACTER_STATS.md",
                     "Pinned engine distinguishes source facts from derived character totals."),
                    ("examples/srd-stats/world.nql",
                     "Pinned SRD example declaring proficiency as a derived total."),
                ],
            ),
        },
        {
            "id": "duplicate_effects",
            "gap": "Duplicate item-level and character-level effects",
            "disposition": "unresolved",
            "finding": (
                "The seeded G1 Acheron sheet has no equipment_effects and its "
                "training blade has no effect record, so this corpus does not "
                "exercise duplicate effect projection. The G0 audit identifies "
                "separate item and character effect locations in fork data; "
                "identity and single-source mapping remain unreviewed. %s"
            ) % replay_finding,
            "probe_ids": [],
            "evidence": evidence(
                [
                    (gap_inventory, "G0 audit, item and character-level effect projection section."),
                    (p1_character,
                     "Seeded Acheron equipment/equipment_effects records are effect-free."),
                    (p1_snapshot,
                     "Approved 1-PC baseline before-run canonical records."),
                    (p4_snapshot,
                     "Approved 4-PC baseline before-run canonical records."),
                    *replay_evidence,
                ],
                [
                    ("docs/ITEM_CATALOG.md",
                     "Pinned item definitions do not infer mechanics from item names or descriptions."),
                    ("docs/CHARACTER_STATS.md",
                     "Pinned engine applies typed Conditions and effect-derived totals."),
                ],
            ),
        },
        {
            "id": "receiptless_retries",
            "gap": "Receipt-less retries and item-only live-state changes",
            "disposition": "unresolved",
            "finding": (
                "Offline probes confirmed that a kept clock retry is historical "
                "without a receipt, while an item-only request is absent from "
                "live_state requests and, after host source writeback, refuses "
                "the duplicate item ID. Firelight documents require a pending "
                "response/receipt file for safe host recovery. %s The approved "
                "FR-12 baselines contain no inventory/resource deltas, so they "
                "do not establish recovery from an observed recorded item change."
            ) % replay_finding,
            "probe_ids": [
                "clock_live_state_retry",
                "item_only_live_state_retry",
            ],
            "evidence": evidence(
                [
                    (gap_inventory, "G0 audit, receipt and live-state recovery section."),
                    (p1_snapshot, "Approved 1-PC baseline before-run canonical records."),
                    (p4_snapshot, "Approved 4-PC baseline before-run canonical records."),
                    *replay_evidence,
                ],
                [
                    ("docs/LIVE_STATE.md",
                     "Pinned live-state retry behavior and pending-response write order."),
                    ("docs/ITEM_CATALOG.md",
                     "Pinned item-only requests do not gain live-state retry receipts."),
                ],
            ),
        },
    ]

    sampling_method = manifest["sampling_method"]
    frozen_record = manifest.get("frozen_method")
    report: Dict[str, Any] = {
        "schema_version": 1,
        "run_id": root.name,
        "gate_status": "PENDING",
        "engine_verification": {
            "status": "verified" if engine_info is not None else "blocked",
            "reason": engine_blocker,
            "engine": (
                {
                    "name": engine_info["engine_name"],
                    "path": Path(engine_info["engine_path"]).relative_to(
                        PROJECT_ROOT
                    ).as_posix(),
                    "sha256": engine_info["engine_sha256"],
                    "release_sha256sums_sha256": engine_info[
                        "release_sha256sums_sha256"
                    ],
                    "source_commit": engine_info["source_commit"],
                    "platform": engine_info["platform"],
                }
                if engine_info is not None
                else None
            ),
            "execution": {
                "offline": True,
                "working_directory": ".",
                "environment_scrubbed": True,
            },
        },
        "measurement_status": {
            "status": manifest["measurement_status"],
            "report_path": manifest.get("measurement_report"),
            "budget_ms_p50_p95": manifest["latency_budget_ms_p50_p95"],
        },
        "frozen_method_status": {
            "status": sampling_method["status"],
            "frozen": sampling_method.get("frozen") is True,
            "sample_count": sampling_method.get("sample_count"),
            "warmup_count": sampling_method.get("warmup_count"),
            "path": frozen_record.get("path") if isinstance(frozen_record, dict) else None,
            "sha256": frozen_record.get("sha256") if isinstance(frozen_record, dict) else None,
        },
        "owner_review_status": {
            "status": "PENDING",
            "reviewed": False,
            "verdict": None,
            "owner_only_task": "4.2",
        },
        "replay_basis": replay_basis,
        "probes": probes,
        "probe_failures": probe_failures,
        "gaps": gaps,
    }
    _write_json_once(report_path, report)
    report_sha256 = _sha256(report_path)
    updated_manifest = dict(manifest)
    updated_artifacts = dict(manifest["artifact_sha256"])
    updated_artifacts["gap-report.json"] = report_sha256
    updated_manifest["artifact_sha256"] = updated_artifacts
    updated_manifest["gap_report"] = {
        "path": "gap-report.json",
        "sha256": report_sha256,
        "status": report["gate_status"],
    }
    _write_json(root / "manifest.json", updated_manifest)
    verify_corpus(root)
    return report


def write_run_report(run_dir: str | Path) -> Dict[str, Any]:
    """Write the write-once post-measurement evidence and owner-review handoff."""
    root = _run_directory(run_dir)
    report_path = root / "run-report.json"
    if report_path.exists() or report_path.is_symlink():
        raise FileExistsError("refusing to overwrite existing run-report.json")

    manifest = verify_corpus(root)
    if manifest.get("measurement_status") not in ("COMPLETE", "BUDGET_MISS"):
        raise ValueError("run report requires a recorded measurement")
    report = _run_report_payload(root, manifest)
    _write_json_once(report_path, report)
    report_sha256 = _sha256(report_path)

    updated_manifest = dict(manifest)
    updated_artifacts = dict(manifest["artifact_sha256"])
    updated_artifacts["run-report.json"] = report_sha256
    updated_manifest["artifact_sha256"] = updated_artifacts
    updated_manifest["run_report"] = {
        "path": "run-report.json",
        "sha256": report_sha256,
        "status": report["gate_status"],
    }
    _write_json(root / "manifest.json", updated_manifest)
    verify_corpus(root)
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare the offline Firelight G1 corpus")
    parser.add_argument("--run-dir", required=True, help="project-local tmp/ run directory")
    action_group = parser.add_mutually_exclusive_group(required=True)
    action_group.add_argument("--prepare-corpus", action="store_true")
    action_group.add_argument("--verify-corpus", action="store_true")
    action_group.add_argument("--verify-corpus-for-measurement", action="store_true")
    action_group.add_argument("--smoke", action="store_true")
    action_group.add_argument("--freeze-method", action="store_true")
    action_group.add_argument("--measure", action="store_true")
    action_group.add_argument("--replay", action="store_true")
    action_group.add_argument("--report", action="store_true")
    action_group.add_argument("--run-report", action="store_true")
    parser.add_argument("--samples", type=int, help="owner-ratified measurement sample count")
    parser.add_argument("--warmup", type=int, help="owner-ratified measurement warm-up count")
    parser.add_argument("--engine", help="checksum-verified local Firelight apply build")
    parser.add_argument(
        "--session",
        action="append",
        help="approved FR-12 baseline path to replay; repeat for each party shape",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if not args.freeze_method and (
            args.samples is not None or args.warmup is not None
        ):
            raise ValueError(
                "--samples and --warmup are valid only with --freeze-method"
            )
        if args.session and not args.replay:
            raise ValueError("--session is valid only with --replay")
        if args.prepare_corpus:
            prepare_corpus(args.run_dir)
            print("[PASS] corpus prepared and verified: %s" % args.run_dir)
        elif args.verify_corpus:
            manifest = verify_corpus(args.run_dir)
            print(
                "[PASS] corpus verified: %s (1-PC, 4-PC, %d stress items)" % (
                    args.run_dir, manifest["stress_world"]["item_count"]
                )
            )
        elif args.verify_corpus_for_measurement:
            manifest = verify_corpus_for_measurement(args.run_dir)
            print(
                "[PASS] corpus is ready for measurement: %s (samples=%d warmup=%d)" % (
                    args.run_dir,
                    manifest["sampling_method"]["sample_count"],
                    manifest["sampling_method"]["warmup_count"],
                )
            )
        elif args.smoke:
            if not args.engine:
                raise ValueError("--smoke requires --engine")
            report = smoke_corpus(args.run_dir, args.engine)
            print("[PASS] Firelight smoke passed for %d worlds" % len(report["calls"]))
        elif args.freeze_method:
            if args.samples is None or args.warmup is None:
                raise ValueError(
                    "--freeze-method requires both --samples and --warmup"
                )
            if args.engine:
                raise ValueError("--engine is not valid with --freeze-method")
            manifest = freeze_method(args.run_dir, args.samples, args.warmup)
            print(
                "[PASS] measurement method frozen: samples=%d warmup=%d" % (
                    manifest["sampling_method"]["sample_count"],
                    manifest["sampling_method"]["warmup_count"],
                )
            )
        elif args.measure:
            if not args.engine:
                raise ValueError("--measure requires --engine")
            report = measure_corpus(args.run_dir, args.engine)
            report_path = _manifest_path(
                _run_directory(args.run_dir), "measurement-report.json"
            )
            print(
                "[MEASURED] status=%s report=%s" % (
                    report["status"],
                    report_path,
                )
            )
        elif args.replay:
            if not args.session:
                raise ValueError("--replay requires at least one --session")
            for session_path in args.session:
                report = replay_session(args.run_dir, session_path, args.engine)
                print(
                    "[PASS] replay source=%s status=%s report=replay_reports/%s.json"
                    % (
                        report["source_session_id"],
                        report["status"],
                        report["source_session_id"],
                    )
                )
        elif args.report:
            report = report_gaps(args.run_dir)
            print(
                "[REPORT] G0 gap matrix written: gap-report.json "
                "(gate=%s probe_failures=%d)"
                % (report["gate_status"], len(report["probe_failures"]))
            )
        elif args.run_report:
            report = write_run_report(args.run_dir)
            print(
                "[RUN REPORT] evidence handoff written: run-report.json "
                "(gate=%s latency=%s)"
                % (report["gate_status"], report["latency_condition"])
            )
    except NotImplementedError as exc:
        print("[BLOCKED] %s" % exc, file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError) as exc:
        print("[FAIL] %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
