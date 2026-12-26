"""The whole check of this project. `pyright`, `ruff` and `python3` come from PATH."""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOTS = ("core", "edge")
RUFF = ("ruff", "check", "--no-cache", "--ignore-noqa", "--config")


def main() -> int:
    # Pyright passes when it reads no file, so look for the files first.
    for root in ROOTS:
        if not any(file.stat().st_size for file in Path(root).rglob("*.py")):
            print(f"NO_INPUT: {root} has no Python source", file=sys.stderr)
            return 2
    # `core` has no path to `edge`, so it cannot import anything from there.
    for command in (
        ("pyright",),
        (*RUFF, "config/ruff.toml", *ROOTS),
        (*RUFF, "config/ruff-pure.toml", "core"),
    ):
        status = subprocess.run(command, check=False).returncode
        if status != 0:
            return status
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "lint.json"
        with report.open("wb") as output:
            lint = subprocess.run(
                ("python3", "checks/python_closed_code.py", *ROOTS), stdout=output, check=False
            )
        # The script gives 1 for a recorded finding too, so the baseline command decides.
        if lint.returncode not in {0, 1}:
            return lint.returncode
        baseline = ("python3", "checks/finding_baseline.py", "check", "--baseline", "baseline.tsv")
        return subprocess.run((*baseline, "--report", report), check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
