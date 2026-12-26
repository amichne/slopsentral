"""The whole check of this project. `python3` comes from PATH, and the rest from `node_modules`."""

import subprocess
import sys

COMMANDS = (
    ("python3", "-B", "writer/generate.py"),
    # `core` is a project of its own, so it cannot import a file from `edge`.
    ("node_modules/.bin/tsc", "--build"),
    # ESLint fails on a new finding, and also on a recorded finding that no longer occurs.
    ("node_modules/.bin/eslint", "core", "edge"),
)


def main() -> int:
    for command in COMMANDS:
        status = subprocess.run(command, check=False).returncode
        if status != 0:
            return status
    return 0


if __name__ == "__main__":
    sys.exit(main())
