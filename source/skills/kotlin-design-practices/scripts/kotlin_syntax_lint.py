#!/usr/bin/env -S uv run --locked --script
# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["ast-grep-py==0.51.3", "pyyaml==6.0.3"]
# [tool.uv]
# no-build = true
# required-version = ">=0.12.9"
# [[tool.uv.index]]
# name = "pypi"
# url = "https://pypi.org/simple"
# default = true
# ///
"""Scan Kotlin source for the syntax that Kotlin Design Practices prohibits.

This is a syntax lint. It does not resolve types, symbols, aliases, or callers, and it is not
compiler enforcement. CLEAN means that no loaded rule matched the scanned lines. It does not
establish that the design is sound, that a `when` is exhaustive, that a cast is safe, or that a
nullable or primitive boundary holds. A directory scan skips the files that Git ignores.
`--changed-since` compares one Git work tree and does not enter its submodules.
The pinned Kotlin grammar lags the language, so UNPARSED_SOURCE can name a file that compiles.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Never, TypeGuard, assert_never, cast, override

import yaml
from ast_grep_py import SgRoot

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    from ast_grep_py import Config, SgNode

RULES = Path(__file__).resolve().parents[1] / "assets/syntax-lint/rules"
KOTLIN_SUFFIXES = frozenset({".kt", ".kts"})
MARKER = "kotlin-syntax-lint:"
DIRECTIVE = re.compile(r"//\s*kotlin-syntax-lint:\s*allow\s+([\w-]+)(?:\s+--(?:\s+(.*))?)?")
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
DESCRIPTIVE_KEYS = frozenset({"id", "language", "severity", "message", "note", "url", "metadata"})
MATCHING_KEYS = frozenset({"rule", "constraints", "utils"})
SEVERITIES = frozenset({"hint", "info", "warning", "error"})
# A Git hook exports these. They would redirect `git -C` to another repository or index.
HOOK_VARIABLES = frozenset({"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"})


class Outcome(StrEnum):
    CLEAN = "CLEAN"
    FINDINGS = "FINDINGS"
    NO_KOTLIN_FILES = "NO_KOTLIN_FILES"
    UNPARSED_SOURCE = "UNPARSED_SOURCE"
    UNREADABLE_SOURCE = "UNREADABLE_SOURCE"
    MISSING_INPUT = "MISSING_INPUT"
    INVALID_RULES = "INVALID_RULES"
    GIT_FAILED = "GIT_FAILED"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"


class UnusableError(Exception):
    """The evidence cannot support a verdict; `outcome` names the reason."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


class Kind(StrEnum):
    RULE = "RULE"
    SUPPRESSION_MALFORMED = "SUPPRESSION_MALFORMED"
    SUPPRESSION_UNKNOWN_RULE = "SUPPRESSION_UNKNOWN_RULE"
    SUPPRESSION_WITHOUT_REASON = "SUPPRESSION_WITHOUT_REASON"
    SUPPRESSION_UNUSED = "SUPPRESSION_UNUSED"


@dataclass(frozen=True, slots=True)
class LintRule:
    id: str
    message: str
    config: Config


@dataclass(frozen=True, slots=True)
class Finding:
    kind: Kind
    rule: str | None
    path: str
    line: int
    message: str


@dataclass(frozen=True, slots=True)
class Suppressed:
    rule: str
    path: str
    line: int
    reason: str


@dataclass(frozen=True, slots=True)
class Unparsed:
    path: str
    line: int


@dataclass(frozen=True, slots=True)
class Suppression:
    rule: str
    reason: str
    line: int
    target: int


@dataclass(frozen=True, slots=True)
class FileReport:
    findings: tuple[Finding, ...]
    suppressed: tuple[Suppressed, ...]
    unparsed: tuple[Unparsed, ...]


@dataclass(frozen=True, slots=True)
class AllLines:
    """Every line of the file is in scope."""


@dataclass(frozen=True, slots=True)
class AddedLines:
    numbers: frozenset[int]


type Scope = AllLines | AddedLines


@dataclass(frozen=True, slots=True)
class Selection:
    base: str | None
    files: dict[Path, Scope]


@dataclass(frozen=True, slots=True)
class Arguments:
    paths: tuple[Path, ...]
    changed_since: str | None
    rules: Path


def mapping(value: object) -> TypeGuard[dict[object, object]]:
    return isinstance(value, dict)


def invalid_rule(path: Path, reason: str) -> Never:
    raise UnusableError(Outcome.INVALID_RULES, f"{path.name}: {reason}")


