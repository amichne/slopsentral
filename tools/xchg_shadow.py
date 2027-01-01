"""Hold every published tree to `xchg check`, and compare xchg with the native projector.

The comparison covers the harnesses in `PKL_HARNESSES`, which the native Pkl projector publishes.
xchg publishes every harness now, so the comparison has no subject: the report lists no harness in
`compared`, and its type is `NOTHING_COMPARED` when the other checks pass. For a compared harness,
each difference is a path and a kind, and the run fails when the observed set differs from the
reviewed baseline in either direction. A baseline for a harness that is not compared fails too.

The run holds the published tree of every host to `xchg check`:
xchg must ingest the tree and project it back unchanged. `CHECK_FINDINGS` states the exact
findings of each tree, and `--update-baseline` does not change them.

A hook that a host cannot hold is dropped or changed with a finding, and the tree stays valid.
So `HOOK_FINDINGS` states every finding about a hook that the projection to each host reports.
The run fails when the two differ, and `--update-baseline` does not change that table either.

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
from collections import Counter
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import TypeGuard

import project_marketplaces as native
from projection.materialize import PKL_HARNESSES, TREES, File, Layout
from xchg_ir import HOSTS, ModelError
from xchg_project import Run, XchgError, checkout, describe, launch, prepare, project

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tools/xchg-shadow.json"
EXECUTABLE = 0o111
# The finding codes that `xchg check` reports for the published tree of each host, in its order.
CHECK_FINDINGS: dict[str, tuple[str, ...]] = {
    "codex": (),
    "github-copilot": (),
    "amp": (),
    "pi": (),
    "claude": (),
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


@dataclass(frozen=True)
class Finding:
    """One value of a published tree that xchg reports."""

    plugin: str
    code: str
    subject: str
    detail: str

    def to_json(self) -> dict[str, str]:
        return asdict(self)


# What the projection to each host reports about hooks: a change here is a change in delivery.
# This is code because `--update-baseline`, and so `generated.py --write`, rewrites the baseline
# file: a routine regeneration could accept a lost hook there.
HOOK_FINDINGS: dict[str, tuple[Finding, ...]] = {
    "codex": (),
    "github-copilot": (
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks.json",
            "Translated 2 hook file(s) to Copilot's single hooks document",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/agent-conduct-context.hooks.json:SessionStart[0]",
            "SOURCES_WIDENED STARTUP RESUME CLEAR COMPACT FORK to EVERY: "
            "the hook runs on every session source; "
            'STATUS_NOT_WRITTEN "Loading agent-conduct policy": '
            "the target shows no status message for the hook",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/generated-edit-guard.hooks.json:PreToolUse[0]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
            'STATUS_NOT_WRITTEN "Checking for edits to generated files": '
            "the target shows no status message for the hook",
        ),
    ),
    "amp": (),
    "pi": (),
    "claude": (
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/agent-conduct-context.hooks.json",
            "${PLUGIN_ROOT} -> ${CLAUDE_PLUGIN_ROOT}; target expansion is unverified",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/generated-edit-guard.hooks.json",
            "${PLUGIN_ROOT} -> ${CLAUDE_PLUGIN_ROOT}; target expansion is unverified",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/generated-edit-guard.hooks.json:PreToolUse[0]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/hooks.json",
            "Merged 2 hook files into Claude's single hooks document",
        ),
    ),
}


@dataclass(frozen=True)
class Checked:
    """xchg projected the tree back unchanged."""

    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Rejected:
    """xchg stopped with an error status; `diagnostic` is what it wrote to stderr."""

    diagnostic: str


@dataclass(frozen=True)
class Malformed:
    """xchg reported success, but its output is not a `CHECKED` report."""

    fault: str


type CheckOutcome = Checked | Rejected | Malformed


def mapping(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def parse_check(result: subprocess.CompletedProcess[str]) -> CheckOutcome:
    """Read the outcome of one `xchg check` process."""
    if result.returncode:
        return Rejected(result.stderr.strip())
    return parse_report(result.stdout)


def parse_report(output: str) -> Checked | Malformed:
    try:
        report: object = json.loads(output)
    except json.JSONDecodeError as error:
        return Malformed(f"it is not JSON: {error}")
    if not mapping(report):
        return Malformed("it is not an object")
    if report.get("type") != "CHECKED":
        return Malformed(f"its type is not CHECKED: {report.get('type')!r}")
    items = report.get("findings")
    if not sequence(items):
        return Malformed("findings is not a list")
    findings = parse_findings(items)
    return findings if isinstance(findings, Malformed) else Checked(findings)


def parse_findings(items: list[object]) -> tuple[Finding, ...] | Malformed:
    findings: list[Finding] = []
    for index, item in enumerate(items):
        finding = parse_finding(item)
        if finding is None:
            return Malformed(f"findings[{index}] is not a finding")
        findings.append(finding)
    return tuple(findings)


def parse_finding(value: object) -> Finding | None:
    if not mapping(value):
        return None
    plugin, code = value.get("plugin"), value.get("code")
    subject, detail = value.get("subject"), value.get("detail")
    if (
        isinstance(plugin, str)
        and isinstance(code, str)
        and isinstance(subject, str)
        and isinstance(detail, str)
    ):
        return Finding(plugin, code, subject, detail)
    return None


def check(harness: str, home: Path, source: Path) -> tuple[Finding, ...]:
    """Return the findings of `xchg check` for the tree at `source`; no other outcome has any."""
    outcome = parse_check(launch(home, "check", "--from", HOSTS[harness], "--source", str(source)))
    match outcome:
        case Checked(findings):
            return findings
        case Rejected(diagnostic):
            message = f"xchg check rejected {harness}: {diagnostic}"
        case Malformed(fault):
            message = f"xchg check of {harness} is malformed: {fault}"
    raise XchgError(message)


def changed_checks(checks: dict[str, tuple[Finding, ...]]) -> dict[str, list[str]]:
    """The observed finding codes of each host whose codes differ from `CHECK_FINDINGS`."""
    codes = {harness: [finding.code for finding in found] for harness, found in checks.items()}
    return {h: found for h, found in codes.items() if found != list(CHECK_FINDINGS[h])}


def hook_findings(findings: tuple[Finding, ...]) -> tuple[Finding, ...]:
    """The findings about hooks. xchg names a hook by its file, or by a `hooks` field.

    Each hook file of a published tree is `hooks.json` or is below `hooks/`. Another subject that
    contains `hooks` is included too, so the rule can only make the comparison stricter.
    """
    return tuple(finding for finding in findings if "hooks" in finding.subject)


@dataclass(frozen=True)
class HookChange:
    """How the hook findings of one host differ from `HOOK_FINDINGS`; at least one is not empty."""

    missing: tuple[Finding, ...]
    unexpected: tuple[Finding, ...]

    def to_json(self) -> dict[str, list[dict[str, str]]]:
        return {
            "missing": [finding.to_json() for finding in self.missing],
            "unexpected": [finding.to_json() for finding in self.unexpected],
        }


def changed_hooks(projected: dict[str, tuple[Finding, ...]]) -> dict[str, HookChange]:
    """The hosts whose projection reports other findings about hooks than `HOOK_FINDINGS`."""
    changes: dict[str, HookChange] = {}
    for harness, findings in projected.items():
        expected, observed = Counter(HOOK_FINDINGS[harness]), Counter(hook_findings(findings))
        if expected != observed:
            changes[harness] = HookChange(
                tuple((expected - observed).elements()), tuple((observed - expected).elements())
            )
    return changes


def report_projection(harness: str, run: Run, out: Path) -> tuple[Finding, ...]:
    """Write the tree of one harness to `out`, and return what xchg reports about it."""
    findings = parse_findings(project(harness, run, out))
    if isinstance(findings, Malformed):
        message = f"xchg project of {harness} is malformed: {findings.fault}"
        raise XchgError(message)
    return findings


@dataclass(frozen=True)
class Examined:
    """One harness: xchg's projection findings, and the check findings of its published tree."""

    findings: tuple[Finding, ...]
    checked: tuple[Finding, ...]


