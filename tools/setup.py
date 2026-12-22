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
"""Explicit checkout setup. uv is a prerequisite, never downloaded implicitly."""

from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

from python_checks.gates import Command, Completed, Stage, run

# The lockfile fixes every version and digest; the audit and funding requests add only network time.
QUIET = ("--no-audit", "--no-fund")


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    commands = (
        Command(Stage.SETUP, "uv", ("sync", "--locked", "--group", "refactor")),
        Command(Stage.SETUP, "npm", ("ci", "--ignore-scripts", *QUIET)),
        Command(Stage.SETUP, "npm", ("ci", "--ignore-scripts", *QUIET, "--prefix", "docs/tooling")),
    )
    # Each command installs into its own directory, so they can run side by side.
    with ThreadPoolExecutor(len(commands)) as pool:
        outcomes = tuple(pool.map(run, commands, repeat(root)))
    return 0 if all(isinstance(outcome, Completed) for outcome in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
