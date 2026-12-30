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
"""Publish a checked, formatted copy of a JSON object, or leave the old file as it was."""

from __future__ import annotations

import json
import os
import secrets
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import assert_never, cast

USAGE = "usage: publish_json.py SOURCE DESTINATION | --check"


@dataclass(frozen=True, slots=True)
class Request:
    source: Path
    destination: Path


@dataclass(frozen=True, slots=True)
class Content:
    """Formatted JSON that passed the input check."""

    data: bytes


@dataclass(frozen=True, slots=True)
class Published:
    destination: Path


@dataclass(frozen=True, slots=True)
class Unchanged:
    """The destination already held the content, so this run wrote nothing."""

    destination: Path


@dataclass(frozen=True, slots=True)
class InvalidArguments:
    """The command line did not name a source and a destination."""


@dataclass(frozen=True, slots=True)
class SourceUnreadable:
    source: Path


@dataclass(frozen=True, slots=True)
class SourceInvalid:
    """The source is not a UTF-8 file that holds one JSON object with finite numbers."""

    source: Path


@dataclass(frozen=True, slots=True)
class DestinationUnwritable:
    """The write failed before the replacement, so the old file is still in place."""

    destination: Path


@dataclass(frozen=True, slots=True)
class ResultMismatch:
    """After the replacement, the destination did not hold the published content."""

    destination: Path


type InputFailure = InvalidArguments | SourceUnreadable | SourceInvalid
type PublishOutcome = Published | Unchanged | DestinationUnwritable | ResultMismatch
type Outcome = PublishOutcome | InputFailure


def parse_arguments(arguments: list[str]) -> Request | InvalidArguments:
    match arguments:
        case [source, destination] if source != "" and destination != "":
            return Request(Path(source), Path(destination))
        case _:
            return InvalidArguments()


def load(source: Path) -> Content | SourceUnreadable | SourceInvalid:
    try:
        raw = source.read_bytes()
    except OSError:
        return SourceUnreadable(source)
    try:
        value = cast("object", json.loads(raw.decode("utf-8")))
    except ValueError:  # not UTF-8, not JSON, or an integer that is too long to read
        return SourceInvalid(source)
    if not isinstance(value, dict):
        return SourceInvalid(source)
    document = cast("dict[str, object]", value)
    try:
        # Python reads `NaN` and `1e400`, but JSON has no number for the result.
        text = json.dumps(document, indent=2, sort_keys=True, allow_nan=False)
    except ValueError:
        return SourceInvalid(source)
    return Content(f"{text}\n".encode())


def write_durably(path: Path, data: bytes, mode: int | None) -> None:
    # A copy of a private file must be private from its first byte.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(path, flags, 0o666 if mode is None else 0o600)
    with os.fdopen(descriptor, "wb") as output:
        _ = output.write(data)
        output.flush()
        os.fsync(output.fileno())
    if mode is not None:
        path.chmod(mode)


def replace(target: Path, content: Content) -> None:
    """Make the content visible in one step. Until `os.replace`, the target keeps its old bytes."""
    # The staged file sits beside the target because a rename is atomic only inside one filesystem.
    staged = target.with_name(f".{target.name}.{secrets.token_hex(8)}.staged")
    mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else None
    try:
        write_durably(staged, content.data, mode)
        os.replace(staged, target)  # noqa: PTH105 -- names the one call that commits the change
    finally:
        staged.unlink(missing_ok=True)


def publish(destination: Path, content: Content) -> PublishOutcome:
    try:
        # Follow a symbolic link, so that the replacement keeps the link itself.
        target = destination.resolve()
        if target.exists() and target.read_bytes() == content.data:
            return Unchanged(destination)
        replace(target, content)
    except OSError:
        return DestinationUnwritable(destination)
    try:
        found = target.read_bytes()
    except OSError:
        return ResultMismatch(destination)
    return Published(destination) if found == content.data else ResultMismatch(destination)


def run(arguments: list[str]) -> Outcome:
    request = parse_arguments(arguments)
    if isinstance(request, InvalidArguments):
        return request
    content = load(request.source)
    if isinstance(content, Content):
        return publish(request.destination, content)
    return content


def encode_input_failure(failure: InputFailure) -> tuple[dict[str, str], int]:
    match failure:
        case InvalidArguments():
            return {"type": "INVALID_ARGUMENTS", "usage": USAGE}, 2
        case SourceUnreadable(source):
            return {"type": "SOURCE_UNREADABLE", "source": str(source)}, 3
        case SourceInvalid(source):
            return {"type": "SOURCE_INVALID", "source": str(source)}, 4
    assert_never(failure)


def encode(outcome: Outcome) -> tuple[dict[str, str], int]:
    match outcome:
        case Published(destination):
            return {"type": "PUBLISHED", "destination": str(destination)}, 0
        case Unchanged(destination):
            return {"type": "UNCHANGED", "destination": str(destination)}, 0
        case DestinationUnwritable(destination):
            return {"type": "DESTINATION_UNWRITABLE", "destination": str(destination)}, 5
        case ResultMismatch(destination):
            return {"type": "RESULT_MISMATCH", "destination": str(destination)}, 6
        case InvalidArguments() | SourceUnreadable() | SourceInvalid():
            return encode_input_failure(outcome)
    assert_never(outcome)


def test_a_second_run_changes_nothing(tmp_path: Path) -> None:
    content, destination = Content(b"{}\n"), tmp_path / "out.json"
    assert publish(destination, content) == Published(destination)
    assert publish(destination, content) == Unchanged(destination)
    assert list(tmp_path.iterdir()) == [destination]


def test_the_input_check_names_each_bad_source(tmp_path: Path) -> None:
    source = tmp_path / "in.json"
    assert load(source) == SourceUnreadable(source)
    for text in ("[]", "{", '{"n": NaN}'):
        _ = source.write_text(text, encoding="utf-8")
        assert load(source) == SourceInvalid(source)
    _ = source.write_text('{"b": 1, "a": 2}', encoding="utf-8")
    assert load(source) == Content(b'{\n  "a": 2,\n  "b": 1\n}\n')


def main(arguments: list[str]) -> int:
    if arguments in (["--help"], ["-h"]):
        print(f"{USAGE}\n\n{__doc__}")
        return 0
    payload, status = encode(run(arguments))
    print(json.dumps(payload))
    return status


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
