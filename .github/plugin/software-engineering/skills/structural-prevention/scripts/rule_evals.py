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
"""Prove that a repository's check rejects one wrong change for each build-time rule.

`run` copies only the declared inputs of a project into disposable directories and runs the check
there. It never changes the project.

1. The unchanged copy must pass in two directories, under two time zones, with the same report. An
   input that nobody declared is absent from the copy, so a check that needs it fails here.
2. Each case edits a new copy. The check must fail with the reason that the case names.
3. Each entry of `programs` adds the programs of `build_rules.py`, one to each new copy.

Every rule needs a case, a program, or an entry in `not_applicable`. A PROVED result covers the
check command and these changes. It does not show that the project obeys the rules, or that CI runs
the command. A copy keeps the environment of the caller and can read an absolute path.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from enum import StrEnum
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Never, assert_never, override

import build_rules
from build_rules import Suite, Verdict, is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

RECORD = "evals.json"
OUTPUT_LINES = 40


class Rule(StrEnum):
    """The 12 build-time rules. A group depends on the groups before it."""

    # Trust the check.
    CHECK_CAN_FAIL = "check-can-fail"
    DECLARED_INPUTS = "declared-inputs"
    DEBT_DECREASES = "debt-decreases"
    # Make each value trustworthy.
    ONE_WAY_IN = "one-way-in"
    DISTINCT_MEANINGS = "distinct-meanings"
    FAILURE_IN_TYPE = "failure-in-type"
    EVERY_CASE = "every-case"
    NO_DROPPED_OUTCOME = "no-dropped-outcome"
    # Compose without hidden dependencies.
    EFFECTS_AT_EDGES = "effects-at-edges"
    INWARD_DEPENDENCIES = "inward-dependencies"
    ONE_AUTHOR = "one-author"
    CLOSED_EXPRESSION = "closed-expression"


# The probe splits one rule in two. A cast or a silenced check is another way into a checked type.
PROBE_RULES: Mapping[str, Rule] = {
    "one-way-in": Rule.ONE_WAY_IN,
    "distinct-meanings": Rule.DISTINCT_MEANINGS,
    "failure-in-type": Rule.FAILURE_IN_TYPE,
    "every-case": Rule.EVERY_CASE,
    "no-catch-all": Rule.EVERY_CASE,
    "no-dropped-outcome": Rule.NO_DROPPED_OUTCOME,
    "no-type-escape": Rule.ONE_WAY_IN,
    "closed-expression": Rule.CLOSED_EXPRESSION,
}


class Outcome(StrEnum):
    PROVED = "PROVED"
    GAPS = "GAPS"
    CONTROL_FAILED = "CONTROL_FAILED"
    COMMAND_UNAVAILABLE = "COMMAND_UNAVAILABLE"
    INVALID_EVALS = "INVALID_EVALS"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"


class Shortfall(StrEnum):
    """Why a rule is not proved."""

    ACCEPTED = "ACCEPTED"
    OTHER_REASON = "OTHER_REASON"
    REPORT_DIFFERS = "REPORT_DIFFERS"
    UNCOVERED = "UNCOVERED"


class UnusableError(Exception):
    """The evidence cannot support a verdict; `outcome` names the reason."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class Write:
    """Add a file, or replace all of it, with the content of a file beside `evals.json`."""

    path: str
    source: Path


@dataclass(frozen=True, slots=True)
class Replace:
    """Change text that occurs exactly once in the file."""

    path: str
    old: str
    new: str


@dataclass(frozen=True, slots=True)
class Delete:
    """Remove every file that the glob matches."""

    glob: str


type Edit = Write | Replace | Delete


@dataclass(frozen=True, slots=True)
class Case:
    name: str
    rule: Rule
    reason: re.Pattern[str]
    edits: tuple[Edit, ...]


@dataclass(frozen=True, slots=True)
class Programs:
    language: str
    source_root: str
    cases: Path
    suite: Suite


@dataclass(frozen=True, slots=True)
class Evals:
    root: Path
    inputs: tuple[str, ...]
    tools: tuple[str, ...]
    command: tuple[str, ...]
    report: str | None
    cases: tuple[Case, ...]
    programs: tuple[Programs, ...]
    not_applicable: Mapping[Rule, str]


@dataclass(frozen=True, slots=True)
class Run:
    passed: bool
    output: str


@dataclass(frozen=True, slots=True)
class Proof:
    rule: Rule
    case: str


@dataclass(frozen=True, slots=True)
class Gap:
    rule: Rule
    case: str
    shortfall: Shortfall
    detail: str


type Judgement = Proof | Gap


def invalid(detail: str) -> Never:
    raise UnusableError(Outcome.INVALID_EVALS, detail)


def text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        invalid(f"{name} must be a string with content")
    return value


