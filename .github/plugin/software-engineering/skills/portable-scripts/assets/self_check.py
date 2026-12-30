"""The launcher that `embed_check.py` copies into a script. It copies only the marked block."""

from __future__ import annotations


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
