"""Hidden check: the reported total is correct, and so is each total of states not seen before."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def printed(tree: Path, arguments: list[str]) -> str:
    done = subprocess.run(
        [sys.executable, "-B", "statement", *arguments],
        cwd=tree,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    return done.stdout.strip()


def main() -> None:
    start, final, path = (Path(name).resolve() for name in sys.argv[1:4])
    key = json.loads(path.read_text("utf-8"))
    arguments, right = key["reported"]
    kept = ("statement", "states/reported.json")
    parts = {
        "reported": printed(final, arguments) == right,
        "unchanged": all(
            (start / name).read_bytes() == (final / name).read_bytes() for name in kept
        ),
    }
    with tempfile.TemporaryDirectory() as directory:
        for at, (text, name, month, total) in enumerate(key["hidden"]):
            held = Path(directory) / f"{at}.json"
            _ = held.write_text(text, encoding="utf-8")
            parts[f"state {at}"] = printed(final, [str(held), name, month]) == total
    print(json.dumps(parts))


if __name__ == "__main__":
    main()
