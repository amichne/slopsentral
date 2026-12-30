#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["uv==0.13.13"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Print the path of the first uv that reads a proxy index from the environment.

The checkout pins an older uv. This script's lock supplies the newer one by hash, and leaves
the uv on PATH unchanged.
"""

from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":
    suffix = ".exe" if sys.platform == "win32" else ""
    print(Path(sys.executable).with_name(f"uv{suffix}"))