def parse_config(path: Path, document: dict[object, object]) -> Config:
    if str(document.get("language")).lower() != "kotlin":
        invalid_rule(path, "language must be Kotlin")
    if not mapping(document.get("rule")):
        invalid_rule(path, "rule is missing")
    # ast-grep owns the matcher grammar. The empty search makes it compile the rule.
    config = cast("Config", {key: document[key] for key in MATCHING_KEYS & document.keys()})
    try:
        _ = SgRoot("", "kotlin").root().find_all(config)
    except Exception as error:  # noqa: BLE001 - ast-grep-py raises bare Exception for a bad rule
        invalid_rule(path, str(error))
    return config


def parse_rule(path: Path) -> LintRule:
    try:
        document: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        invalid_rule(path, str(error))
    if not mapping(document):
        invalid_rule(path, "the document is not a mapping")
    # An ignored key such as `files` would silently change which source a rule covers.
    unsupported = {str(key) for key in document} - DESCRIPTIVE_KEYS - MATCHING_KEYS
    if unsupported:
        invalid_rule(path, f"unsupported keys {sorted(unsupported)}")
    rule_id, message = document.get("id"), document.get("message")
    if not isinstance(rule_id, str) or not re.fullmatch(r"[\w-]+", rule_id):
        invalid_rule(path, "id must use letters, digits, `_`, and `-`")
    if not isinstance(message, str) or not message.strip():
        invalid_rule(path, "message is missing")
    if document.get("severity") not in SEVERITIES:
        invalid_rule(path, f"severity must be one of {sorted(SEVERITIES)}")
    return LintRule(rule_id, message, parse_config(path, document))


def load_rules(directory: Path) -> tuple[LintRule, ...]:
    if not directory.is_dir():
        raise UnusableError(Outcome.INVALID_RULES, f"not a directory: {directory}")
    files = sorted(path for path in directory.iterdir() if path.suffix in {".yml", ".yaml"})
    rules = tuple(parse_rule(path) for path in files)
    if not rules:
        raise UnusableError(Outcome.INVALID_RULES, f"no YAML rule in {directory}")
    repeated = [name for name, count in Counter(rule.id for rule in rules).items() if count > 1]
    if repeated:
        raise UnusableError(Outcome.INVALID_RULES, f"repeated rule ids {repeated}")
    return rules


def anchor(node: SgNode) -> int:
    """Return the line of the operator or keyword, so a long operand does not move the finding."""
    token = next((child for child in node.children() if not child.is_named()), node)
    return token.range().start.line + 1


def is_directive(comment: str) -> bool:
    return comment.lstrip("/*").lstrip().startswith(MARKER)


def parse_suppressions(
    root: SgNode, source: str, path: str, known: frozenset[str]
) -> Iterator[Suppression | Finding]:
    comments = {
        node.range().start.line + 1: node.text().strip()
        for kind in ("line_comment", "multiline_comment")
        for node in root.find_all(kind=kind)
        if is_directive(node.text())
    }
    lines = source.split("\n")
    standalone = {line for line in comments if lines[line - 1].lstrip().startswith("//")}
    for line, comment in sorted(comments.items()):
        match = DIRECTIVE.fullmatch(comment)
        if match is None:
            usage = f"Write `// {MARKER} allow RULE -- REASON`."
            yield Finding(Kind.SUPPRESSION_MALFORMED, None, path, line, usage)
            continue
        rule, reason = match[1], (match[2] or "").strip()
        if rule not in known:
            detail = "The suppression names no loaded rule."
            yield Finding(Kind.SUPPRESSION_UNKNOWN_RULE, rule, path, line, detail)
        elif not reason:
            detail = "The suppression gives no reason after `--`."
            yield Finding(Kind.SUPPRESSION_WITHOUT_REASON, rule, path, line, detail)
        else:
            target = line
            while target in standalone:
                target += 1
            yield Suppression(rule, reason, line, target)


def unparsed_lines(root: SgNode) -> list[int]:
    # The parser recovers from an error with an ERROR node or with an empty inserted token.
    # An empty comment is an artifact of adjacent comments, and an empty file is a legal file.
    nodes = root.find_all({"rule": {"any": [{"kind": "ERROR"}, {"regex": r"\A\z"}]}})
    legal = {"source_file", "multiline_comment"}
    return sorted({node.range().start.line + 1 for node in nodes if node.kind() not in legal})


def in_scope(scope: Scope, line: int) -> bool:
    match scope:
        case AllLines():
            return True
        case AddedLines(numbers):
            return line in numbers
        case _:
            assert_never(scope)


