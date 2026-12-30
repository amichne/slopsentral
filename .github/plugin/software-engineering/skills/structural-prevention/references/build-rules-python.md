# Build rules: Python settings

Use this to close the gaps that the [build rules](build-rules.md) probe finds in a
Python build. Paths start at [the assets](../assets/build-rules/rules.json) directory,
except `scripts/`, which starts at the skill directory.

- Merge `python/config/pyrightconfig.json`. It needs Python 3.12 or later.
- Merge `python/config/ruff.toml`, and run Ruff with `--ignore-noqa`.
- Copy `scripts/python_closed_code.py`, and run it on each source directory. It
  uses only the standard library, and its report is input for the
  [baseline command](finding-baseline.md).
