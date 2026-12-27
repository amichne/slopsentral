#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = []
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Report prose findings on the lines a change adds, with the policy shipped beside this command.

BLOCKING findings fail the run and, with --github, become error annotations.
ADVISORY findings appear only in the local JSON report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard, assert_never

if TYPE_CHECKING:
    from collections.abc import Iterator

POLICY = Path(__file__).resolve().parents[1]
SKILL = POLICY / "source/skills/controlled-technical-writing"
FORMATS = {".md", ".mdx"}
HUNK = re.compile(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


class Reason(StrEnum):
    UNSAFE_PATH = "UNSAFE_PATH"
    INVALID_REPORT = "INVALID_REPORT"
    ENGINE = "ENGINE"
    ASSESSMENT = "ASSESSMENT"
    INPUT = "INPUT"
    SETUP = "SETUP"


class Tier(StrEnum):
    BLOCKING = "BLOCKING"
    ADVISORY = "ADVISORY"


@dataclass(frozen=True)
class Rejected:
    code: Reason
    detail: str


@dataclass(frozen=True, order=True)
class Finding:
    path: str
    line: int
    column: int
    rule: str
    message: str
    tier: Tier

    def report(self) -> dict[str, object]:
        return {
            "path": self.path,
            "line": self.line,
            "column": self.column,
            "rule": self.rule,
            "message": self.message,
        }


@dataclass(frozen=True)
class Change:
    path: str
    previous: str | None
    deleted: bool = False


def mapping(value: object) -> TypeGuard[Mapping[object, object]]:
    return isinstance(value, Mapping)


def sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", "--literal-pathspecs", "-C", str(repo), *args], stderr=subprocess.PIPE
    )


def commit(repo: Path, ref: str) -> str:
    return (
        git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    )


def revisions(base: str, head: str | None) -> tuple[str, ...]:
    return (base, head) if head else (base,)


def changed(repo: Path, base: str, head: str | None) -> Iterator[Change]:
    fields = iter(
        git(
            repo,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--find-renames",
            "--name-status",
            "-z",
            *revisions(base, head),
            "--",
        )
        .decode()
        .split("\0")
    )
    for status in fields:
        if not status:
            break
        old = next(fields)
        if status.startswith("R"):
            yield Change(next(fields), old)
        else:
            yield Change(old, None if status == "A" else old, status == "D")
    if head is None:
        for name in (
            git(repo, "ls-files", "--others", "--exclude-standard", "-z").decode().split("\0")
        ):
            if name:
                yield Change(name, None)


def generated(repo: Path, head: str | None, names: list[str]) -> set[str]:
    """Read `linguist-generated` from the assessed revision, the only record of generated files."""
    if not names:
        return set()
    source = (f"--source={head}",) if head else ()
    fields = git(repo, "check-attr", "-z", *source, "linguist-generated", "--", *names)
    values = fields.decode().split("\0")
    return {
        values[index]
        for index in range(0, len(values) - 2, 3)
        if values[index + 2] not in {"unspecified", "unset"}
    }


def exclusion(name: str) -> str | None:
    if name.startswith("tools/tests/fixtures/"):
        return "test fixture"
    if name == "CHANGELOG.md":
        return "release notes written by Release Please"
    return None


def added_lines(repo: Path, base: str, head: str | None, change: Change) -> frozenset[int] | None:
    """Return the new-side lines that the change adds or edits; None means every line."""
    if change.previous is None:
        return None
    paths = (change.previous, change.path) if change.previous != change.path else (change.path,)
    diff = git(
        repo,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--find-renames",
        "--unified=0",
        "--no-color",
        *revisions(base, head),
        "--",
        *paths,
    )
    lines: set[int] = set()
    for header in diff.splitlines():
        match = HUNK.match(header)
        if match:
            start, count = int(match[1]), int(match[2] or b"1")
            lines.update(range(start, start + count))
    return frozenset(lines)


def contents(repo: Path, ref: str | None, name: str) -> bytes | Rejected:
    if ref:
        record = git(repo, "ls-tree", "-z", ref, "--", name)
        meta, sep, filename = record.removesuffix(b"\0").partition(b"\t")
        if (
            not sep
            or filename.decode() != name
            or meta.split()[:1] not in ([b"100644"], [b"100755"])
        ):
            return Rejected(Reason.UNSAFE_PATH, "Expected a regular Git blob")
        return git(repo, "cat-file", "blob", meta.split()[2].decode())
    path = repo / name
    if path.resolve() != path or not path.is_file():
        return Rejected(Reason.UNSAFE_PATH, "Expected a regular worktree file")
    return path.read_bytes()