def scan(path: str, source: str, rules: Sequence[LintRule], scope: Scope) -> FileReport:
    root = SgRoot(source, "kotlin").root()
    findings: list[Finding] = []
    suppressions: dict[tuple[str, int], Suppression] = {}
    for item in parse_suppressions(root, source, path, frozenset(rule.id for rule in rules)):
        match item:
            case Finding():
                findings.append(item)
            case Suppression(rule=rule, line=line, target=target):
                if (rule, target) in suppressions:
                    detail = "Another suppression already covers this rule and line."
                    findings.append(Finding(Kind.SUPPRESSION_UNUSED, rule, path, line, detail))
                else:
                    suppressions[rule, target] = item
            case _:
                assert_never(item)
    suppressed: list[Suppressed] = []
    used: set[tuple[str, int]] = set()
    for rule in rules:
        for line in map(anchor, root.find_all(rule.config)):
            suppression = suppressions.get((rule.id, line))
            if suppression is None:
                findings.append(Finding(Kind.RULE, rule.id, path, line, rule.message))
            else:
                used.add((rule.id, line))
                suppressed.append(Suppressed(rule.id, path, line, suppression.reason))
    findings.extend(
        Finding(
            Kind.SUPPRESSION_UNUSED,
            item.rule,
            path,
            item.line,
            f"The rule does not match line {item.target}. Remove the suppression.",
        )
        for key, item in suppressions.items()
        if key not in used
    )
    return FileReport(
        tuple(
            sorted(
                (item for item in findings if in_scope(scope, item.line)),
                key=lambda item: (item.line, item.kind, item.rule or ""),
            )
        ),
        tuple(item for item in suppressed if in_scope(scope, item.line)),
        # A parse error can hide a match anywhere in the file, so the scope does not narrow it.
        tuple(Unparsed(path, line) for line in unparsed_lines(root)),
    )


def git(directory: Path, *arguments: str) -> str:
    environment = {key: value for key, value in os.environ.items() if key not in HOOK_VARIABLES}
    try:
        result = subprocess.run(
            ["git", "--literal-pathspecs", "-C", directory, *arguments],
            capture_output=True,
            check=False,
            env=environment,
        )
    except OSError as error:
        raise UnusableError(Outcome.GIT_FAILED, f"cannot start git: {error}") from error
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        raise UnusableError(Outcome.GIT_FAILED, f"git {arguments[0]}: {detail}")
    return os.fsdecode(result.stdout)


def nul_separated(output: str) -> list[str]:
    return [item for item in output.split("\0") if item]


def is_kotlin(path: Path) -> bool:
    return path.suffix in KOTLIN_SUFFIXES


