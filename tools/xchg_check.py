"""Hold the tree of every host, and what xchg reports about it, to exact findings.

xchg must ingest each published tree and project it back unchanged. `CHECK_FINDINGS` states the
exact findings of `xchg check` for each tree.

A hook that a host cannot hold is dropped or changed with a finding, and the tree stays valid.
So `HOOK_FINDINGS` states every finding about a hook that the projection to each host reports.
`PRELOAD_FINDINGS` does the same for the skills that an agent preloads.

The run fails when a tree has other findings than its table, and the report names the difference.
xchg comes from the commit pinned in `tools/xchg.json`, fetched once into the user cache.
`XCHG_HOME` selects a local checkout instead, for development. The `xchg` field of the report
names the pinned commit or the override.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TypeGuard

from xchg_ir import Harness
from xchg_project import Output, Run, XchgError, checkout, describe, launch, prepare, project

ROOT = Path(__file__).resolve().parent.parent
USAGE = "Use xchg_check.py without arguments"
# The finding codes that `xchg check` reports for the published tree of each host, in its order.
CHECK_FINDINGS: dict[Harness, tuple[str, ...]] = {
    Harness.CODEX: (),
    Harness.GITHUB_COPILOT: (),
    Harness.AMP: (),
    Harness.PI: (),
    Harness.CLAUDE: (),
}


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
# This is code, so no regeneration can accept a lost hook.
HOOK_FINDINGS: dict[Harness, tuple[Finding, ...]] = {
    Harness.CODEX: (),
    Harness.GITHUB_COPILOT: (
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks.json",
            "Translated 3 hook file(s) to Copilot's single hooks document",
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
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json:PreToolUse[0]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
            'STATUS_NOT_WRITTEN "Checking which skill governs the edit": '
            "the target shows no status message for the hook",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json:PreToolUse[1]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools; "
            'STATUS_NOT_WRITTEN "Checking which skill governs the command": '
            "the target shows no status message for the hook",
        ),
    ),
    # xchg reports nothing here, because the emitter ships each hook of these two as a plain file.
    # `test_registered_hooks.py` states every hook that they do not run.
    Harness.AMP: (),
    Harness.PI: (),
    Harness.CLAUDE: (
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
            "Merged 3 hook files into Claude's single hooks document",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json",
            "${PLUGIN_ROOT} -> ${CLAUDE_PLUGIN_ROOT}; target expansion is unverified",
        ),
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json:PreToolUse[0]",
            "TOOLS_NOT_PROVEN NOT_STATED to EXACT: the hook can start for other tools",
        ),
        # Claude Code has a PowerShell tool, and its matcher `Bash` leaves that tool out.
        Finding(
            "software-engineering",
            "REWRITTEN",
            "hooks/skill-route.hooks.json:PreToolUse[1]",
            "TOOLS_NOT_PROVEN NOT_STATED to NARROWER: the hook can start for other tools",
        ),
    ),
}


def _lost_preloads(host: str) -> tuple[Finding, ...]:
    """What xchg reports for a host that has no field for the skills that an agent preloads."""
    agents = {
        "delivery-steward": "pull-request-lifecycle, github-ci-operations",
        "impact-scout": "semantic-ratchet",
        "proof-reviewer": "tdd, type-driven-design",
        "slice-owner": "tdd, type-driven-design",
    }
    return tuple(
        Finding(
            "software-engineering",
            "DROPPED",
            f"agents/{agent}.agent.md",
            f"Agent '{agent}' preloads {skills}: xchg knows no {host} field for this list",
        )
        for agent, skills in agents.items()
    )


# What the projection to each host reports about the skills that an agent preloads. Each agent with
# a list also names its skills in its instructions, for the hosts that lose the list.
PRELOAD_FINDINGS: dict[Harness, tuple[Finding, ...]] = {
    Harness.CODEX: _lost_preloads("codex"),
    # These two read the list from the agent file, and the emitter writes it as xchg does.
    Harness.GITHUB_COPILOT: (),
    Harness.CLAUDE: (),
    Harness.AMP: _lost_preloads("amp"),
    # Pi loses each list too, and xchg cannot report it: an agent with a role is a prompt there, and
    # a prompt has no list in the IR. `test_xchg_ir.py` states the Pi files of such an agent.
    Harness.PI: (),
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


def check(harness: Harness, home: Path, source: Path) -> tuple[Finding, ...]:
    """Return the findings of `xchg check` for the tree at `source`; no other outcome has any."""
    outcome = parse_check(
        launch(home, "check", "--from", harness.xchg_host, "--source", str(source))
    )
    match outcome:
        case Checked(findings):
            return findings
        case Rejected(diagnostic):
            message = f"xchg check rejected {harness}: {diagnostic}"
        case Malformed(fault):
            message = f"xchg check of {harness} is malformed: {fault}"
    raise XchgError(message)


def changed_checks(checks: dict[Harness, tuple[Finding, ...]]) -> dict[Harness, list[str]]:
    """The observed finding codes of each host whose codes differ from `CHECK_FINDINGS`."""
    codes = {harness: [finding.code for finding in found] for harness, found in checks.items()}
    return {h: found for h, found in codes.items() if found != list(CHECK_FINDINGS[h])}


def hook_findings(findings: tuple[Finding, ...]) -> tuple[Finding, ...]:
    """The findings about hooks. xchg names a hook by its file, or by a `hooks` field.

    Each hook file of a published tree is `hooks.json` or is below `hooks/`. Another subject that
    contains `hooks` is included too, so the rule can only make the comparison stricter.
    """
    return tuple(finding for finding in findings if "hooks" in finding.subject)


def preload_findings(findings: tuple[Finding, ...]) -> tuple[Finding, ...]:
    """The findings about preloaded skills. xchg says `preloads` in the detail of each one."""
    return tuple(finding for finding in findings if "preloads" in finding.detail)


@dataclass(frozen=True)
class FindingChange:
    """How the findings of one host differ from its table; at least one is not empty."""

    missing: tuple[Finding, ...]
    unexpected: tuple[Finding, ...]

    def to_json(self) -> dict[str, list[dict[str, str]]]:
        return {
            "missing": [finding.to_json() for finding in self.missing],
            "unexpected": [finding.to_json() for finding in self.unexpected],
        }


def changed_hooks(projected: dict[Harness, tuple[Finding, ...]]) -> dict[Harness, FindingChange]:
    """The hosts whose projection reports other findings about hooks than `HOOK_FINDINGS`."""
    return _changes(HOOK_FINDINGS, {h: hook_findings(found) for h, found in projected.items()})


def changed_preloads(projected: dict[Harness, tuple[Finding, ...]]) -> dict[Harness, FindingChange]:
    """The hosts whose projection reports other findings than `PRELOAD_FINDINGS`."""
    return _changes(
        PRELOAD_FINDINGS, {h: preload_findings(found) for h, found in projected.items()}
    )


def _changes(
    table: dict[Harness, tuple[Finding, ...]], found: dict[Harness, tuple[Finding, ...]]
) -> dict[Harness, FindingChange]:
    changes: dict[Harness, FindingChange] = {}
    for harness, findings in found.items():
        expected, observed = Counter(table[harness]), Counter(findings)
        if expected != observed:
            changes[harness] = FindingChange(
                tuple((expected - observed).elements()), tuple((observed - expected).elements())
            )
    return changes


def report_projection(harness: Harness, run: Run, out: Output) -> tuple[Finding, ...]:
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


def examine(harness: Harness, run: Run) -> Examined:
    """Project one harness, and check the tree that it publishes."""
    out = Output(run.repository, run.scratch / harness)
    findings = report_projection(harness, run, out)
    return Examined(findings, check(harness, run.xchg.home, out.path))


def main(argv: list[str]) -> int:
    if argv:
        print(USAGE, file=sys.stderr)
        return 2
    ran: dict[str, object] = {}
    try:
        xchg = checkout()
        ran = {"xchg": describe(xchg)}
        with tempfile.TemporaryDirectory(prefix="slopsentral-check-") as temporary:
            run = prepare(ROOT, Path(temporary).resolve(), xchg)
            examined = {harness: examine(harness, run) for harness in Harness}
    except (XchgError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({"type": "CHECK_FAILED", **ran, "message": str(error)}), file=sys.stderr)
        return 1
    checks = {harness: result.checked for harness, result in examined.items()}
    changed = changed_checks(checks)
    projected = {harness: result.findings for harness, result in examined.items()}
    hooks, preloads = changed_hooks(projected), changed_preloads(projected)
    checked = "CHECK_CHANGED" if changed else "FINDINGS_MATCHED"
    agents = "PRELOAD_FINDINGS_CHANGED" if preloads else checked
    report: dict[str, object] = {
        "type": "HOOK_FINDINGS_CHANGED" if hooks else agents,
        **ran,
        "findings": {
            h: [finding.to_json() for finding in result.findings] for h, result in examined.items()
        },
        "checks": {h: [finding.to_json() for finding in found] for h, found in checks.items()},
    }
    if changed:
        report["changedChecks"] = {
            h: {"expected": list(CHECK_FINDINGS[h]), "observed": codes}
            for h, codes in changed.items()
        }
    if hooks:
        report["changedHooks"] = {h: change.to_json() for h, change in hooks.items()}
    if preloads:
        report["changedPreloads"] = {h: change.to_json() for h, change in preloads.items()}
    print(json.dumps(report, indent=2))
    return 1 if changed or hooks or preloads else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