@dataclass(frozen=True)
class Shadowed:
    """One harness that the native projector publishes, and how xchg's tree differs."""

    differences: list[dict[str, str]]
    examined: Examined


def shadow(harness: str, run: Run, pkl: str) -> Shadowed:
    """Compare one harness, and check the tree that the native projector publishes."""
    expected = native.seal(pkl, Layout(harness, TREES[harness]), run.frozen).files
    out, published = run.scratch / harness, run.scratch / (harness + ".native")
    findings = report_projection(harness, run, out)
    for name, file in expected.items():
        file.write(published / name)
    examined = Examined(findings, check(harness, run.xchg.home, published))
    return Shadowed(compare(expected, tree(out)), examined)


def examine(harness: str, run: Run) -> Examined:
    """Check the tree of a harness that xchg publishes; there is no native tree to compare."""
    out = run.scratch / harness
    findings = report_projection(harness, run, out)
    return Examined(findings, check(harness, run.xchg.home, out))


type Differences = dict[str, list[dict[str, str]]]


class Comparison(StrEnum):
    """What the comparison with the native projector found."""

    NOTHING_COMPARED = "NOTHING_COMPARED"
    MATCHED = "SHADOW_MATCHED"
    CHANGED = "SHADOW_CHANGED"


def comparison(observed: Differences, baseline: Differences) -> Comparison:
    """Judge the observed differences of each compared harness against the baseline."""
    if observed != baseline:
        return Comparison.CHANGED
    return Comparison.MATCHED if observed else Comparison.NOTHING_COMPARED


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
            shadows = {h: shadow(h, run, pkl) for h in HOSTS if h in PKL_HARNESSES}
            published = {h: examine(h, run) for h in HOSTS if h not in PKL_HARNESSES}
    except (
        XchgError,
        ModelError,
        native.ProjectionError,
        OSError,
        subprocess.SubprocessError,
    ) as error:
        print(json.dumps({"type": "SHADOW_FAILED", **ran, "message": str(error)}), file=sys.stderr)
        return 1
    observed = {harness: result.differences for harness, result in shadows.items()}
    examined = {harness: result.examined for harness, result in shadows.items()} | published
    checks = {harness: result.checked for harness, result in examined.items()}
    if update:
        _ = BASELINE.write_text(json.dumps(observed, indent=2) + "\n")
    baseline: Differences = json.loads(BASELINE.read_bytes()) if BASELINE.is_file() else {}
    compared = comparison(observed, baseline)
    changed = changed_checks(checks)
    hooks = changed_hooks({harness: result.findings for harness, result in examined.items()})
    checked = "CHECK_CHANGED" if changed else compared
    report: dict[str, object] = {
        "type": "HOOK_FINDINGS_CHANGED" if hooks else checked,
        **ran,
        "compared": list(observed),
        "differences": {h: len(d) for h, d in observed.items()},
        "findings": {
            h: [finding.to_json() for finding in result.findings] for h, result in examined.items()
        },
        "checks": {h: [finding.to_json() for finding in found] for h, found in checks.items()},
    }
    if compared is Comparison.CHANGED:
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
    if hooks:
        report["changedHooks"] = {h: change.to_json() for h, change in hooks.items()}
    print(json.dumps(report, indent=2))
    return 1 if compared is Comparison.CHANGED or changed or hooks else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
