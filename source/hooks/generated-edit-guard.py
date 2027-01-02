#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.11.32"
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
import subprocess
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, cast

# The modules beside this script, also when `PYTHONSAFEPATH` leaves its directory out. An installed
# plugin stays as its host wrote it.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
from tool_call import (  # noqa: E402
    FileEdit,
    OtherCall,
    ShellCommand,
    denial,
    repository,
    tool_call,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

MARK = "linguist-generated"
OWNER = "generator"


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
    match tool_call(event):
        case FileEdit(paths):
            return paths
        case ShellCommand() | OtherCall():
            return ()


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
                return denial(reason(found))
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
