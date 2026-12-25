"""Find every authored Python file, so that no list decides which files have a type check."""

from __future__ import annotations

import re
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard

SUFFIXES = frozenset({".py", ".pyi", ".pyw"})
SHEBANG = re.compile(rb"#!.*\b(?:python[0-9.]*|uv run)\b")


@dataclass(frozen=True, slots=True)
class Sources:
    """Paths from the repository root, in a stable order. There is always at least one."""

    paths: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Undiscovered:
    reason: str


def discover(root: Path) -> Sources | Undiscovered:
    """List the Python files that a person writes, and a new file before it is staged.

    A file is Python by its suffix or by its first line, so a command without a suffix counts.
    Two kinds are left out: files that `.gitattributes` marks as generated, and the paths in
    `project-excludes`. A symbolic link has its target as its source.
    """
    try:
        excluded = exclusions((root / "pyproject.toml").read_text(encoding="utf-8"))
        if isinstance(excluded, Undiscovered):
            return excluded
        listed = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        python = sorted({path for path in listed.split("\0") if path and is_python(root / path)})
        marks = git(
            root, "check-attr", "-z", "--stdin", "linguist-generated", stdin="\0".join(python)
        ).split("\0")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        return Undiscovered(f"cannot list the source files: {error}")
    generated = {
        path for path, value in zip(marks[::3], marks[2::3], strict=False) if value == "set"
    }
    authored = [path for path in python if path not in generated]
    unused = [entry for entry in excluded if not any(within(path, entry) for path in authored)]
    if unused:
        return Undiscovered(f"project-excludes names no Python file: {', '.join(unused)}")
    paths = tuple(path for path in authored if not any(within(path, entry) for entry in excluded))
    return Sources(paths) if paths else Undiscovered("found no Python file")


def exclusions(project: str) -> tuple[str, ...] | Undiscovered:
    """Read `project-excludes`. A glob could hide a file that nobody has written yet."""
    pyrefly: object = tomllib.loads(project)
    for key in ("tool", "pyrefly", "project-excludes"):
        pyrefly = pyrefly.get(key) if is_table(pyrefly) else None
    if not is_array(pyrefly):
        return Undiscovered("tool.pyrefly.project-excludes must be an array")
    entries = [entry for entry in pyrefly if isinstance(entry, str) and is_plain_path(entry)]
    if len(entries) != len(pyrefly):
        return Undiscovered("tool.pyrefly.project-excludes must name exact paths, not globs")
    return tuple(entries)


def is_table(value: object) -> TypeGuard[dict[str, object]]:
    # TOML keys are always strings.
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def is_plain_path(entry: str) -> bool:
    return Path(entry).parts != () and re.search(r"[*?\[\]]", entry) is None


def within(path: str, entry: str) -> bool:
    return Path(path).is_relative_to(entry)


def is_python(file: Path) -> bool:
    if file.is_symlink() or not file.is_file():
        return False
    if file.suffix in SUFFIXES:
        return True
    with file.open("rb") as source:
        return SHEBANG.match(source.readline(256)) is not None


def git(root: Path, *arguments: str, stdin: str = "") -> str:
    return subprocess.run(
        ["git", *arguments], cwd=root, input=stdin, capture_output=True, text=True, check=True
    ).stdout