def run_script(
    script: str, args: list[str], cwd: Path
) -> tuple[int, Mapping[object, object]] | Rejected:
    proc = subprocess.run(
        [
            "uv",
            "run",
            "--no-config",
            "--locked",
            "--script",
            str(SKILL / "scripts" / script),
            *args,
        ],
        cwd=cwd,
        capture_output=True,
        check=False,
    )
    if not proc.stdout:
        return Rejected(
            Reason.INVALID_REPORT, f"{script} exited {proc.returncode} without a report"
        )
    report: object = json.loads(proc.stdout)
    if not mapping(report):
        return Rejected(Reason.INVALID_REPORT, script)
    return proc.returncode, report


def engine(root: Path) -> str | Rejected:
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "slopsentral/vale"
    args = ["--destination", str(root / "vale"), "--cache-dir", str(cache)]
    if archive := os.environ.get("TEST_VALE_ARCHIVE"):
        args.extend(["--archive", archive])
    receipt = run_script("install_vale.py", args, root)
    if isinstance(receipt, Rejected):
        return receipt
    status, result = receipt
    executable = result.get("executable")
    if status or result.get("type") != "INSTALLED" or not isinstance(executable, str):
        return Rejected(Reason.ENGINE, str(result.get("code", "invalid installer receipt")))
    return executable


def parse_findings(name: str, alerts: list[object], lines: int) -> tuple[Finding, ...] | Rejected:
    """Parse the assessment's findings once into owned values; any other shape is a rejection."""
    findings: list[Finding] = []
    for alert in alerts:
        if not mapping(alert):
            return Rejected(Reason.INVALID_REPORT, "Invalid finding")
        rule, message, tier, line, span = (
            alert.get(key) for key in ("rule", "message", "tier", "line", "span")
        )
        if not (
            isinstance(rule, str)
            and isinstance(message, str)
            and isinstance(tier, str)
            and tier in Tier.__members__
            and type(line) is int
            and 1 <= line <= lines
            and sequence(span)
            and len(span) == 2  # noqa: PLR2004 - Vale reports [start, end].
            and type(span[0]) is int
        ):
            return Rejected(Reason.INVALID_REPORT, "Invalid finding tier, location, or span")
        findings.append(Finding(name, line, span[0], rule, message, Tier(tier)))
    return tuple(findings)


def assess(work: Path, name: str, data: bytes, binary: str) -> tuple[Finding, ...] | Rejected:
    path = work / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_bytes(data)
    response = run_script(
        "assess_text.py",
        ["--vale-bin", binary, "--glossary", "docs/glossary.json", "--", name],
        work,
    )
    if isinstance(response, Rejected):
        return response
    status, report = response
    failure = report.get("failure")
    if report.get("type") == "REJECTED" and mapping(failure) and failure.get("type") == "NO_PROSE":
        return ()  # A page of code or front matter alone has no prose to assess.
    docs = report.get("documents")
    if status not in (0, 1) or report.get("type") != "ASSESSED":
        return Rejected(Reason.ASSESSMENT, json.dumps(failure or report.get("type")))
    if not sequence(docs) or len(docs) != 1 or not mapping(docs[0]):
        return Rejected(Reason.INVALID_REPORT, "Expected one assessed document")
    doc = docs[0]
    alerts = doc.get("findings")
    if (
        doc.get("path") != name
        or doc.get("sourceSha256") != hashlib.sha256(data).hexdigest()
        or not sequence(alerts)
    ):
        return Rejected(Reason.INVALID_REPORT, "Mismatched document identity or absent findings")
    return parse_findings(name, alerts, len(data.decode().splitlines()))


@dataclass(frozen=True)
class Comparison:
    repo: Path
    base: str
    revision: str | None

    def read(self, work: Path, binary: str, name: str) -> tuple[Finding, ...] | Rejected:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != name:
            return Rejected(Reason.UNSAFE_PATH, "Expected a repository-relative path")
        try:
            raw = contents(self.repo, self.revision, name)
            if isinstance(raw, Rejected):
                return raw
            # Isolate each document so that one path cannot shadow another's directory.
            with tempfile.TemporaryDirectory(dir=work) as directory:
                snapshot = Path(directory)
                (snapshot / "docs").mkdir()
                _ = shutil.copyfile(work / "docs/glossary.json", snapshot / "docs/glossary.json")
                return assess(snapshot, name, raw, binary)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            return Rejected(Reason.INPUT, str(exc))


@dataclass(frozen=True)
class Assessed:
    path: str
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Excluded:
    path: str
    reason: str


@dataclass(frozen=True)
class Failed:
    path: str
    rejected: Rejected


type Outcome = Assessed | Excluded | Failed


