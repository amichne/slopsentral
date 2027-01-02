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
"""Give one standalone Python script a `--check` option.

The command writes a short managed block before the script's entry point. It also puts the shared
`check_script.py` and its lock beside the script. The tools stay in that lock, so a normal run of
the script never downloads them. Each file is replaced in one step, and the script is last. If the
command stops between these steps, run it again.
`--verify` changes nothing and exits 1 when the block or a shared file is missing or old.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final, assert_never

USAGE = "usage: embed_check.py [--verify] SCRIPT"
SOURCE = Path(__file__).resolve().parents[1] / "assets/self_check.py"
SHARED: Final = Path(__file__).resolve().with_name("check_script.py")
# The first words of the shared file. Another file with the same name does not have them.
IDENTITY = '"""Check one standalone script:'
MARKER = "# >>> self-check"
BLOCK = re.compile(r"^# >>> self-check.*?^# <<< self-check\n", re.MULTILINE | re.DOTALL)
HEADER = re.compile(r"^# /// script\n((?:#.*\n)*?)# ///$", re.MULTILINE)
ENTRY = re.compile(r"^(if __name__ == [\"']__main__[\"']:)$", re.MULTILINE)
PYTHON = re.compile(r'^# requires-python = ">=3\.(?:1[1-9]|[2-9]\d)', re.MULTILINE)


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


@dataclass(frozen=True, slots=True)
class Embedded:
    """The script now holds the current block, with the current shared files beside it."""


@dataclass(frozen=True, slots=True)
class Current:
    """The block and the shared files were already current, so nothing changed."""


@dataclass(frozen=True, slots=True)
class Outdated:
    """`--verify` found a missing or old block or shared file."""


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
class Conflict:
    """A different file already has the name of the shared check, so nothing changed."""

    path: Path


@dataclass(frozen=True, slots=True)
class Unwritable:
    """A file could not be prepared or replaced."""


type Rejected = InvalidArguments | Unreadable | Unsupported
type EmbedFailure = Conflict | Unwritable
type Outcome = Embedded | Current | Outdated | Rejected | EmbedFailure


def parse_arguments(arguments: list[str]) -> Request | InvalidArguments:
    match arguments:
        case ["--verify", script] if script != "":
            return Request(Path(script), verify=True)
        case [script] if script != "" and not script.startswith("-"):
            return Request(Path(script), verify=False)
        case _:
            return InvalidArguments()


def load(path: Path) -> Script | Unreadable | Unsupported:
    try:
        # Follow a symbolic link, so that a replacement keeps the link itself.
        resolved = path.resolve(strict=True)
        text = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return Unreadable()
    header = HEADER.search(text)
    if header is None:
        return Unsupported("PEP 723 header")
    if PYTHON.search(header[1]) is None:
        return Unsupported('requires-python that starts with ">=3.11" or later')
    match ENTRY.split(BLOCK.sub("", text)):
        case [before, line, after]:
            return Script(resolved, text, before.rstrip("\n"), line + after)
        case _:
            return Unsupported('one `if __name__ == "__main__":` line')


def with_block(script: Script) -> str:
    """Put the canonical block before the entry point, in place of any older one."""
    source = SOURCE.read_text(encoding="utf-8")
    return f"{script.before}\n\n\n{source[source.index(MARKER) :]}\n{script.after}"


def lock_of(script: Path) -> Path:
    return script.with_name(f"{script.name}.lock")


def replace(target: Path, data: bytes, mode_from: Path) -> None:
    """Make the new bytes visible in one step, with the mode of another file."""
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".embed-check-") as stage:
        staged = Path(stage, target.name)
        _ = staged.write_bytes(data)
        staged.chmod(mode_from.stat().st_mode)
        _ = staged.replace(target)


def embed(script: Script, *, verify: bool) -> Embedded | Current | Outdated | EmbedFailure:
    beside = script.path.with_name(SHARED.name)
    try:
        # The script is last: when it has the block, the shared files are there.
        planned = (
            (beside, SHARED.read_bytes(), SHARED),
            (lock_of(beside), lock_of(SHARED).read_bytes(), lock_of(SHARED)),
            (script.path, with_block(script).encode(), script.path),
        )
        if beside.is_file() and IDENTITY.encode() not in beside.read_bytes():
            return Conflict(beside)
        changes = [
            (target, data, mode_from)
            for target, data, mode_from in planned
            if not target.is_file() or target.read_bytes() != data
        ]
        if len(changes) == 0:
            return Current()
        if verify:
            return Outdated()
        for target, data, mode_from in changes:
            replace(target, data, mode_from)
    except OSError:
        return Unwritable()
    return Embedded()


def run(arguments: list[str]) -> Outcome:
    request = parse_arguments(arguments)
    if isinstance(request, InvalidArguments):
        return request
    script = load(request.script)
    return embed(script, verify=request.verify) if isinstance(script, Script) else script


def encode_failure(failure: Rejected | EmbedFailure) -> tuple[dict[str, str], int]:
    match failure:
        case InvalidArguments():
            return {"type": "INVALID_ARGUMENTS", "usage": USAGE}, 2
        case Unreadable():
            return {"type": "UNREADABLE"}, 3
        case Unsupported(missing):
            return {"type": "UNSUPPORTED", "missing": missing}, 4
        case Conflict(path):
            return {"type": "CONFLICT", "path": str(path)}, 5
        case Unwritable():
            return {"type": "UNWRITABLE"}, 6
    assert_never(failure)


def encode(outcome: Outcome) -> tuple[dict[str, str], int]:
    match outcome:
        case Embedded():
            return {"type": "EMBEDDED"}, 0
        case Current():
            return {"type": "CURRENT"}, 0
        case Outdated():
            return {"type": "OUTDATED"}, 1
        case InvalidArguments() | Unreadable() | Unsupported() | Conflict() | Unwritable():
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


# >>> self-check: embed_check.py writes this block. Change it there and embed it again.
def self_check() -> None:
    """Give this file to `check_script.py` when the only argument is `--check`, then exit."""
    import json  # noqa: PLC0415 -- the block must not depend on the script's own imports
    import shutil  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    import sys  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    if sys.argv[1:] != ["--check"]:
        return
    script = Path(__file__).resolve()
    check, lock = (script.with_name(f"check_script.py{end}") for end in ("", ".lock"))
    uv = shutil.which("uv")
    missing = ["uv"] if uv is None else []
    missing += [file.name for file in (check, lock) if not file.is_file()]
    if uv is None or len(missing) > 0:
        print(json.dumps({"type": "CHECK_UNAVAILABLE", "missing": missing}))
        raise SystemExit(3)
    command = [uv, "run", "--locked", "--script", str(check), sys.executable, str(script)]
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=False)
    if result.stdout == "":
        # uv reported the cause, such as a stale lock or a registry that it cannot reach.
        print(json.dumps({"type": "CHECK_UNAVAILABLE", "missing": ["locked tools"]}))
        raise SystemExit(3)
    print(result.stdout, end="")
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    self_check()
# <<< self-check

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
