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
"""Report uv lockfiles that name a host outside the allowed set."""

from __future__ import annotations

import json
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import assert_never, cast
from urllib.parse import urlsplit

USAGE = "usage: lock_hosts.py --allow HOST [--allow HOST ...] LOCK [LOCK ...]"


@dataclass(frozen=True, slots=True, order=True)
class Host:
    name: str


@dataclass(frozen=True, slots=True)
class Request:
    allowed: frozenset[Host]
    locks: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class InvalidArguments:
    """The command line did not name an allowed host and a lockfile."""


@dataclass(frozen=True, slots=True)
class Clean:
    lock: Path


@dataclass(frozen=True, slots=True)
class ForeignHosts:
    lock: Path
    hosts: tuple[Host, ...]


@dataclass(frozen=True, slots=True)
class NotALock:
    """The file is not a TOML document with an integer `version`."""

    lock: Path


@dataclass(frozen=True, slots=True)
class Unreadable:
    lock: Path


type LockOutcome = Clean | ForeignHosts | NotALock | Unreadable


def parse_arguments(arguments: list[str]) -> Request | InvalidArguments:
    allowed: set[Host] = set()
    locks: list[Path] = []
    words = iter(arguments)
    for word in words:
        if word == "--allow":
            host = next(words, "")
            if host == "":
                return InvalidArguments()
            allowed.add(Host(host.lower()))
        elif word.startswith("-"):
            return InvalidArguments()
        else:
            locks.append(Path(word))
    if len(allowed) == 0 or len(locks) == 0:
        return InvalidArguments()
    return Request(frozenset(allowed), tuple(locks))


def hosts_in(value: object) -> frozenset[Host]:
    """Collect URL hosts from a parsed TOML value; scalars other than URLs add none."""
    if isinstance(value, str):
        parts = urlsplit(value)
        if parts.scheme in ("http", "https") and parts.hostname is not None:
            return frozenset({Host(parts.hostname)})
        return frozenset()
    if isinstance(value, dict):
        mapping = cast("dict[object, object]", value)
        return frozenset[Host]().union(*(hosts_in(item) for item in mapping.values()))
    if isinstance(value, list):
        items = cast("list[object]", value)
        return frozenset[Host]().union(*(hosts_in(item) for item in items))
    return frozenset()


def classify(lock: Path, raw: bytes, allowed: frozenset[Host]) -> LockOutcome:
    try:
        document: dict[str, object] = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return NotALock(lock)
    if not isinstance(document.get("version"), int):
        return NotALock(lock)
    foreign = hosts_in(document) - allowed
    if len(foreign) == 0:
        return Clean(lock)
    return ForeignHosts(lock, tuple(sorted(foreign)))


def inspect(lock: Path, allowed: frozenset[Host]) -> LockOutcome:
    try:
        raw = lock.read_bytes()
    except OSError:
        return Unreadable(lock)
    return classify(lock, raw, allowed)


def encode(outcome: LockOutcome) -> dict[str, str | list[str]]:
    match outcome:
        case Clean(lock):
            return {"type": "CLEAN", "lock": str(lock)}
        case ForeignHosts(lock, hosts):
            return {"type": "FOREIGN_HOSTS", "lock": str(lock), "hosts": [h.name for h in hosts]}
        case NotALock(lock):
            return {"type": "NOT_A_LOCK", "lock": str(lock)}
        case Unreadable(lock):
            return {"type": "UNREADABLE", "lock": str(lock)}
    assert_never(outcome)


def passed(outcome: LockOutcome) -> bool:
    match outcome:
        case Clean():
            return True
        case ForeignHosts() | NotALock() | Unreadable():
            return False
    assert_never(outcome)


def main(arguments: list[str]) -> int:
    if arguments in (["--help"], ["-h"]):
        print(USAGE)
        return 0
    request = parse_arguments(arguments)
    match request:
        case InvalidArguments():
            print(json.dumps({"type": "INVALID_ARGUMENTS", "usage": USAGE}))
            return 2
        case Request(allowed, locks):
            outcomes = [inspect(lock, allowed) for lock in locks]
    print(json.dumps([encode(outcome) for outcome in outcomes]))
    return 0 if all(passed(outcome) for outcome in outcomes) else 1


def test_only_an_allowed_host_is_clean() -> None:
    lock = Path("job.py.lock")
    raw = b'version = 1\nurl = "https://files.example.test/a.whl"\n'
    host = Host("files.example.test")
    assert classify(lock, raw, frozenset({host})) == Clean(lock)
    assert classify(lock, raw, frozenset()) == ForeignHosts(lock, (host,))
    assert classify(lock, b"not = [toml", frozenset()) == NotALock(lock)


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
