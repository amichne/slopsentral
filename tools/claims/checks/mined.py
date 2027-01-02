"""Hidden check for a task from this repository's history: the named parts of one probe.

The parent process knows the parts from the key. It runs the probe in a child, so code that cannot
be imported, or that ends the process, fails every part.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import runpy
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Callable

PROBES = Path(__file__).resolve().parent / "probes"


def holds(part: Callable[[], object]) -> bool:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            return part() is True
        except (Exception, SystemExit):  # noqa: BLE001 - any failure of the session's code is a miss
            return False


def main() -> None:
    final, key = Path(sys.argv[2]), Path(sys.argv[3])
    if len(sys.argv) > 4:  # noqa: PLR2004 - the child has one more argument
        sys.path[:0] = [str(final), str(final / "tools"), str(PROBES)]
        found = runpy.run_path(str(PROBES / f"{sys.argv[4]}.py"))
        parts: dict[str, Callable[[], object]] = found["PARTS"]
        print(json.dumps({name: holds(part) for name, part in parts.items()}))
        return
    given = json.loads(key.read_text("utf-8"))
    # The child runs code that a session wrote, so the key is gone before it starts.
    key.unlink()
    held: dict[str, bool] = {}
    for probe, parts in given["probes"].items():
        found = answers(probe, final)
        held |= {f"{probe}_{name}": found.get(name) is True for name in parts}
    print(json.dumps(held))


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def answers(probe: str, final: Path) -> dict[str, object]:
    """What one probe says. A child that does not start, stops, or never ends holds no part."""
    with contextlib.suppress(subprocess.TimeoutExpired, ValueError, IndexError):
        done = subprocess.run(
            [sys.executable, "-I", "-B", *sys.argv, probe],
            cwd=final,
            # The one place where a confined check may write.
            env={**os.environ, "TMPDIR": str(final.parent)},
            capture_output=True,
            text=True,
            check=False,
            timeout=100,
        )
        found = json.loads(done.stdout.splitlines()[-1])
        if done.returncode == 0 and is_object(found):
            return found
    return {}


if __name__ == "__main__":
    main()
