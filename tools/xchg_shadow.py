"""Project each Pkl-published harness with xchg and with the native projector, then compare.

The native Pkl projector still publishes Codex, Copilot, Amp, and Pi; xchg publishes
Claude Code (see `xchg_project.py`). This shadow run proves how far xchg reproduces
the native harnesses: each difference is a path and a kind. A reviewed baseline
records the accepted differences. The run fails when the observed set differs from
the baseline in either direction, so the migration can only move by an explicit
baseline change.

xchg comes from the commit pinned in `tools/xchg.json`, fetched once into
the user cache. `XCHG_HOME` selects a local checkout instead, for development.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import project_marketplaces as native
from projection.materialize import TREES, File, Layout
from xchg_ir import ModelError
from xchg_project import Run, XchgError, prepare, project

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tools/xchg-shadow.json"
EXECUTABLE = 0o111
USAGE = "Use [--update-baseline] [--pkl-bin <path>]"


def tree(root: Path) -> dict[str, File]:
    return {
        path.relative_to(root).as_posix(): File(path.read_bytes(), path.stat().st_mode & 0o777)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def same(path: str, left: File, right: File) -> bool:
    """Equal bytes, or equal JSON values for `.json` files; JSON key order is formatting."""
    if left.data == right.data:
        return True
    if path.endswith(".json"):
        try:
            return bool(json.loads(left.data) == json.loads(right.data))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return False
    return False


def compare(expected: dict[str, File], actual: dict[str, File]) -> list[dict[str, str]]:
    differences: list[dict[str, str]] = []
    for path in sorted(expected.keys() | actual.keys()):
        if path not in actual:
            differences.append({"path": path, "kind": "ONLY_NATIVE"})
        elif path not in expected:
            differences.append({"path": path, "kind": "ONLY_XCHG"})
        elif not same(path, expected[path], actual[path]):
            differences.append({"path": path, "kind": "CONTENT"})
        elif bool(expected[path].mode & EXECUTABLE) != bool(actual[path].mode & EXECUTABLE):
            differences.append({"path": path, "kind": "MODE"})
    return differences


def shadow(harness: str, run: Run, pkl: str) -> tuple[list[dict[str, str]], list[object]]:
    """Compare one harness; return the differences and xchg's findings."""
    expected = native.seal(pkl, Layout(harness, TREES[harness]), run.frozen).files
    out = run.scratch / harness
    findings = project(harness, run, out)
    return compare(expected, tree(out)), findings


def main(argv: list[str]) -> int:
    update = "--update-baseline" in argv
    rest = [a for a in argv if a != "--update-baseline"]
    if rest and (len(rest) != 2 or rest[0] != "--pkl-bin"):  # noqa: PLR2004
        print(USAGE, file=sys.stderr)
        return 2
    pkl = rest[1] if rest else os.environ.get("PKL_BIN", "pkl")
    try:
        with tempfile.TemporaryDirectory(prefix="slopsentral-shadow-") as temporary:
            run = prepare(ROOT, Path(temporary).resolve())
            observed: dict[str, list[dict[str, str]]] = {}
            findings: dict[str, list[object]] = {}
            for harness in TREES:
                observed[harness], findings[harness] = shadow(harness, run, pkl)
    except (
        XchgError,
        ModelError,
        native.ProjectionError,
        OSError,
        subprocess.SubprocessError,
    ) as error:
        print(json.dumps({"type": "SHADOW_FAILED", "message": str(error)}), file=sys.stderr)
        return 1
    if update:
        _ = BASELINE.write_text(json.dumps(observed, indent=2) + "\n")
    baseline: dict[str, list[dict[str, str]]] = (
        json.loads(BASELINE.read_bytes()) if BASELINE.is_file() else {}
    )
    matched = baseline == observed
    report: dict[str, object] = {
        "type": "SHADOW_MATCHED" if matched else "SHADOW_CHANGED",
        "differences": {h: len(d) for h, d in observed.items()},
        "findings": findings,
    }
    if not matched:
        report["unexpected"] = {
            h: [d for d in observed[h] if d not in baseline.get(h, [])] for h in observed
        }
        report["resolved"] = {
            h: [d for d in baseline.get(h, []) if d not in observed.get(h, [])] for h in baseline
        }
    print(json.dumps(report, indent=2))
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
