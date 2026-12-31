"""Finite process outcomes at the verification effect boundary."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from .sources import Sources


class Stage(StrEnum):
    CASTS = "casts"
    FORMAT = "format"
    LINT = "lint"
    TYPES = "types"
    TESTS = "tests"
    NEGATIVE_TYPES = "negative-types"
    SETUP = "setup"
    SOURCE = "source"
    PROJECTION = "projection"


@dataclass(frozen=True, slots=True)
class Command:
    stage: Stage
    executable: str
    arguments: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Completed:
    stage: Stage


@dataclass(frozen=True, slots=True)
class Failed:
    stage: Stage
    exit_code: int


@dataclass(frozen=True, slots=True)
class Unavailable:
    stage: Stage


type Outcome = Completed | Failed | Unavailable


def run(command: Command, root: Path) -> Outcome:
    print(f"check: stage={command.stage.value}", flush=True)
    try:
        result = subprocess.run(
            [command.executable, *command.arguments],
            cwd=root,
            check=False,
        )
    except OSError:
        return Unavailable(command.stage)
    if result.returncode != 0:
        return Failed(command.stage, result.returncode)
    return Completed(command.stage)


def plan(sources: Sources) -> tuple[Command, ...]:
    # `--config` keeps a `pyproject.toml` nearer to a file from giving it weaker settings.
    typed = ("--config", "pyproject.toml", "--", *sources.paths)
    # Ruff reads a file that it is given by name, also when its settings exclude that file.
    linted = ("--no-force-exclude", *typed)
    return (
        Command(Stage.FORMAT, "uv", ("run", "--locked", "ruff", "format", "--check", *linted)),
        Command(Stage.LINT, "uv", ("run", "--locked", "ruff", "check", *linted)),
        Command(Stage.TYPES, "uv", ("run", "--locked", "pyrefly", "check", *typed)),
        Command(
            Stage.TYPES,
            "uv",
            (
                *("run", "--locked", "pyrefly", "coverage", "check"),
                *("--strict", "--fail-under", "100", *typed),
            ),
        ),
        Command(
            Stage.TESTS,
            "uv",
            ("run", "--locked", "pytest", "--numprocesses", "auto", "--dist", "worksteal"),
        ),
    )


def reject_casts(sources: Sources) -> Command:
    """Ruff reports the import of `cast`, not each call, so this rule permits no use at all."""
    paths = (path for path in sources.paths if path.startswith("tools/"))
    # A `noqa` comment must not silence the rule.
    options = ("--ignore-noqa", "--no-force-exclude", "--output-format", "concise")
    return Command(
        Stage.CASTS,
        "uv",
        (
            *("run", "--locked", "ruff", "check", *options),
            "--config",
            "tools/no-cast.toml",
            "--",
            *paths,
        ),
    )


def gate(sources: Sources) -> tuple[Command, ...]:
    """Return every command of the Python gate, in order."""
    return (reject_casts(sources), *plan(sources))