def select(target: Comparison) -> tuple[list[tuple[Change, frozenset[int] | None]], list[Outcome]]:
    candidates: list[Change] = []
    outcomes: list[Outcome] = []
    for change in changed(target.repo, target.base, target.revision):
        if Path(change.path).suffix.lower() not in FORMATS:
            continue
        reason = "deleted" if change.deleted else exclusion(change.path)
        if reason:
            outcomes.append(Excluded(change.path, reason))
        else:
            candidates.append(change)
    marked = generated(target.repo, target.revision, [change.path for change in candidates])
    selected: list[tuple[Change, frozenset[int] | None]] = []
    for change in candidates:
        if change.path in marked:
            outcomes.append(Excluded(change.path, "generated"))
            continue
        lines = added_lines(target.repo, target.base, target.revision, change)
        if lines is not None and not lines:
            outcomes.append(Excluded(change.path, "no added lines"))
        else:
            selected.append((change, lines))
    return selected, outcomes


def outcome_report(outcome: Outcome) -> dict[str, object]:
    match outcome:
        case Assessed(path=path, findings=findings):
            return {"path": path, "type": "ASSESSED", "findings": len(findings)}
        case Excluded(path=path, reason=reason):
            return {"path": path, "type": "EXCLUDED", "reason": reason}
        case Failed(path=path, rejected=rejected):
            return {
                "path": path,
                "type": "REJECTED",
                "code": rejected.code.value,
                "reason": rejected.detail,
            }
    assert_never(outcome)


def annotation(path: str, message: str, line: int | None = None, column: int | None = None) -> str:
    def escape(value: str) -> str:
        return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    def prop(value: str) -> str:
        return escape(value).replace(",", "%2C").replace(":", "%3A")

    where = f"file={prop(path)}"
    if line is not None:
        where += f",line={line}"
    if column is not None:
        where += f",col={column}"
    return f"::error {where}::{escape(message)}"


def check(
    repo: Path, requested_base: str, requested_head: str | None, *, annotate: bool
) -> tuple[int, dict[str, object]]:
    head = commit(repo, requested_head or "HEAD")
    base_tip = commit(repo, requested_base)
    base = git(repo, "merge-base", base_tip, head).decode().strip()
    target = Comparison(repo, base, head if requested_head else None)
    selected, outcomes = select(target)
    if selected:
        with tempfile.TemporaryDirectory(prefix="slopsentral-prose-") as tmp:
            root = Path(tmp)
            work = root / "documents"
            try:
                (work / "docs").mkdir(parents=True)
                _ = shutil.copyfile(POLICY / "docs/glossary.json", work / "docs/glossary.json")
                binary = engine(root)
            except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                binary = Rejected(Reason.SETUP, str(exc))
            for change, lines in selected:
                result = (
                    binary
                    if isinstance(binary, Rejected)
                    else target.read(work, binary, change.path)
                )
                if isinstance(result, Rejected):
                    outcomes.append(Failed(change.path, result))
                else:
                    scoped = tuple(f for f in result if lines is None or f.line in lines)
                    outcomes.append(Assessed(change.path, scoped))
    outcomes.sort(key=lambda outcome: outcome.path)
    findings = sorted(f for o in outcomes if isinstance(o, Assessed) for f in o.findings)
    blocking = [f for f in findings if f.tier is Tier.BLOCKING]
    advisory = [f for f in findings if f.tier is Tier.ADVISORY]
    failed = [o for o in outcomes if isinstance(o, Failed)]
    status = 2 if failed else 1 if blocking else 0
    if annotate:
        for item in failed:
            print(annotation(item.path, item.rejected.detail), file=sys.stderr)
        for finding in blocking:
            print(
                annotation(
                    finding.path, f"{finding.rule}: {finding.message}", finding.line, finding.column
                ),
                file=sys.stderr,
            )
    report: dict[str, object] = {
        "type": ("PASSED", "BLOCKED", "REJECTED")[status],
        "base": base,
        "baseTip": base_tip,
        "head": target.revision or "WORKTREE",
        "blocking": [f.report() for f in blocking],
        "files": [outcome_report(o) for o in outcomes],
    }
    if not annotate:
        # Advisory findings are for the author; CI reports only what blocks.
        report["advisory"] = [f.report() for f in advisory]
    if not outcomes:
        report["type"] = "NO_PROSE_CHANGES"
    return status, report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("command", choices=["changed"])
    _ = parser.add_argument("--base", default="origin/main")
    _ = parser.add_argument("--head", help="Read this exact commit instead of the worktree")
    _ = parser.add_argument(
        "--github",
        action="store_true",
        help="Annotate BLOCKING findings for GitHub and omit ADVISORY findings",
    )
    args = parser.parse_args()
    try:
        repo = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").decode().rstrip("\n"))
        status, report = check(repo, args.base, args.head, annotate=args.github)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        report, status = {"type": "REJECTED", "reason": str(exc)}, 2
    print(json.dumps(report, ensure_ascii=True, sort_keys=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
