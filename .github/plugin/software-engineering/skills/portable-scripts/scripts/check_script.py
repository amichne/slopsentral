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
"""Check one standalone script: types, type coverage, lint, format, and its embedded tests.

`SCRIPT --check` starts this file, so that only a check downloads the tools in this file's lock.
PYTHON is the script's own interpreter. The type check and the tests use the packages that it has.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import sysconfig
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, assert_never

USAGE = "usage: check_script.py PYTHON SCRIPT | --check"
LOWEST = re.compile(r'^# requires-python = ">=3\.(\d+)', re.MULTILINE)
# Add pytest after the script's own packages, so that the script's versions of them win.
RUN_TESTS = (
    "import runpy, sys; "
    "sys.path[:] = [path for path in sys.path if path] + [sys.argv.pop(1)]; "
    "runpy.run_module('pytest', run_name='__main__', alter_sys=True)"
)

SITE_PACKAGES = (
    "import json, sysconfig; "
    "print(json.dumps([sysconfig.get_path('purelib'), sysconfig.get_path('platlib')]))"
)

type Stage = Literal["metadata", "types", "coverage", "lint", "format", "tests"]


@dataclass(frozen=True, slots=True)
class Request:
    python: Path
    script: Path


@dataclass(frozen=True, slots=True)
class Checked:
    """Each stage passed."""


@dataclass(frozen=True, slots=True)
class CheckFailed:
    """This stage failed, and no later stage ran."""

    stage: Stage


@dataclass(frozen=True, slots=True)
class InvalidArguments:
    """The command line did not name an interpreter and a script."""


type Outcome = Checked | CheckFailed | InvalidArguments


def parse_arguments(arguments: list[str]) -> Request | InvalidArguments:
    match arguments:
        case [python, script] if python != "" and script != "":
            # Keep a linked interpreter as it is, because the link selects its environment.
            return Request(Path(python).absolute(), Path(script).resolve())
        case _:
            return InvalidArguments()


def lowest_minor(text: str) -> int | None:
    found = LOWEST.search(text)
    return None if found is None else int(found[1])


def link_pytest(directory: Path) -> Path:
    """Show the type check pytest alone, so that another undeclared import still fails."""
    tools = directory / "tools"
    tools.mkdir()
    for package in ("pytest", "_pytest", "pluggy"):
        (tools / package).symlink_to(Path(sysconfig.get_path("purelib"), package))
    return tools


def write_settings(directory: Path, minor: int, python: Path) -> tuple[Path, Path]:
    """Write the settings away from the script, so that a file near it has no effect."""
    types, lint = directory / "pyrefly.toml", directory / "ruff.toml"
    # Name the script's own packages first. Pyrefly puts a configured path before the paths that it
    # finds from the interpreter, and a JSON array of strings is also a TOML array.
    own = subprocess.run(
        (python, "-c", SITE_PACKAGES), stdout=subprocess.PIPE, text=True, check=True
    ).stdout.strip()
    paths = f"{own.removesuffix(']')}, {json.dumps(str(link_pytest(directory)))}]"
    _ = types.write_text(
        f'python-version = "3.{minor}"\npreset = "all"\nenabled-ignores = []\n'
        "infer-with-first-use = false\ncheck-unannotated-defs = true\n"
        'infer-return-types = "never"\nignore-errors-in-generated-code = false\n'
        f"site-package-path = {paths}\n",
        encoding="utf-8",
    )
    _ = lint.write_text(
        f'target-version = "py3{minor}"\nline-length = 100\n[lint]\nselect = ["ALL"]\n'
        'ignore = ["D", "COM812", "ISC001", "E501", "T201", "S603", "S607", "INP001", "S101", "PLR2004"]\n',
        encoding="utf-8",
    )
    return types, lint


def importable(script: Path, directory: Path) -> Path:
    """Give pytest a `.py` name, because it collects no other file."""
    if script.suffix == ".py":
        return script
    module = directory / f"{script.name}.py"
    module.symlink_to(script)
    return module


def check(request: Request) -> Checked | CheckFailed:
    script = request.script
    minor = lowest_minor(script.read_text(encoding="utf-8"))
    if minor is None:
        return CheckFailed("metadata")
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        types, lint = write_settings(directory, minor, request.python)
        tool = (sys.executable, "-P", "-B", "-m")
        typed = ("--config", types, "--python-interpreter-path", request.python, script)
        strict = ("--strict", "--fail-under", "100")
        linted = ("--no-cache", "--config", lint, script)
        pytest = (request.python, "-B", "-c", RUN_TESTS, sysconfig.get_path("purelib"))
        isolated = ("--noconftest", "-p", "no:cacheprovider", "-c", os.devnull)
        module = importable(script, directory)
        stages: tuple[tuple[Stage, tuple[str | Path, ...]], ...] = (
            ("types", (*tool, "pyrefly", "check", *typed)),
            ("coverage", (*tool, "pyrefly", "coverage", "check", *strict, *typed)),
            ("lint", (*tool, "ruff", "check", *linted)),
            ("format", (*tool, "ruff", "format", "--check", *linted)),
            ("tests", (*pytest, "-q", *isolated, f"--rootdir={directory}", module)),
        )
        environment = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
        for stage, command in stages:
            result = subprocess.run(command, stdout=sys.stderr, env=environment, check=False)
            if result.returncode != 0:
                return CheckFailed(stage)
    return Checked()


def run(arguments: list[str]) -> Outcome:
    request = parse_arguments(arguments)
    return request if isinstance(request, InvalidArguments) else check(request)


def encode(outcome: Outcome) -> tuple[dict[str, str], int]:
    match outcome:
        case Checked():
            return {"type": "CHECKED"}, 0
        case CheckFailed(stage):
            return {"type": "CHECK_FAILED", "stage": stage}, 1
        case InvalidArguments():
            return {"type": "INVALID_ARGUMENTS", "usage": USAGE}, 2
    assert_never(outcome)


def main(arguments: list[str]) -> int:
    payload, status = encode(run(arguments))
    print(json.dumps(payload))
    return status


def test_the_lowest_python_comes_from_the_header() -> None:
    header = '# requires-python = ">=3.{},<3.14"\n'
    assert [lowest_minor(header.format(minor)) for minor in (9, 12)] == [9, 12]
    assert lowest_minor("import sys\n") is None


def test_an_interpreter_and_a_script_are_both_necessary() -> None:
    assert parse_arguments(["job.py"]) == InvalidArguments()
    assert parse_arguments(["python", ""]) == InvalidArguments()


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
