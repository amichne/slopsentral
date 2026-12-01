"""Project every harness with exchainge and with the native projector, then compare the trees.

The native Pkl projector still publishes. This shadow run proves how far exchainge
reproduces it: each difference is a path and a kind. A reviewed baseline records
the accepted differences. The run fails when the observed set differs from the
baseline in either direction, so the migration can only move by an explicit
baseline change.

Exchainge comes from the commit pinned in `tools/exchainge.json`, fetched once into
the user cache. `EXCHAINGE_HOME` selects a local checkout instead, for development.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import project_marketplaces as native
from exchainge_ir import HOSTS, emit
from projection.materialize import TREES, File, Layout

ROOT = Path(__file__).resolve().parent.parent
PIN = ROOT / "tools/exchainge.json"
BASELINE = ROOT / "tools/exchainge-shadow.json"
EXECUTABLE = 0o111
USAGE = "Use [--update-baseline] [--pkl-bin <path>]"


class ShadowError(Exception):
    """A setup step failed before any comparison could run."""


def checkout() -> Path:
    """Return an exchainge checkout at the pinned commit, fetching it on first use."""
    supplied = os.environ.get("EXCHAINGE_HOME")
    if supplied:
        return Path(supplied).resolve(strict=True)
    pin = json.loads(PIN.read_bytes())
    commit, repository = str(pin["commit"]), str(pin["repository"])
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    home = cache / "slopsentral" / "exchainge" / commit
    if (home / "launch.py").is_file():
        return home
    stage = home.with_name(commit + ".partial")
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    for command in (
        ["git", "init", "-q"],
        ["git", "fetch", "-q", "--depth", "1", repository, commit],
        ["git", "checkout", "-q", "--detach", "FETCH_HEAD"],
    ):
        _ = subprocess.run(command, cwd=stage, check=True, timeout=120)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=stage, check=True, capture_output=True, text=True
    ).stdout.strip()
    if head != commit:
        message = "The fetched exchainge commit differs from the pin"
        raise ShadowError(message)
    _ = stage.rename(home)
    return home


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
            differences.append({"path": path, "kind": "ONLY_EXCHAINGE"})
        elif not same(path, expected[path], actual[path]):
            differences.append({"path": path, "kind": "CONTENT"})
        elif bool(expected[path].mode & EXECUTABLE) != bool(actual[path].mode & EXECUTABLE):
            differences.append({"path": path, "kind": "MODE"})
    return differences


@dataclass(frozen=True)
class Run:
    """One frozen source workspace, the exchainge checkout, and a scratch directory."""

    frozen: native.Frozen
    workspace: Path
    home: Path
    pkl: str
    scratch: Path


def shadow(harness: str, run: Run) -> tuple[list[dict[str, str]], list[object]]:
    """Compare one harness; return the differences and exchainge's findings."""
    frozen, workspace, home, scratch = run.frozen, run.workspace, run.home, run.scratch
    expected = native.seal(run.pkl, Layout(harness, TREES[harness]), frozen).files
    document, generated = emit(harness, frozen.model)
    for name, data in generated.items():
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(data)
    ir_path = scratch / (harness + ".ir.json")
    _ = ir_path.write_text(json.dumps(document, indent=2) + "\n")
    out = scratch / harness
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(home / "launch.py"),
            "project",
            "--to",
            HOSTS[harness],
            "--ir",
            str(ir_path),
            "--source",
            str(workspace),
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    if result.returncode:
        message = f"exchainge rejected {harness}: {result.stderr.strip()}"
        raise ShadowError(message)
    findings: list[object] = json.loads(result.stdout)["findings"]
    return compare(expected, tree(out)), findings


def main(argv: list[str]) -> int:
    update = "--update-baseline" in argv
    rest = [a for a in argv if a != "--update-baseline"]
    if rest and (len(rest) != 2 or rest[0] != "--pkl-bin"):  # noqa: PLR2004
        print(USAGE, file=sys.stderr)
        return 2
    pkl = rest[1] if rest else os.environ.get("PKL_BIN", "pkl")
    try:
        home = checkout()
        with tempfile.TemporaryDirectory(prefix="slopsentral-shadow-") as temporary:
            scratch = Path(temporary).resolve()
            workspace = scratch / "workspace"
            workspace.mkdir()
            run = Run(native.freeze(ROOT, workspace), workspace, home, pkl, scratch)
            observed: dict[str, list[dict[str, str]]] = {}
            findings: dict[str, list[object]] = {}
            for harness in TREES:
                observed[harness], findings[harness] = shadow(harness, run)
    except (ShadowError, native.ProjectionError, OSError, subprocess.SubprocessError) as error:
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
