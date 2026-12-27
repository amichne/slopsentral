#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""PreToolUse guard: deny file edits to files that Git attributes mark as generated.

Git attributes are the only signal. A file is generated when `git check-attr` reports
`linguist-generated` as set or `true` for it; the guard then denies the edit and names the
`generator` attribute when the repository sets one; `generator=recorded` names a capture that only
the tool that wrote it replaces. File contents are never read. A path with no
Git repository above it has no attributes and is allowed. Inside a repository, an attribute the
guard cannot read, or a `linguist-generated` value Git does not define as on or off, denies the
edit: the guard fails closed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

MARK = "linguist-generated"
OWNER = "generator"
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch"}
PATCHED = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (?P<path>.+?)\s*$", re.MULTILINE)


class Mark(StrEnum):
    ON = "ON"
    OFF = "OFF"


# Git reports `set`, `unset`, `unspecified`, or the given value; linguist reads `true` and `false`.
MARK_VALUES: Mapping[str, Mark] = {
    "set": Mark.ON,
    "true": Mark.ON,
    "unset": Mark.OFF,
    "unspecified": Mark.OFF,
    "false": Mark.OFF,
}


@dataclass(frozen=True, slots=True)
class Generated:
    path: Path
    generator: str | None


@dataclass(frozen=True, slots=True)
class Unreadable:
    path: Path
    detail: str


@dataclass(frozen=True, slots=True)
class Authored:
    path: Path


Verdict = Generated | Unreadable | Authored


def targets(event: dict[str, object]) -> tuple[Path, ...]:
    tool = event.get("tool_name")
    raw = event.get("tool_input")
    if tool not in EDIT_TOOLS or not isinstance(raw, dict):
        return ()
    arguments = cast("dict[str, object]", raw)
    cwd = event.get("cwd")
    base = Path(cwd) if isinstance(cwd, str) and cwd.startswith("/") else None
    named: list[str] = []
    for key in ("file_path", "notebook_path", "path"):
        value = arguments.get(key)
        if isinstance(value, str):
            named.append(value)
    for key in ("patch", "input", "command"):
        value = arguments.get(key)
        if isinstance(value, str):
            named.extend(match.group("path") for match in PATCHED.finditer(value))
    resolved: list[Path] = []
    for name in named:
        path = Path(name)
        if not path.is_absolute():
            if base is None:
                continue
            path = base / path
        resolved.append(Path(os.path.normpath(path)))
    return tuple(resolved)


def repository(path: Path) -> Path | None:
    """The nearest directory above the path that holds a `.git` entry, or None outside any repository."""
    for directory in path.parents:
        if (directory / ".git").exists():
            return directory
    return None


def attributes(top: Path, path: Path) -> dict[str, str] | Unreadable:
    relative = os.path.relpath(path, top)
    try:
        result = subprocess.run(
            ("git", "check-attr", "-z", MARK, OWNER, "--", relative),
            cwd=top,
            capture_output=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return Unreadable(path, f"git check-attr could not run: {error}")
    if result.returncode:
        return Unreadable(path, result.stderr.decode(errors="replace").strip())
    fields = result.stdout.decode(errors="replace").split("\0")
    return {fields[index + 1]: fields[index + 2] for index in range(0, len(fields) - 2, 3)}


def verdict(path: Path) -> Verdict:
    top = repository(path)
    if top is None:
        return Authored(path)
    found = attributes(top, path)
    if isinstance(found, Unreadable):
        return found
    raw = found.get(MARK, "unspecified")
    owner = found.get(OWNER, "unspecified")
    match MARK_VALUES.get(raw):
        case None:
            return Unreadable(path, f"{MARK}={raw} is neither on nor off")
        case Mark.OFF:
            return Authored(path)
        case Mark.ON:
            return Generated(path, None if owner in {"unspecified", "unset"} else owner)


def reason(found: Generated | Unreadable) -> str:
    match found:
        case Generated(path, None):
            return (
                f"{path} is generated: Git attributes mark it {MARK}. Edit the source it is generated "
                "from and run that generator; an edit to the output is lost at the next regeneration."
            )
        case Generated(path, "recorded"):
            return (
                f"{path} is a recorded capture: Git attributes mark it {MARK} {OWNER}=recorded. "
                "No generator reproduces it; only the tool that captured it may replace it."
            )
        case Generated(path, generator):
            return (
                f"{path} is generated: Git attributes mark it {MARK} {OWNER}={generator}. Edit that "
                "generator's source and run it; an edit to the output is lost at the next regeneration."
            )
        case Unreadable(path, detail):
            return f"Cannot tell whether {path} is generated, so the edit is refused: {detail}"


def decide(event: dict[str, object]) -> dict[str, object] | None:
    for path in targets(event):
        found = verdict(path)
        match found:
            case Authored():
                continue
            case Generated() | Unreadable():
                return {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason(found),
                    }
                }
    return None


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return 0
    if not isinstance(event, dict):
        return 0
    decision = decide(cast("dict[str, object]", event))
    if decision is not None:
        json.dump(decision, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
