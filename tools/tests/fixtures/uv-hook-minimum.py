#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["uv==0.11.32"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Print the path of the oldest uv that the hook scripts accept."""

import sys
from importlib.metadata import distribution
from pathlib import Path

paths = [str(file.locate()) for file in distribution("uv").files or [] if file.name == "uv"]
if len(paths) != 1:
    print(f"uv-hook-minimum: found {len(paths)} executables in the package", file=sys.stderr)
    sys.exit(2)
print(Path(paths[0]).resolve())
