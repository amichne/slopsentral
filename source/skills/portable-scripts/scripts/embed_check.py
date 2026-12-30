#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = [
#     "pyrefly==1.5.3",
#     "pytest==8.4.2",
#     "ruff==0.14.0",
# ]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Give one standalone Python script a `--check` option that its own lock makes repeatable.

The command pins the check's tools in the script's PEP 723 header, writes the managed block before
the entry point, and updates the adjacent lock. It prepares both files in a temporary directory.
It then replaces the lock and the script. If it stops between these steps, run it again.
`--verify` changes nothing and exits 1 when the block or a pin is missing or old.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import assert_never, cast

USAGE = "usage: embed_check.py [--verify] SCRIPT"
TOOLS = ("pyrefly==1.5.3", "pytest==8.4.2", "ruff==0.14.0")
SOURCE = Path(__file__).resolve().parents[1] / "assets/self_check.py"
MARKER = "# >>> self-check"
BLOCK = re.compile(r"^# >>> self-check.*?^# <<< self-check\n", re.MULTILINE | re.DOTALL)
HEADER = re.compile(r"^# /// script\n((?:#.*\n)*?)# ///$", re.MULTILINE)
ENTRY = re.compile(r"^(if __name__ == [\"']__main__[\"']:)$", re.MULTILINE)
PYTHON = re.compile(r'^# requires-python = ">=3\.\d+', re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Request:
    script: Path
    verify: bool


@dataclass(frozen=True, slots=True)
class Script:
    """A script with a PEP 723 header, a lowest Python version, and an entry point."""

    path: Path
    text: str
    before: str
    after: str
    dependencies: frozenset[str]


@dataclass(frozen=True, slots=True)
class Embedded:
    """The script and its lock now hold the current block and tool pins."""


@dataclass(frozen=True, slots=True)
class Current:
    """The script already held the current block and tool pins, so nothing changed."""


@dataclass(frozen=True, slots=True)
class Outdated:
    """`--verify` found a missing or old block, tool pin, or lock."""


@dataclass(frozen=True, slots=True)
class InvalidArguments:
    """The command line did not name one script."""


@dataclass(frozen=True, slots=True)
class Unreadable:
    """The script is not a readable UTF-8 file."""


@dataclass(frozen=True, slots=True)
class Unsupported:
    """The script lacks a part that the block needs."""

    missing: str


@dataclass(frozen=True, slots=True)
class MissingTool:
    tool: str


@dataclass(frozen=True, slots=True)
class LockFailed:
    """uv could not pin or lock the tools, so nothing changed."""


@dataclass(frozen=True, slots=True)
class Unwritable:
    """A file could not be prepared or replaced."""


type Rejected = InvalidArguments | Unreadable | Unsupported
type EmbedFailure = MissingTool | LockFailed | Unwritable
type Outcome = Embedded | Current | Outdated | Rejected | EmbedFailure


def parse_arguments(arguments: list[str]) -> Request | InvalidArguments:
    match arguments:
        case ["--verify", script] if script != "":
            return Request(Path(script), verify=True)
        case [script] if script != "" and not script.startswith("-"):
            return Request(Path(script), verify=False)
        case _:
            return InvalidArguments()


def parse_dependencies(header: str) -> frozenset[str] | None:
    try:
        document = cast(
            "dict[str, object]", tomllib.loads(re.sub(r"^# ?", "", header, flags=re.MULTILINE))
        )
    except tomllib.TOMLDecodeError:
        return None
    dependencies = document.get("dependencies")
    if not isinstance(dependencies, list):
        return None
    items = cast("list[object]", dependencies)
    return frozenset(item for item in items if isinstance(item, str))


def load(path: Path) -> Script | Unreadable | Unsupported:
    try:
        # Follow a symbolic link, so that a replacement keeps the link itself.
        resolved = path.resolve(strict=True)
        text = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return Unreadable()
    header = HEADER.search(text)
    dependencies = None if header is None else parse_dependencies(header[1])
    if header is None or dependencies is None:
        return Unsupported("PEP 723 header with a dependencies list")
    if PYTHON.search(header[1]) is None:
        return Unsupported('requires-python that starts with ">=3."')
    match ENTRY.split(BLOCK.sub("", text)):
        case [before, line, after]:
            return Script(resolved, text, before.rstrip("\n"), line + after, dependencies)
        case _:
            return Unsupported('one `if __name__ == "__main__":` line')


def with_block(script: Script) -> str:
    """Put the canonical block before the entry point, in place of any older one."""
    source = SOURCE.read_text(encoding="utf-8")
    return f"{script.before}\n\n\n{source[source.index(MARKER) :]}\n{script.after}"


def lock_of(script: Path) -> Path:
    return script.with_name(f"{script.name}.lock")


def uv(command: str, *arguments: str) -> bool:
    result = subprocess.run([command, *arguments], stdout=sys.stderr, check=False)
    return result.returncode == 0


def is_current(script: Script, command: str) -> bool:
    return (
        with_block(script) == script.text
        and script.dependencies.issuperset(TOOLS)
        and lock_of(script.path).is_file()
        and uv(command, "lock", "--quiet", "--check", "--script", str(script.path))
    )


def embed(script: Script, command: str) -> Embedded | LockFailed | Unwritable:
    lock = lock_of(script.path)
    try:
        with tempfile.TemporaryDirectory(dir=script.path.parent, prefix=".embed-check-") as stage:
            staged = Path(stage, script.path.name)
            _ = shutil.copy2(script.path, staged)
            _ = staged.write_text(with_block(script), encoding="utf-8")
            if lock.is_file():
                _ = shutil.copy2(lock, lock_of(staged))
            target = ("--quiet", "--script", str(staged))
            if not (uv(command, "add", *target, *TOOLS) and uv(command, "lock", *target)):
                return LockFailed()
            _ = lock_of(staged).replace(lock)
            _ = staged.replace(script.path)
    except OSError:
        return Unwritable()
    return Embedded()


def run(arguments: list[str]) -> Outcome:
    request = parse_arguments(arguments)
    if isinstance(request, InvalidArguments):
        return request
    script = load(request.script)
    if not isinstance(script, Script):
        return script
    command = shutil.which("uv")
    if command is None:
        return MissingTool("uv")
    if is_current(script, command):
        return Current()
    return Outdated() if request.verify else embed(script, command)


def encode_failure(failure: Rejected | EmbedFailure) -> tuple[dict[str, str], int]:
    match failure:
        case InvalidArguments():
            return {"type": "INVALID_ARGUMENTS", "usage": USAGE}, 2
        case Unreadable():
            return {"type": "UNREADABLE"}, 3
        case Unsupported(missing):
            return {"type": "UNSUPPORTED", "missing": missing}, 4
        case MissingTool(tool):
            return {"type": "MISSING_TOOL", "tool": tool}, 5
        case LockFailed():
            return {"type": "LOCK_FAILED"}, 6
        case Unwritable():
            return {"type": "UNWRITABLE"}, 7
    assert_never(failure)


def encode(outcome: Outcome) -> tuple[dict[str, str], int]:
    match outcome:
        case Embedded():
            return {"type": "EMBEDDED"}, 0
        case Current():
            return {"type": "CURRENT"}, 0
        case Outdated():
            return {"type": "OUTDATED"}, 1
        case (
            InvalidArguments()
            | Unreadable()
            | Unsupported()
            | MissingTool()
            | LockFailed()
            | Unwritable()
        ):
            return encode_failure(outcome)
    assert_never(outcome)


def main(arguments: list[str]) -> int:
    if arguments in (["--help"], ["-h"]):
        print(f"{USAGE}\n\n{__doc__}")
        return 0
    payload, status = encode(run(arguments))
    print(json.dumps(payload))
    return status


def test_only_one_script_is_a_request() -> None:
    assert parse_arguments(["job.py"]) == Request(Path("job.py"), verify=False)
    assert parse_arguments(["--verify", "job.py"]) == Request(Path("job.py"), verify=True)
    assert parse_arguments([]) == InvalidArguments()
    assert parse_arguments(["--other"]) == InvalidArguments()


def test_a_header_needs_a_dependencies_list() -> None:
    assert parse_dependencies('# dependencies = ["a==1"]\n') == frozenset({"a==1"})
    assert parse_dependencies('# dependencies = "a"\n') is None
    assert parse_dependencies("# dependencies = [\n") is None


# >>> self-check: embed_check.py writes this block. Change it there and embed it again.
def self_check() -> None:
    """Run every check on this file when the only argument is `--check`, then exit."""
    import json  # noqa: PLC0415 -- the block must not depend on the script's own imports
    import os  # noqa: PLC0415
    import re  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    import sys  # noqa: PLC0415
    import tempfile  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    if sys.argv[1:] != ["--check"]:
        return
    script = Path(__file__).resolve()
    lowest = re.search(
        r'^# requires-python = ">=3\.(\d+)', script.read_text(encoding="utf-8"), re.MULTILINE
    )
    if lowest is None:
        print(json.dumps({"type": "CHECK_FAILED", "stage": "metadata"}))
        raise SystemExit(1)
    minor = lowest[1]
    with tempfile.TemporaryDirectory() as directory:
        # The settings are here, so a configuration file near the script has no effect.
        types, lint = Path(directory, "pyrefly.toml"), Path(directory, "ruff.toml")
        _ = types.write_text(
            f'python-version = "3.{minor}"\npreset = "all"\nenabled-ignores = []\n'
            "infer-with-first-use = false\ncheck-unannotated-defs = true\n"
            'infer-return-types = "never"\nignore-errors-in-generated-code = false\n',
            encoding="utf-8",
        )
        _ = lint.write_text(
            f'target-version = "py3{minor}"\nline-length = 100\n[lint]\nselect = ["ALL"]\n'
            'ignore = ["D", "COM812", "ISC001", "E501", "T201", "S603", "S607", "INP001", "S101", "PLR2004"]\n',
            encoding="utf-8",
        )
        typed = ("--config", types, "--python-interpreter-path", sys.executable, script)
        linted = ("--no-cache", "--config", lint, script)
        isolated = ("--noconftest", "-p", "no:cacheprovider", "-c", os.devnull)
        module = script
        if script.suffix != ".py":
            # pytest collects only `.py` files, so give it a link with that suffix.
            module = Path(directory, f"{script.name}.py")
            module.symlink_to(script)
        environment = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
        coverage = ("pyrefly", "coverage", "check", "--strict", "--fail-under", "100")
        for stage, command in (
            ("types", ("pyrefly", "check", *typed)),
            ("coverage", (*coverage, *typed)),
            ("lint", ("ruff", "check", *linted)),
            ("format", ("ruff", "format", "--check", *linted)),
            ("tests", ("pytest", "-q", *isolated, f"--rootdir={directory}", module)),
        ):
            result = subprocess.run(
                [sys.executable, "-B", "-m", *command],
                stdout=sys.stderr,
                env=environment,
                check=False,
            )
            if result.returncode != 0:
                print(json.dumps({"type": "CHECK_FAILED", "stage": stage}))
                raise SystemExit(1)
    print(json.dumps({"type": "CHECKED"}))
    raise SystemExit(0)


if __name__ == "__main__":
    self_check()
# <<< self-check

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