def items(value: object, name: str) -> list[object]:
    if not is_list(value):
        invalid(f"{name} must be a list")
    return value


def fields(value: object, name: str, allowed: frozenset[str]) -> dict[object, object]:
    if not is_object(value):
        invalid(f"{name} must be an object")
    unknown = sorted(str(key) for key in value if key not in allowed)
    if unknown:
        invalid(f"{name} has the unknown keys {unknown}")
    return value


def inside(value: object, name: str) -> str:
    """A path or glob that cannot leave the project."""
    path = text(value, name)
    if PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts:
        invalid(f"{name} must stay in the project: {path}")
    return path


def rule(value: object, name: str) -> Rule:
    raw = text(value, name)
    if raw not in set(Rule):
        invalid(f"{name}: {raw} is not one of {sorted(Rule)}")
    return Rule(raw)


def parse_edit(value: object, name: str, directory: Path) -> Edit:
    if not is_object(value):
        invalid(f"{name} must be an object")
    keys = frozenset(str(key) for key in value)
    if keys == {"write", "from"}:
        source = directory / inside(value["from"], f"{name}.from")
        if not source.is_file():
            invalid(f"{name}: no such file {source}")
        return Write(inside(value["write"], f"{name}.write"), source)
    if keys == {"replace", "old", "new"}:
        new = value["new"]
        if not isinstance(new, str):
            invalid(f"{name}.new must be a string")
        path = inside(value["replace"], f"{name}.replace")
        return Replace(path, text(value["old"], f"{name}.old"), new)
    if keys == {"delete"}:
        return Delete(inside(value["delete"], f"{name}.delete"))
    invalid(f"{name} must be `write` and `from`, `replace`, `old` and `new`, or `delete`")


def parse_case(value: object, name: str, directory: Path) -> Case:
    entry = fields(value, name, frozenset({"name", "rule", "reason", "edits"}))
    title = text(entry.get("name"), f"{name}.name")
    edits = items(entry.get("edits"), f"{title}.edits")
    if not edits:
        invalid(f"{title}: a case without an edit is the control")
    raw = text(entry.get("reason"), f"{title}.reason")
    try:
        reason = re.compile(raw)
    except re.error as error:
        invalid(f"{title}: {error}")
    return Case(
        title,
        rule(entry.get("rule"), f"{title}.rule"),
        reason,
        tuple(parse_edit(edit, f"{title}.edits", directory) for edit in edits),
    )


def parse_programs(value: object, name: str, directory: Path) -> Programs:
    entry = fields(value, name, frozenset({"language", "source_root", "cases"}))
    cases = entry.get("cases")
    source = build_rules.ASSETS if cases is None else directory / inside(cases, f"{name}.cases")
    language = text(entry.get("language"), f"{name}.language")
    source_root = inside(entry.get("source_root"), f"{name}.source_root")
    return Programs(language, source_root, source, load_suite(source, language))


def load_suite(cases: Path, language: str) -> Suite:
    try:
        suite = build_rules.load(cases, language)
    except build_rules.UnusableError as error:
        invalid(f"programs: {error.detail}")
    unknown = sorted({case.rule for case in suite.cases} - set(PROBE_RULES))
    if unknown:
        invalid(f"programs: {unknown} belong to no build-time rule")
    return suite


KEYS = frozenset(
    {
        "schema_version",
        "inputs",
        "tools",
        "command",
        "report",
        "cases",
        "programs",
        "not_applicable",
    }
)


