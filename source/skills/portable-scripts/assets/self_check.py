"""The check that `embed_check.py` copies into a script. It copies only the marked block."""

from __future__ import annotations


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
