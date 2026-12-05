# SPDX-FileCopyrightText: 2024 MoonlightByte
# SPDX-License-Identifier: Fair-Source-1.0
# License: See LICENSE file in the repository root

"""Create and validate the private, key-minimal N3 sandbox configuration."""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import stat
from pathlib import Path
from typing import Iterable


_PROVIDER_VARIABLES = {"openrouter": "OPENROUTER_API_KEY"}
_TEMPLATE_CREDENTIAL_VALUES = {
    "OPENAI_API_KEY": "your_openai_api_key_here",
    "OPENROUTER_API_KEY": "",
}
_CREDENTIAL_NAME = re.compile(r"API_KEY|_KEY|TOKEN|SECRET|CREDENTIAL")
_SECRET_MIN_BYTES = 16
_SECRET_MAX_BYTES = 512
_REPO_ROOT = Path(__file__).resolve().parents[2]
_RESULT_CODES = {
    "created": 0,
    "checked": 0,
    "arguments_invalid": 2,
    "provider_unsupported": 3,
    "secret_file_invalid": 4,
    "template_invalid": 5,
    "output_parent_invalid": 6,
    "output_exists": 7,
    "output_invalid": 8,
    "check_failed": 9,
    "write_failed": 10,
    "internal_error": 11,
}


class _Failure(Exception):
    def __init__(self, reason: str) -> None:
        if reason not in _RESULT_CODES:
            reason = "internal_error"
        super().__init__(reason)
        self.reason = reason


def _validate_private_file_metadata(metadata: os.stat_result) -> bool:
    permissions = stat.S_IMODE(metadata.st_mode)
    return bool(
        stat.S_ISREG(metadata.st_mode)
        and metadata.st_uid == os.getuid()
        and permissions == 0o600
    )


def _read_secret_once(path: Path) -> bytes:
    try:
        before = path.lstat()
        if not _validate_private_file_metadata(before):
            raise _Failure("secret_file_invalid")
        if not _SECRET_MIN_BYTES <= before.st_size <= _SECRET_MAX_BYTES:
            raise _Failure("secret_file_invalid")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                not _validate_private_file_metadata(opened)
                or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or opened.st_size != before.st_size
            ):
                raise _Failure("secret_file_invalid")
            secret = stream.read(_SECRET_MAX_BYTES + 1)
        if (
            len(secret) != before.st_size
            or not _SECRET_MIN_BYTES <= len(secret) <= _SECRET_MAX_BYTES
            or any(byte < 33 or byte > 126 for byte in secret)
        ):
            raise _Failure("secret_file_invalid")
        return secret
    except _Failure:
        raise
    except (OSError, ValueError, TypeError):
        raise _Failure("secret_file_invalid") from None


def _assigned_names(target: ast.expr) -> Iterable[str]:
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, ast.Starred):
        yield from _assigned_names(target.value)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from _assigned_names(element)