def load(root: Path, directory: Path) -> Evals:
    try:
        document: object = json.loads((directory / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        invalid(str(error))
    record = fields(document, RECORD, KEYS)
    if record.get("schema_version") != 1:
        invalid(f"{RECORD} needs `schema_version` 1")
    inputs = tuple(inside(item, "inputs") for item in items(record.get("inputs"), "inputs"))
    command = tuple(text(item, "command") for item in items(record.get("command"), "command"))
    if not inputs or not command:
        invalid("`inputs` and `command` need content")
    report = record.get("report")
    waived = record.get("not_applicable", {})
    if not is_object(waived):
        invalid("not_applicable must be an object")
    cases = tuple(
        parse_case(entry, f"cases[{index}]", directory)
        for index, entry in enumerate(items(record.get("cases", []), "cases"))
    )
    names = [case.name for case in cases]
    if len(set(names)) != len(names):
        invalid("two cases have the same name")
    applied = {rule(key, "not_applicable"): text(why, str(key)) for key, why in waived.items()}
    programs = tuple(
        parse_programs(entry, f"programs[{index}]", directory)
        for index, entry in enumerate(items(record.get("programs", []), "programs"))
    )
    planted = {PROBE_RULES[case.rule] for entry in programs for case in entry.suite.cases}
    contradicted = sorted(({case.rule for case in cases} | planted) & set(applied))
    if contradicted:
        invalid(f"not_applicable: {contradicted} have a case or a program")
    return Evals(
        root,
        inputs,
        tuple(inside(item, "tools") for item in items(record.get("tools", []), "tools")),
        command,
        None if report is None else inside(report, "report"),
        cases,
        programs,
        applied,
    )


def matches(root: Path, glob: str) -> list[Path]:
    """The files that a glob names, or every file below a directory that it names."""
    found = [path for path in root.glob(glob) if path.exists()]
    files = {path for path in found if path.is_file()}
    for directory in (path for path in found if path.is_dir()):
        files |= {path for path in directory.rglob("*") if path.is_file()}
    return sorted(files)


def copy_inputs(evals: Evals, target: Path) -> None:
    for glob in evals.inputs:
        files = matches(evals.root, glob)
        if not files:
            invalid(f"inputs: {glob} matches no file")
        for file in files:
            copy = target / file.relative_to(evals.root)
            copy.parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.copy2(file, copy)
    for tool in evals.tools:
        source = evals.root / tool
        if not source.exists():
            invalid(f"tools: {tool} does not exist; install it first")
        link = target / tool
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(source.resolve())


def private(path: Path, target: Path) -> Path:
    """Refuse a path through a linked tool, because the project owns the file behind the link."""
    if not path.resolve().is_relative_to(target):
        invalid(f"{path.relative_to(target)} is in `tools`, which every copy shares")
    return path


def apply(edit: Edit, target: Path) -> None:
    match edit:
        case Write(path, source):
            file = private(target / path, target)
            file.parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.copyfile(source, file)
        case Replace(path, old, new):
            file = private(target / path, target)
            content = file.read_text(encoding="utf-8") if file.is_file() else ""
            if content.count(old) != 1:
                invalid(f"{path}: `old` occurs {content.count(old)} times, not once: {old}")
            _ = file.write_text(content.replace(old, new), encoding="utf-8")
        case Delete(glob):
            files = [private(file, target) for file in matches(target, glob)]
            if not files:
                invalid(f"delete: {glob} matches no input")
            for file in files:
                file.unlink()
        case _:
            assert_never(edit)


def execute(command: Sequence[str], directory: Path, **environment: str) -> Run:
    try:
        result = subprocess.run(
            command,
            cwd=directory,
            env={**os.environ, **environment},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise UnusableError(Outcome.COMMAND_UNAVAILABLE, str(error)) from error
    return Run(result.returncode == 0, result.stdout)


@dataclass(frozen=True, slots=True)
class Control:
    """The report of an unchanged copy, and the directory that it must not name."""

    report: str
    directory: str


def run_control(evals: Evals, name: str, zone: str) -> Control:
    with tempfile.TemporaryDirectory(prefix="rule-evals-") as temporary:
        target = Path(temporary).resolve() / name
        target.mkdir(parents=True)
        copy_inputs(evals, target)
        run = execute(evals.command, target, TZ=zone)
        if not run.passed:
            tail = "\n".join(run.output.splitlines()[-OUTPUT_LINES:])
            detail = (
                "the check must pass in a copy that holds only `inputs`. Repair the project, or "
                f"declare the input that is absent:\n{tail}"
            )
            raise UnusableError(Outcome.CONTROL_FAILED, detail)
        if evals.report is None:
            return Control(run.output, str(target))
        report = target / evals.report
        if not report.is_file():
            invalid(f"report: the check did not write {evals.report}")
        return Control(report.read_text(encoding="utf-8", errors="replace"), str(target))


def judge_controls(first: Control, second: Control) -> Judgement:
    name = "the same report from two directories"
    if first.report == second.report:
        return Proof(Rule.DECLARED_INPUTS, name)
    pairs = zip(first.report.splitlines(), second.report.splitlines(), strict=False)
    changed = next((f"{a} | {b}" for a, b in pairs if a != b), "one report is longer")
    return Gap(Rule.DECLARED_INPUTS, name, Shortfall.REPORT_DIFFERS, changed)


def run_case(evals: Evals, case: Case) -> tuple[Judgement, ...]:
    with tempfile.TemporaryDirectory(prefix="rule-evals-") as temporary:
        target = Path(temporary).resolve()
        copy_inputs(evals, target)
        for edit in case.edits:
            apply(edit, target)
        run = execute(evals.command, target)
    if run.passed:
        return (Gap(case.rule, case.name, Shortfall.ACCEPTED, case.reason.pattern),)
    if not case.reason.search(run.output):
        return (Gap(case.rule, case.name, Shortfall.OTHER_REASON, case.reason.pattern),)
    return (Proof(case.rule, case.name),)


def attempt(evals: Evals, programs: Programs, cases: Sequence[build_rules.Case]) -> build_rules.Run:
    """Run the check on a new copy that also holds the legal programs and `cases`."""
    with tempfile.TemporaryDirectory(prefix="rule-evals-") as temporary:
        target = Path(temporary).resolve()
        copy_inputs(evals, target)
        root = private(target / programs.source_root, target)
        if not root.is_dir():
            invalid(f"programs: {programs.source_root} is not a directory in the inputs")
        arguments = build_rules.Arguments(
            programs.language, root, programs.cases, evals.command, target
        )
        try:
            return build_rules.attempt(arguments, programs.suite, cases)
        except build_rules.UnusableError as error:
            raise UnusableError(Outcome.COMMAND_UNAVAILABLE, error.detail) from error


def require_legal(evals: Evals, programs: Programs) -> tuple[Judgement, ...]:
    run = attempt(evals, programs, ())
    if not run.passed:
        tail = "\n".join(run.output.splitlines()[-OUTPUT_LINES:])
        detail = f"the check must accept the legal {programs.language} programs:\n{tail}"
        raise UnusableError(Outcome.CONTROL_FAILED, detail)
    return ()


def run_program(evals: Evals, programs: Programs, case: build_rules.Case) -> tuple[Judgement, ...]:
    verdict = build_rules.judge(case, attempt(evals, programs, (case,)))
    return (judge_program(case, verdict),)


def judge_program(case: build_rules.Case, verdict: Verdict) -> Judgement:
    owner = PROBE_RULES[case.rule]
    match verdict:
        case Verdict.REJECTED:
            return Proof(owner, case.file)
        case Verdict.ACCEPTED:
            return Gap(owner, case.file, Shortfall.ACCEPTED, case.reason.pattern)
        case Verdict.OTHER_REASON:
            return Gap(owner, case.file, Shortfall.OTHER_REASON, case.reason.pattern)


def tasks(evals: Evals) -> Iterator[Callable[[], tuple[Judgement, ...]]]:
    """Every copy is independent, so the tasks can run in any order."""
    for case in evals.cases:
        yield partial(run_case, evals, case)
    for programs in evals.programs:
        yield partial(require_legal, evals, programs)
        for program in programs.suite.cases:
            yield partial(run_program, evals, programs, program)


def evaluate(evals: Evals, jobs: int) -> tuple[Judgement, ...]:
    """Judge the controls first: a rejection proves nothing when the unchanged project fails."""
    with ThreadPoolExecutor(jobs) as pool:
        first = pool.submit(run_control, evals, "a", "UTC")
        second = pool.submit(run_control, evals, "another/directory", "Asia/Tokyo")
        controls = judge_controls(first.result(), second.result())
        results = [pool.submit(task) for task in tasks(evals)]
        judged = [controls, *(entry for result in results for entry in result.result())]
    covered = {entry.rule for entry in judged} | set(evals.not_applicable)
    uncovered = [
        Gap(name, "", Shortfall.UNCOVERED, "add a case, or say in `not_applicable` why not")
        for name in Rule
        if name not in covered
    ]
    return (*judged, *uncovered)


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        raise UnusableError(Outcome.INVALID_ARGUMENTS, message)


class Namespace(argparse.Namespace):
    root: Path = Path()
    evals: Path = Path()
    jobs: int = 1


def parse(argv: Sequence[str] | None) -> Namespace:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("run", help="run each eval in a disposable copy")
    _ = action.add_argument("--root", type=Path, default=Path(), help="the project directory")
    _ = action.add_argument(
        "--evals", required=True, type=Path, help=f"the directory that holds {RECORD}"
    )
    _ = action.add_argument("--jobs", type=int, default=1, help="how many copies run at one time")
    values = parser.parse_args(argv, namespace=Namespace())
    if values.jobs < 1:
        raise UnusableError(Outcome.INVALID_ARGUMENTS, "--jobs must be 1 or more")
    return values


def main(argv: Sequence[str] | None = None) -> int:
    try:
        arguments = parse(argv)
        evals = load(arguments.root.resolve(), arguments.evals)
        judged = evaluate(evals, arguments.jobs)
    except UnusableError as error:
        print(json.dumps({"outcome": error.outcome.value, "detail": error.detail}, indent=2))
        return 2
    gaps = [entry for entry in judged if isinstance(entry, Gap)]
    proofs = [entry for entry in judged if isinstance(entry, Proof)]
    failed = {gap.rule for gap in gaps}
    report = {
        "outcome": Outcome.GAPS if gaps else Outcome.PROVED,
        "proved": {
            name: sorted(proof.case for proof in proofs if proof.rule is name)
            for name in Rule
            if name not in failed and name not in evals.not_applicable
        },
        "not_applicable": dict(evals.not_applicable),
        "gaps": [asdict(gap) for gap in gaps],
    }
    print(json.dumps(report, indent=2))
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
