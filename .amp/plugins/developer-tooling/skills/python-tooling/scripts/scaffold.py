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
"""Create a local automation project without overwriting an existing path."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def scaffold(destination: Path) -> None:
    assets = Path(__file__).resolve().parents[1] / "assets"
    destination.mkdir(parents=True, exist_ok=False)
    for name in (
        "standalone.py",
        "standalone.py.lock",
        "pyproject.toml",
        "setup.py",
        "setup.py.lock",
        "uv.toml",
    ):
        _ = shutil.copy2(assets / name, destination / name)
    if os.name == "posix":
        command_dir = destination / "bin"
        command_dir.mkdir()
        for command, script in (
            ("text-summary", "standalone.py"),
            ("automation-setup", "setup.py"),
        ):
            (command_dir / command).symlink_to(f"../{script}")
            (command_dir / f"{command}.lock").symlink_to(f"../{script}.lock")
    _ = (destination / ".python-version").write_text("3.12\n", encoding="utf-8")
    _ = (destination / ".gitignore").write_text(
        ".venv/\n__pycache__/\n.pytest_cache/\n.ruff_cache/\n", encoding="utf-8"
    )


def main(arguments: list[str]) -> int:
    match arguments:
        case ["--help"] | ["-h"]:
            print(f"usage: python-scaffold --out PATH\n\n{__doc__}")
            return 0
        case ["--out", path] if path != "":
            destination = Path(path)
        case _:
            print("scaffold: expected --out PATH")
            return 2
    try:
        scaffold(destination)
    except FileExistsError:
        print("scaffold: destination already exists")
        return 2
    except OSError:
        print("scaffold: filesystem setup failed; inspect the destination before retrying")
        return 2
    print(
        f"Created {destination}. Review uv.toml and the setup script, "
        "then run bin/automation-setup there with the available uv."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