def _assignment_values(tree: ast.Module) -> dict[str, list[ast.expr]]:
    values: dict[str, list[ast.expr]] = {}
    top_level_assignments: set[int] = set()
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            top_level_assignments.add(id(statement))
            credential_names = [
                name
                for target in statement.targets
                for name in _assigned_names(target)
                if _CREDENTIAL_NAME.search(name)
            ]
            if credential_names and (
                len(statement.targets) != 1
                or not isinstance(statement.targets[0], ast.Name)
            ):
                raise _Failure("template_invalid")
            for target in statement.targets:
                for name in _assigned_names(target):
                    if _CREDENTIAL_NAME.search(name):
                        values.setdefault(name, []).append(statement.value)
        elif isinstance(statement, ast.AnnAssign):
            top_level_assignments.add(id(statement))
            credential_names = [
                name for name in _assigned_names(statement.target)
                if _CREDENTIAL_NAME.search(name)
            ]
            if credential_names and not isinstance(statement.target, ast.Name):
                raise _Failure("template_invalid")
            for name in _assigned_names(statement.target):
                if _CREDENTIAL_NAME.search(name):
                    if statement.value is None:
                        raise _Failure("template_invalid")
                    values.setdefault(name, []).append(statement.value)
    for statement in ast.walk(tree):
        if id(statement) in top_level_assignments:
            continue
        if isinstance(statement, ast.Assign):
            names = [
                name
                for target in statement.targets
                for name in _assigned_names(target)
            ]
        elif isinstance(statement, ast.AnnAssign):
            names = list(_assigned_names(statement.target))
        elif isinstance(statement, (ast.AugAssign, ast.NamedExpr)):
            names = list(_assigned_names(statement.target))
        elif isinstance(statement, ast.Delete):
            names = [
                name
                for target in statement.targets
                for name in _assigned_names(target)
            ]
        elif isinstance(statement, (ast.For, ast.AsyncFor, ast.comprehension)):
            names = list(_assigned_names(statement.target))
        elif isinstance(statement, ast.withitem):
            names = (
                list(_assigned_names(statement.optional_vars))
                if statement.optional_vars is not None
                else []
            )
        elif isinstance(statement, ast.ExceptHandler):
            names = [statement.name] if statement.name else []
        elif isinstance(statement, ast.alias):
            names = [statement.asname or statement.name.split(".", 1)[0]]
        elif isinstance(
            statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            names = [statement.name]
        else:
            continue
        if any(_CREDENTIAL_NAME.search(name) for name in names):
            raise _Failure("template_invalid")
    return values


def _string_values(assignments: dict[str, list[ast.expr]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, expressions in assignments.items():
        if len(expressions) != 1:
            raise _Failure("template_invalid")
        expression = expressions[0]
        if not isinstance(expression, ast.Constant) or not isinstance(expression.value, str):
            raise _Failure("template_invalid")
        result[name] = expression.value
    return result


def _parse_template(text: str) -> tuple[ast.Module, dict[str, str]]:
    try:
        tree = ast.parse(text)
        values = _string_values(_assignment_values(tree))
    except _Failure:
        raise
    except (SyntaxError, ValueError, TypeError):
        raise _Failure("template_invalid") from None
    if values != _TEMPLATE_CREDENTIAL_VALUES:
        raise _Failure("template_invalid")
    return tree, values


def _template_text(path: Path) -> str:
    try:
        if path.absolute() != _REPO_ROOT / "config_template.py":
            raise _Failure("template_invalid")
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode):
            raise _Failure("template_invalid")
        return path.read_text(encoding="utf-8")
    except _Failure:
        raise
    except (OSError, UnicodeError, ValueError):
        raise _Failure("template_invalid") from None


def _replace_provider_credential(
    template_text: str, provider: str, secret: bytes
) -> str:
    variable = _PROVIDER_VARIABLES[provider]
    tree, _credential_values = _parse_template(template_text)
    matches: list[ast.Assign | ast.AnnAssign] = []
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            if any(variable in set(_assigned_names(target)) for target in statement.targets):
                matches.append(statement)
        elif isinstance(statement, ast.AnnAssign):
            if variable in set(_assigned_names(statement.target)):
                matches.append(statement)
    if len(matches) != 1:
        raise _Failure("template_invalid")
    statement = matches[0]
    expression = statement.value
    if not isinstance(expression, ast.Constant) or not isinstance(expression.value, str):
        raise _Failure("template_invalid")
    try:
        secret_text = secret.decode("ascii")
        replacement = repr(secret_text).encode("ascii")
        source_lines = template_text.splitlines(keepends=True)
        start_line = expression.lineno - 1
        end_line = expression.end_lineno - 1
        encoded_lines = [line.encode("utf-8") for line in source_lines]
        start = expression.col_offset
        end = expression.end_col_offset
        if start_line != end_line or end <= start:
            raise _Failure("template_invalid")
        encoded_lines[start_line] = (
            encoded_lines[start_line][:start]
            + replacement
            + encoded_lines[start_line][end:]
        )
        return b"".join(encoded_lines).decode("utf-8")
    except _Failure:
        raise
    except (UnicodeError, ValueError, TypeError, IndexError):
        raise _Failure("template_invalid") from None


def _validate_minimal_output(
    template_text: str,
    output_text: str,
    provider: str,
    expected_secret: bytes | None,
) -> None:
    variable = _PROVIDER_VARIABLES[provider]
    _template_tree, template_values = _parse_template(template_text)
    try:
        output_tree = ast.parse(output_text)
        output_values = _string_values(_assignment_values(output_tree))
    except _Failure:
        raise
    except (SyntaxError, ValueError, TypeError):
        raise _Failure("check_failed") from None
    if set(output_values) != set(template_values):
        raise _Failure("check_failed")
    changed = [
        name for name, value in output_values.items()
        if value != template_values[name]
    ]
    if changed != [variable] or not output_values[variable]:
        raise _Failure("check_failed")
    if expected_secret is not None:
        try:
            if output_values[variable] != expected_secret.decode("ascii"):
                raise _Failure("check_failed")
        except UnicodeError:
            raise _Failure("check_failed") from None


def _validate_output_parent(path: Path) -> None:
    try:
        parent = path.parent.absolute()
        current = Path(parent.anchor)
        for part in parent.parts[1:]:
            current = current / part
            metadata = current.lstat()
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                raise _Failure("output_parent_invalid")
        metadata = parent.lstat()
        if (
            stat.S_IMODE(metadata.st_mode) != 0o700
            or metadata.st_uid != os.getuid()
        ):
            raise _Failure("output_parent_invalid")
    except _Failure:
        raise
    except (OSError, ValueError, TypeError):
        raise _Failure("output_parent_invalid") from None


def _read_output(path: Path) -> str:
    try:
        before = path.lstat()
        if not _validate_private_file_metadata(before):
            raise _Failure("output_invalid")
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if (
                not _validate_private_file_metadata(opened)
                or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or opened.st_size != before.st_size
            ):
                raise _Failure("output_invalid")
            raw = stream.read()
            after = os.fstat(stream.fileno())
            if (
                (after.st_dev, after.st_ino) != (opened.st_dev, opened.st_ino)
                or after.st_size != opened.st_size
                or after.st_mtime_ns != opened.st_mtime_ns
                or after.st_ctime_ns != opened.st_ctime_ns
            ):
                raise _Failure("output_invalid")
        return raw.decode("utf-8")
    except _Failure:
        raise
    except (OSError, UnicodeError, ValueError):
        raise _Failure("output_invalid") from None


def _write_exclusive(path: Path, text: str) -> None:
    descriptor: int | None = None
    created = False
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        created = True
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            stream.write(text.encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        raise _Failure("output_exists") from None
    except _Failure:
        raise
    except (OSError, UnicodeError, ValueError):
        if descriptor is not None:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if created:
            try:
                path.unlink()
            except OSError:
                pass
        raise _Failure("write_failed") from None


def _emit(reason: str) -> int:
    result = "PASS" if reason in {"created", "checked"} else "FAIL"
    print(json.dumps({"result": result, "reason": reason}, sort_keys=True))
    return _RESULT_CODES[reason]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True)
    parser.add_argument("--secret-file", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--provider", choices=("openrouter",), default="openrouter")
    parser.add_argument("--check-only", action="store_true")
    try:
        args = parser.parse_args(argv)
        if args.provider not in _PROVIDER_VARIABLES:
            return _emit("provider_unsupported")
        template_path = Path(args.template)
        output_path = Path(args.out)
        template_text = _template_text(template_path)
        _parse_template(template_text)
        if args.check_only:
            _validate_output_parent(output_path)
            _validate_minimal_output(
                template_text,
                _read_output(output_path),
                args.provider,
                expected_secret=None,
            )
            return _emit("checked")
        secret = _read_secret_once(Path(args.secret_file))
        output_text = _replace_provider_credential(
            template_text, args.provider, secret
        )
        _validate_minimal_output(
            template_text, output_text, args.provider, expected_secret=secret
        )
        _validate_output_parent(output_path)
        _write_exclusive(output_path, output_text)
        return _emit("created")
    except _Failure as exc:
        return _emit(exc.reason)
    except SystemExit:
        raise
    except BaseException:
        return _emit("internal_error")


if __name__ == "__main__":
    raise SystemExit(main())
