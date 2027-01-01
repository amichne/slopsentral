"""The tool call that a PreToolUse event describes, and the answer that denies it.

Claude Code, Codex, and GitHub Copilot send the same field names to a hook file that names the
event `PreToolUse`. Each hook script reads the call only here, so all of them see the same paths
and the same command.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import cast

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch"}
SHELL_TOOL = "Bash"
# The headers of a patch that name a file. A move names the old path and then the new one, and it
# changes both files. The greedy path ends at the last character that is not a space, so the time
# of a search grows with the length of the line, and not with its square.
PATCHED = re.compile(
    r"^\*\*\* (?:(?:Update|Add|Delete) File|Move to): (?P<path>.*\S)", re.MULTILINE
)


@dataclass(frozen=True, slots=True)
class FileEdit:
    """A call that changes files. The paths are absolute, without `.` and `..`."""

    paths: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class ShellCommand:
    text: str


@dataclass(frozen=True, slots=True)
class OtherCall:
    """Another tool, or an input that has neither a path nor a command in a known place."""


ToolCall = FileEdit | ShellCommand | OtherCall


def tool_call(event: dict[str, object]) -> ToolCall:
    tool = event.get("tool_name")
    raw = event.get("tool_input")
    if not isinstance(tool, str) or not isinstance(raw, dict):
        return OtherCall()
    arguments = cast("dict[str, object]", raw)
    if tool == SHELL_TOOL:
        command = arguments.get("command")
        return ShellCommand(command) if isinstance(command, str) else OtherCall()
    if tool in EDIT_TOOLS:
        return FileEdit(edited(arguments, working_directory(event)))
    return OtherCall()


def working_directory(event: dict[str, object]) -> Path | None:
    cwd = event.get("cwd")
    return Path(cwd) if isinstance(cwd, str) and cwd.startswith("/") else None


def edited(arguments: dict[str, object], base: Path | None) -> tuple[Path, ...]:
    """Every path that an edit names, in a field or in a patch. A relative one needs `base`."""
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


def denial(reason: str) -> dict[str, object]:
    """The one form of a denial that Claude Code, Codex, and GitHub Copilot all read."""
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
