"""Project each Pkl-published harness with xchg and with the native projector, then compare.

The native Pkl projector still publishes Codex, Copilot, Amp, and Pi; xchg publishes
Claude Code (see `xchg_project.py`). This shadow run proves how far xchg reproduces
the native harnesses: each difference is a path and a kind. A reviewed baseline
records the accepted differences. The run fails when the observed set differs from
the baseline in either direction, so the migration can only move by an explicit
baseline change.

The run also holds each published tree to `xchg check`: xchg must ingest the tree and
project it back unchanged. `CHECK_FINDINGS` states the exact findings of each tree, and
`--update-baseline` does not change them.

xchg comes from the commit pinned in `tools/xchg.json`, fetched once into
the user cache. `XCHG_HOME` selects a local checkout instead, for development.
The `xchg` field of the report names the pinned commit or the override.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import project_marketplaces as native
from projection.materialize import TREES, File, Layout
from xchg_ir import HOSTS, ModelError
from xchg_project import Run, XchgError, checkout, describe, launch, prepare, project

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tools/xchg-shadow.json"
EXECUTABLE = 0o111
# The finding codes that `xchg check` reports for each published tree, in its order.
CHECK_FINDINGS: dict[str, tuple[str, ...]] = {
    "codex": (),
    "github-copilot": (),
    "amp": (),
    "pi": (),
}
# Each host whose tree `xchg check` cannot hold to normal form, with the reason.
UNCHECKED: dict[str, str] = {
    "claude": "NOT_NORMAL: a Claude catalog entry may omit its description, but xchg does not "
    "record the omission at ingest and writes the description of plugin.json into the entry",
}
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


def check(harness: str, home: Path, source: Path) -> list[dict[str, str]]:
    """Return the findings of `xchg check` for the tree at `source`; a rejection is an error."""
    result = launch(home, "check", "--from", HOSTS[harness], "--source", str(source))
    if result.returncode:
        message = f"xchg check rejected {harness}: {result.stderr.strip()}"
        raise XchgError(message)
    outcome = json.loads(result.stdout)
    if outcome["type"] != "CHECKED":
        message = f"xchg check of {harness} returned {outcome['type']}"
        raise XchgError(message)
    findings: list[dict[str, str]] = outcome["findings"]
    return findings


def changed_checks(checks: dict[str, list[dict[str, str]]]) -> dict[str, list[str]]:
    """The observed finding codes of each host whose codes differ from `CHECK_FINDINGS`."""
    codes = {harness: [item["code"] for item in found] for harness, found in checks.items()}
    return {h: found for h, found in codes.items() if found != list(CHECK_FINDINGS[h])}


@dataclass(frozen=True)
class Shadowed:
    """One harness: its differences, xchg's projection findings, and its check findings."""

    differences: list[dict[str, str]]
    findings: list[object]
    checked: list[dict[str, str]]


def shadow(harness: str, run: Run, pkl: str) -> Shadowed:
    """Compare one harness, and check the tree that the native projector publishes."""
    expected = native.seal(pkl, Layout(harness, TREES[harness]), run.frozen).files
    out, published = run.scratch / harness, run.scratch / (harness + ".native")
    findings = project(harness, run, out)
    for name, file in expected.items():
        file.write(published / name)
    return Shadowed(
        compare(expected, tree(out)), findings, check(harness, run.xchg.home, published)
    )


def main(argv: list[str]) -> int:
    update = "--update-baseline" in argv
    rest = [a for a in argv if a != "--update-baseline"]
    if rest and (len(rest) != 2 or rest[0] != "--pkl-bin"):  # noqa: PLR2004
        print(USAGE, file=sys.stderr)
        return 2
    pkl = rest[1] if rest else os.environ.get("PKL_BIN", "pkl")
    ran: dict[str, object] = {}
    try:
        xchg = checkout()
        ran = {"xchg": describe(xchg)}
        with tempfile.TemporaryDirectory(prefix="slopsentral-shadow-") as temporary:
            run = prepare(ROOT, Path(temporary).resolve(), xchg)
            results = {harness: shadow(harness, run, pkl) for harness in TREES}
    except (
        XchgError,
        ModelError,
        native.ProjectionError,
        OSError,
        subprocess.SubprocessError,
    ) as error:
        print(json.dumps({"type": "SHADOW_FAILED", **ran, "message": str(error)}), file=sys.stderr)
        return 1
    observed = {harness: result.differences for harness, result in results.items()}
    checks = {harness: result.checked for harness, result in results.items()}
    if update:
        _ = BASELINE.write_text(json.dumps(observed, indent=2) + "\n")
    baseline: dict[str, list[dict[str, str]]] = (
        json.loads(BASELINE.read_bytes()) if BASELINE.is_file() else {}
    )
    matched = baseline == observed
    changed = changed_checks(checks)
    compared = "SHADOW_MATCHED" if matched else "SHADOW_CHANGED"
    report: dict[str, object] = {
        "type": "CHECK_CHANGED" if changed else compared,
        **ran,
        "differences": {h: len(d) for h, d in observed.items()},
        "findings": {harness: result.findings for harness, result in results.items()},
        "checks": checks,
        "unchecked": UNCHECKED,
    }
    if not matched:
        report["unexpected"] = {
            h: [d for d in observed[h] if d not in baseline.get(h, [])] for h in observed
        }
        report["resolved"] = {
            h: [d for d in baseline.get(h, []) if d not in observed.get(h, [])] for h in baseline
        }
    if changed:
        report["changedChecks"] = {
            h: {"expected": list(CHECK_FINDINGS[h]), "observed": codes}
            for h, codes in changed.items()
        }
    print(json.dumps(report, indent=2))
    return 0 if matched and not changed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