def kotlin_files(path: Path) -> Iterator[Path]:
    if path.is_file():
        if is_kotlin(path):
            yield path
    elif any((parent / ".git").exists() for parent in (path, *path.parents)):
        listed = git(path, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        for name in nul_separated(listed):
            entry = path / name
            # Git lists a submodule or a nested repository as one directory entry.
            nested = entry.is_dir() and (entry / ".git").exists()
            if nested or (entry.is_file() and is_kotlin(entry)):
                yield from kotlin_files(entry)
    else:
        for directory, _, names in path.walk(on_error=unreadable_directory):
            yield from (directory / name for name in names if is_kotlin(directory / name))


def unreadable_directory(error: OSError) -> Never:
    raise UnusableError(Outcome.UNREADABLE_SOURCE, str(error)) from error


DIFF = ("diff", "-M", "--no-ext-diff", "--no-textconv", "--no-color")


def added_lines(root: Path, base: str, *names: str) -> AddedLines:
    options = ("--unified=0", "--inter-hunk-context=0", "--text")
    patch = git(root, *DIFF, *options, base, "--", *names)
    hunks = ((int(start), int(count or "1")) for start, count in HUNK.findall(patch))
    return AddedLines(
        frozenset(line for start, count in hunks for line in range(start, start + count))
    )


def changed_files(root: Path, base: str) -> Iterator[tuple[Path, Scope]]:
    entries = iter(nul_separated(git(root, *DIFF, "--name-status", "-z", base)))
    for status in entries:
        name = next(entries)
        match status[0]:
            case "R":
                target = next(entries)
                if is_kotlin(Path(target)):
                    yield root / target, added_lines(root, base, name, target)
            case "M" | "T" if is_kotlin(Path(name)):
                yield root / name, added_lines(root, base, name)
            case "A" | "U":
                yield root / name, AllLines()
            case "D" | "M" | "T":
                pass
            case _:
                raise UnusableError(Outcome.GIT_FAILED, f"unexpected diff status {status}")
    untracked = git(root, "ls-files", "-z", "--others", "--exclude-standard")
    yield from ((root / name, AllLines()) for name in nul_separated(untracked))


def select(arguments: Arguments) -> Selection:
    missing = [str(path) for path in arguments.paths if not path.exists()]
    if missing:
        raise UnusableError(Outcome.MISSING_INPUT, f"no such path: {missing}")
    paths = [path.resolve() for path in arguments.paths]
    revision = arguments.changed_since
    if revision is None:
        files = sorted({file for path in paths for file in kotlin_files(path)})
        return Selection(None, dict.fromkeys(files, AllLines()))
    start = paths[0] if paths[0].is_dir() else paths[0].parent
    root = Path(git(start, "rev-parse", "--show-toplevel").removesuffix("\n"))
    outside = [str(path) for path in paths if not path.is_relative_to(root)]
    if outside:
        raise UnusableError(Outcome.GIT_FAILED, f"outside the Git work tree: {outside}")
    commit = git(root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
    base = git(root, "merge-base", commit.strip(), "HEAD").strip()
    changed = {
        file: scope
        for file, scope in changed_files(root, base)
        if is_kotlin(file) and file.is_file() and any(file.is_relative_to(path) for path in paths)
    }
    return Selection(base, dict(sorted(changed.items())))


def read_source(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise UnusableError(Outcome.UNREADABLE_SOURCE, f"{path.name}: {error}") from error


def display(path: Path) -> str:
    current = Path.cwd().resolve()
    return (path.relative_to(current) if path.is_relative_to(current) else path).as_posix()


def verdict(findings: Sequence[Finding], unparsed: Sequence[Unparsed]) -> Outcome:
    if unparsed:
        return Outcome.UNPARSED_SOURCE
    return Outcome.FINDINGS if findings else Outcome.CLEAN


def counts(findings: Iterable[Finding]) -> dict[str, int]:
    tally = Counter(
        item.rule if item.kind is Kind.RULE and item.rule else item.kind.value for item in findings
    )
    return dict(sorted(tally.items()))


def lint(arguments: Arguments) -> tuple[Outcome, dict[str, object]]:
    rules = load_rules(arguments.rules)
    selection = select(arguments)
    if not selection.files:
        return Outcome.NO_KOTLIN_FILES, {"base": selection.base}
    reports = [
        scan(display(path), read_source(path), rules, scope)
        for path, scope in selection.files.items()
    ]
    findings = [item for report in reports for item in report.findings]
    unparsed = [item for report in reports for item in report.unparsed]
    return verdict(findings, unparsed), {
        "base": selection.base,
        "files": len(reports),
        "rules": [rule.id for rule in rules],
        "counts": counts(findings),
        "findings": [asdict(item) for item in findings],
        "suppressed": [asdict(item) for report in reports for item in report.suppressed],
        "unparsed": [asdict(item) for item in unparsed],
    }


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Outcome.CLEAN:
            return 0
        case Outcome.FINDINGS:
            return 1
        case (
            Outcome.NO_KOTLIN_FILES
            | Outcome.UNPARSED_SOURCE
            | Outcome.UNREADABLE_SOURCE
            | Outcome.MISSING_INPUT
            | Outcome.INVALID_RULES
            | Outcome.GIT_FAILED
            | Outcome.INVALID_ARGUMENTS
        ):
            return 2
        case _:
            assert_never(outcome)


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        raise UnusableError(Outcome.INVALID_ARGUMENTS, message)


def parse_arguments(argv: Sequence[str] | None) -> Arguments:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _ = parser.add_argument(
        "paths", nargs="*", type=Path, help="Kotlin files or directories (default: .)"
    )
    _ = parser.add_argument(
        "--changed-since",
        metavar="REV",
        help="report only lines added since the merge base of REV and HEAD, "
        "including uncommitted and untracked files",
    )
    _ = parser.add_argument(
        "--rules", type=Path, default=RULES, help="directory of ast-grep YAML rules"
    )
    values = parser.parse_args(argv)
    return Arguments(tuple(values.paths) or (Path(),), values.changed_since, values.rules)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        outcome, evidence = lint(parse_arguments(argv))
    except UnusableError as error:
        outcome, evidence = error.outcome, {"detail": error.detail}
    print(json.dumps({"schema_version": 1, "type": outcome, **evidence}))
    return exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
