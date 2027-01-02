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
"""Hold the findings of one detector to a baseline that can only shrink.

`check` compares one detector report with the baseline. More findings than a row permits fail,
and so do fewer: a stale row would let a repaired finding return unnoticed. With `--since REV`,
the baseline must also permit no more findings of a rule than it did at the merge base of REV
and HEAD, and must still name each rule. `adopt` writes the first baseline, and never replaces one.

A row is PATH, RULE, and COUNT, separated by tabs. A rule without findings keeps the row RULE and
0, so that a repaired rule is never taken for a new one. A line that starts with # is a comment.
A count does not say which finding is new. A change that repairs one finding and adds another of
the same rule in the same file is HELD.

The report is one JSON object with `schema_version` 1, the number of scanned `files`, every
`findings` entry with `path`, `line`, and `rule`, and every `unparsed` file. This command trusts
the detector for that claim. It cannot show that the detector selected the correct files, that a
rule matches the defect, or that CI runs this check.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Never, TypeGuard, assert_never, override

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

HEADER = "# path\trule\tcount\n"


class Outcome(StrEnum):
    HELD = "HELD"
    VIOLATIONS = "VIOLATIONS"
    ADOPTED = "ADOPTED"
    BASELINE_EXISTS = "BASELINE_EXISTS"
    INVALID_BASELINE = "INVALID_BASELINE"
    INVALID_REPORT = "INVALID_REPORT"
    INCOMPLETE_REPORT = "INCOMPLETE_REPORT"
    UNREADABLE_INPUT = "UNREADABLE_INPUT"
    UNWRITABLE_BASELINE = "UNWRITABLE_BASELINE"
    GIT_FAILED = "GIT_FAILED"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"


class UnusableError(Exception):
    """The evidence cannot support a verdict; `outcome` names the reason."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


@dataclass(frozen=True, slots=True, order=True)
class Key:
    path: str
    rule: str


@dataclass(frozen=True, slots=True)
class Baseline:
    """`cleared` holds the rules that permit no finding. No rule is in both parts."""

    rows: Mapping[Key, int]
    cleared: frozenset[str]


@dataclass(frozen=True, slots=True)
class Report:
    files: int
    lines: Mapping[Key, tuple[int, ...]]


@dataclass(frozen=True, slots=True)
class Added:
    """More findings than the row permits. Every line is listed."""

    path: str
    rule: str
    allowed: int
    lines: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Stale:
    """Fewer findings than the row permits. `row` replaces it; an empty `row` deletes it.

    One row of a rule that has no findings left becomes the zero row of that rule.
    """

    path: str
    rule: str
    allowed: int
    found: int
    row: str


@dataclass(frozen=True, slots=True)
class Raised:
    """The baseline permits more findings of a rule than it did at the merge base."""

    rule: str
    before: int
    after: int


@dataclass(frozen=True, slots=True)
class Dropped:
    """The baseline at the merge base names this rule, and the current one does not. Add `row`."""

    rule: str
    row: str


@dataclass(frozen=True, slots=True)
class Change:
    """What the baseline permits now, compared with the merge base."""

    raised: tuple[Raised, ...]
    dropped: tuple[Dropped, ...]
    adopted: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NotCompared:
    """No earlier baseline was requested."""


@dataclass(frozen=True, slots=True)
class NoEarlierBaseline:
    """The merge base holds no baseline, so this change adopts it."""

    commit: str


@dataclass(frozen=True, slots=True)
class EarlierBaseline:
    commit: str
    baseline: Baseline


type Earlier = NotCompared | NoEarlierBaseline | EarlierBaseline


@dataclass(frozen=True, slots=True)
class Check:
    baseline: Path
    report: Path
    since: str | None


@dataclass(frozen=True, slots=True)
class Adopt:
    baseline: Path
    report: Path


type Command = Check | Adopt


def mapping(value: object) -> TypeGuard[dict[object, object]]:
    return isinstance(value, dict)


def sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def whole_number(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def portable(path: str) -> bool:
    """Accept only a path that names the same file in every checkout."""
    pure = PurePosixPath(path)
    return (
        path not in {"", "."}
        and str(pure) == path
        and not pure.is_absolute()
        and ".." not in pure.parts
        and "\\" not in path
        and path.isprintable()
    )


def token(rule: str) -> bool:
    return rule.isprintable() and rule == rule.strip() and bool(rule) and not rule.startswith("#")


def invalid_report(detail: str) -> Never:
    raise UnusableError(Outcome.INVALID_REPORT, detail)


def parse_finding(index: int, entry: object) -> tuple[Key, int]:
    where = f"findings[{index}]"
    if not mapping(entry):
        invalid_report(f"{where} is not an object")
    path, rule, line = entry.get("path"), entry.get("rule"), entry.get("line")
    if not isinstance(path, str) or not portable(path):
        invalid_report(f"{where}: path must be relative to the repository root, with `/`")
    # A detector uses `kind` for a problem with its own directives. Repair it; never record it.
    if entry.get("kind", "RULE") != "RULE":
        invalid_report(f"{where}: {path}:{line} is a {entry.get('kind')}, not a rule finding")
    if not isinstance(rule, str) or not token(rule):
        invalid_report(f"{where}: rule must be printable text")
    if not whole_number(line) or line == 0:
        invalid_report(f"{where}: line must be 1 or more")
    return Key(path, rule), line


def parse_report(text: str) -> Report:
    try:
        document: object = json.loads(text)
    except ValueError as error:
        invalid_report(str(error))
    if not mapping(document) or document.get("schema_version") != 1:
        invalid_report("the report must be one JSON object with schema_version 1")
    files, unparsed = document.get("files"), document.get("unparsed")
    if not whole_number(files) or files == 0 or not sequence(unparsed):
        detail = f"the report proves no scan: type {document.get('type')}, files {files}"
        raise UnusableError(Outcome.INCOMPLETE_REPORT, detail)
    if unparsed:
        detail = f"the detector did not read {len(unparsed)} places: {json.dumps(unparsed[:5])}"
        raise UnusableError(Outcome.INCOMPLETE_REPORT, detail)
    if document.get("base") is not None:
        detail = "the report covers only changed lines; scan every file"
        raise UnusableError(Outcome.INCOMPLETE_REPORT, detail)
    findings = document.get("findings")
    if not sequence(findings):
        invalid_report("findings must be an array")
    lines: defaultdict[Key, list[int]] = defaultdict(list)
    for index, entry in enumerate(findings):
        key, line = parse_finding(index, entry)
        lines[key].append(line)
    return Report(files, {key: tuple(sorted(found)) for key, found in lines.items()})


@dataclass(frozen=True, slots=True)
class Permitted:
    key: Key
    count: int


@dataclass(frozen=True, slots=True)
class Cleared:
    rule: str


@dataclass(frozen=True, slots=True)
class Malformed:
    reason: str


def render_path(path: str) -> str:
    """Write `./` before a leading `#`, because a line that starts with `#` is a comment."""
    return f"./{path}" if path.startswith("#") else path


def parse_path(cell: str) -> str:
    return cell.removeprefix("./") if cell.startswith("./#") else cell


def parse_permitted(cell: str, rule: str, count: str) -> Permitted | Malformed:
    path = parse_path(cell)
    if not portable(path):
        return Malformed("the path must be relative to the repository root, with `/`")
    if not token(rule):
        return Malformed("the rule must be printable text")
    if not (count.isascii() and count.isdigit()) or count.startswith("0"):
        return Malformed("the count must be 1 or more, without leading zeros")
    return Permitted(Key(path, rule), int(count))


def parse_cleared(rule: str, count: str) -> Cleared | Malformed:
    if not token(rule):
        return Malformed("the rule must be printable text")
    if count != "0":
        return Malformed("a row without a path must have the count 0")
    return Cleared(rule)


def parse_row(line: str) -> Permitted | Cleared | Malformed:
    match line.split("\t"):
        case [path, rule, count]:
            return parse_permitted(path, rule, count)
        case [rule, count]:
            return parse_cleared(rule, count)
        case _:
            return Malformed("a row is PATH, RULE, and COUNT, or RULE and 0, separated by tabs")


def parse_baseline(text: str, source: str) -> Baseline:
    rows: dict[Key, int] = {}
    cleared: set[str] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        if not line or line.startswith("#"):
            continue
        match parse_row(line):
            case Permitted(key=key, count=count) if key not in rows:
                rows[key] = count
                continue
            case Cleared(rule=rule) if rule not in cleared:
                cleared.add(rule)
                continue
            case Permitted() | Cleared():
                reason = "another row has the same path and rule, or the same cleared rule"
            case Malformed(reason=reason):
                pass
        raise UnusableError(Outcome.INVALID_BASELINE, f"{source}:{number}: {reason}")
    if both := sorted(cleared & {key.rule for key in rows}):
        detail = f"{source}: {both[0]} has a zero row and rows with findings"
        raise UnusableError(Outcome.INVALID_BASELINE, detail)
    return Baseline(rows, frozenset(cleared))


def render_row(key: Key, count: int) -> str:
    return f"{render_path(key.path)}\t{key.rule}\t{count}"


def render_cleared(rule: str) -> str:
    return f"{rule}\t0"


def compare(baseline: Baseline, report: Report) -> tuple[list[Added], list[Stale]]:
    added: list[Added] = []
    stale: list[Stale] = []
    named = {key.rule for key in report.lines}
    for key in sorted(baseline.rows.keys() | report.lines.keys()):
        allowed, lines = baseline.rows.get(key, 0), report.lines.get(key, ())
        if len(lines) > allowed:
            added.append(Added(key.path, key.rule, allowed, lines))
        elif len(lines) < allowed:
            if lines:
                row = render_row(key, len(lines))
            elif key.rule in named:
                row = ""
            else:
                row = render_cleared(key.rule)
                named.add(key.rule)
            stale.append(Stale(key.path, key.rule, allowed, len(lines), row))
    return added, stale


def totals(baseline: Baseline) -> dict[str, int]:
    """Count the permitted findings of each rule that the baseline names."""
    result = Counter(dict.fromkeys(baseline.cleared, 0))
    for key, count in baseline.rows.items():
        result[key.rule] += count
    return dict(sorted(result.items()))


def change(earlier: Earlier, current: Baseline) -> Change:
    """Return how the permitted findings of each rule changed.

    Totals per rule let a moved or split file keep its rows under a new path.
    """
    after = totals(current)
    match earlier:
        case NotCompared():
            return Change((), (), ())
        case NoEarlierBaseline():
            return Change((), (), tuple(after))
        case EarlierBaseline(baseline=baseline):
            before = totals(baseline)
            return Change(
                raised=tuple(
                    Raised(rule, before[rule], count)
                    for rule, count in after.items()
                    if rule in before and count > before[rule]
                ),
                dropped=tuple(
                    Dropped(rule, render_cleared(rule)) for rule in before if rule not in after
                ),
                adopted=tuple(rule for rule in after if rule not in before),
            )
        case _:
            assert_never(earlier)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise UnusableError(Outcome.UNREADABLE_INPUT, f"{path}: {error}") from error


# These variables point Git at another repository or index, for example inside a hook.
LOCATION_VARIABLES = frozenset(
    {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_DIR",
        "GIT_INDEX_FILE",
        "GIT_NAMESPACE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_PREFIX",
        "GIT_WORK_TREE",
    }
)


def git(directory: Path, *arguments: str) -> str:
    environment = {key: value for key, value in os.environ.items() if key not in LOCATION_VARIABLES}
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), *arguments],
            capture_output=True,
            check=False,
            env=environment,
        )
    except OSError as error:
        raise UnusableError(Outcome.GIT_FAILED, f"cannot start git: {error}") from error
    if result.returncode:
        detail = f"git {arguments[0]}: {result.stderr.decode(errors='replace').strip()}"
        raise UnusableError(Outcome.GIT_FAILED, detail)
    try:
        return result.stdout.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UnusableError(Outcome.UNREADABLE_INPUT, f"git {arguments[0]}: {error}") from error


def read_earlier(baseline: Path, revision: str | None) -> Earlier:
    if revision is None:
        return NotCompared()
    directory, name = baseline.resolve().parent, baseline.name
    commit = git(directory, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
    base = git(directory, "merge-base", commit.strip(), "HEAD").strip()
    # `ls-tree` reads names relative to the directory, and prints nothing for an absent file.
    if not git(directory, "--literal-pathspecs", "ls-tree", "--name-only", base, "--", name):
        return NoEarlierBaseline(base)
    text = git(directory, "show", f"{base}:./{name}")
    return EarlierBaseline(base, parse_baseline(text, f"{base[:12]}:{name}"))


def base_commit(earlier: Earlier) -> str | None:
    match earlier:
        case NotCompared():
            return None
        case NoEarlierBaseline(commit=commit) | EarlierBaseline(commit=commit):
            return commit
        case _:
            assert_never(earlier)


def check(command: Check) -> tuple[Outcome, dict[str, object]]:
    baseline = parse_baseline(read(command.baseline), str(command.baseline))
    report = parse_report(read(command.report))
    earlier = read_earlier(command.baseline, command.since)
    added, stale = compare(baseline, report)
    changed = change(earlier, baseline)
    violated = added or stale or changed.raised or changed.dropped
    return Outcome.VIOLATIONS if violated else Outcome.HELD, {
        "files": report.files,
        "base": base_commit(earlier),
        "totals": totals(baseline),
        "adopted_rules": changed.adopted,
        "added": [asdict(item) for item in added],
        "stale": [asdict(item) for item in stale],
        "raised": [asdict(item) for item in changed.raised],
        "dropped": [asdict(item) for item in changed.dropped],
    }


def write_new(path: Path, text: str) -> None:
    """Create a file. A failed write leaves no part of it, because that part would block a retry."""
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        try:
            _ = stream.write(text)
            stream.flush()
        except OSError:
            path.unlink()
            raise


def adopt(command: Adopt) -> tuple[Outcome, dict[str, object]]:
    report = parse_report(read(command.report))
    rows = {key: len(lines) for key, lines in report.lines.items()}
    text = HEADER + "".join(f"{render_row(key, rows[key])}\n" for key in sorted(rows))
    try:
        write_new(command.baseline, text)
    except FileExistsError as error:
        detail = f"{command.baseline} exists. Edit the rows that `check` names."
        raise UnusableError(Outcome.BASELINE_EXISTS, detail) from error
    except OSError as error:
        raise UnusableError(Outcome.UNWRITABLE_BASELINE, str(error)) from error
    return Outcome.ADOPTED, {
        "files": report.files,
        "rows": len(rows),
        "totals": totals(Baseline(rows, frozenset())),
    }


def exit_code(outcome: Outcome) -> int:
    match outcome:
        case Outcome.HELD | Outcome.ADOPTED:
            return 0
        case Outcome.VIOLATIONS:
            return 1
        case (
            Outcome.BASELINE_EXISTS
            | Outcome.INVALID_BASELINE
            | Outcome.INVALID_REPORT
            | Outcome.INCOMPLETE_REPORT
            | Outcome.UNREADABLE_INPUT
            | Outcome.UNWRITABLE_BASELINE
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


@dataclass(slots=True)
class Values(argparse.Namespace):
    command: str = ""
    baseline: Path = Path()
    report: Path = Path()
    since: str | None = None


def parse_arguments(argv: Sequence[str] | None) -> Command:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    checker = commands.add_parser("check", help="compare a report with the baseline")
    adopter = commands.add_parser("adopt", help="write the first baseline")
    for command in (checker, adopter):
        _ = command.add_argument("--baseline", type=Path, required=True)
        _ = command.add_argument("--report", type=Path, required=True, help="the detector's JSON")
    _ = checker.add_argument(
        "--since", metavar="REV", help="reject a rule that grew or left the baseline since REV"
    )
    values = parser.parse_args(argv, Values())
    if values.command == "adopt":
        return Adopt(values.baseline, values.report)
    return Check(values.baseline, values.report, values.since)


def run(command: Command) -> tuple[Outcome, dict[str, object]]:
    match command:
        case Check():
            return check(command)
        case Adopt():
            return adopt(command)
        case _:
            assert_never(command)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        outcome, evidence = run(parse_arguments(argv))
    except UnusableError as error:
        outcome, evidence = error.outcome, {"detail": error.detail}
    print(json.dumps({"schema_version": 1, "type": outcome, **evidence}))
    return exit_code(outcome)


if __name__ == "__main__":
    raise SystemExit(main())
