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
"""Prove that a build rejects each prohibited program, and rejects it for the correct reason.

`probe` writes small programs into one source root and runs the check command that you give.
First it adds only legal programs, and the command must pass. Then it adds the prohibited programs,
and the command must fail with the reason that each one names. A program that did not get its reason
beside the others runs again alone, because a build can stop at its first failed stage.

A PROVED result covers this command, this source root, and these programs. It does not show that
the rest of the source obeys the rules, or that CI runs the command. The command runs in the current
directory. The programs are removed at the end, also after an error; a killed process leaves them,
and the next run then reports DESTINATION_EXISTS.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Never, TypeGuard, override

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

ASSETS = Path(__file__).resolve().parents[1] / "assets/build-rules"
# A Kotlin package, a Python package, and a TypeScript directory can all have this name.
DESTINATION = "buildrulesprobe"
OUTPUT_LINES = 40


class Outcome(StrEnum):
    PROVED = "PROVED"
    GAPS = "GAPS"
    CONTROL_FAILED = "CONTROL_FAILED"
    COMMAND_UNAVAILABLE = "COMMAND_UNAVAILABLE"
    DESTINATION_EXISTS = "DESTINATION_EXISTS"
    MISSING_SOURCE_ROOT = "MISSING_SOURCE_ROOT"
    INVALID_RULES = "INVALID_RULES"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"


class Verdict(StrEnum):
    REJECTED = "REJECTED"
    ACCEPTED = "ACCEPTED"
    OTHER_REASON = "OTHER_REASON"


class UnusableError(Exception):
    """The evidence cannot support a verdict; `outcome` names the reason."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class Case:
    """One prohibited program. `reason` matches the message that must reject it."""

    file: str
    rule: str
    reason: re.Pattern[str]


@dataclass(frozen=True, slots=True)
class Suite:
    accept: Path
    reject: Path
    cases: tuple[Case, ...]


@dataclass(frozen=True, slots=True)
class Arguments:
    language: str
    source_root: Path
    cases: Path
    command: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Run:
    passed: bool
    output: str


@dataclass(frozen=True, slots=True)
class Result:
    rule: str
    file: str
    verdict: Verdict
    expected: str


def is_object(value: object) -> TypeGuard[dict[object, object]]:
    return isinstance(value, dict)


def is_list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def invalid(detail: str) -> Never:
    raise UnusableError(Outcome.INVALID_RULES, detail)


def parse_case(entry: object, rules: Mapping[object, object], reject: Path) -> Case:
    if not is_object(entry):
        invalid("a case is not an object")
    file, rule, reason = entry.get("file"), entry.get("rule"), entry.get("reason")
    if not isinstance(file, str) or not isinstance(rule, str) or not isinstance(reason, str):
        invalid("a case needs the strings `file`, `rule` and `reason`")
    if rule not in rules:
        invalid(f"{file}: `rules` does not name {rule}")
    if not (reject / file).is_file():
        invalid(f"{file}: no such program in {reject}")
    if not reason:
        invalid(f"{file}: an empty reason matches every message")
    try:
        return Case(file, rule, re.compile(reason))
    except re.error as error:
        invalid(f"{file}: {error}")


def load(root: Path, language: str) -> Suite:
    """Read the programs of one language. A program that no case names is an error."""
    try:
        document: object = json.loads((root / "rules.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        invalid(str(error))
    if not is_object(document) or document.get("schema_version") != 1:
        invalid("rules.json needs `schema_version` 1")
    rules, languages = document.get("rules"), document.get("languages")
    if not is_object(rules) or not is_object(languages):
        invalid("rules.json needs the objects `rules` and `languages`")
    entries = languages.get(language)
    if not is_list(entries) or not entries:
        invalid(f"no cases for {language}; rules.json names {sorted(map(str, languages))}")
    accept, reject = root / language / "accept", root / language / "reject"
    cases = tuple(parse_case(entry, rules, reject) for entry in entries)
    unnamed = {path.name for path in reject.iterdir()} - {case.file for case in cases}
    if unnamed:
        invalid(f"no case names {sorted(unnamed)}")
    if not accept.is_dir() or not any(accept.iterdir()):
        invalid(f"no legal programs in {accept}")
    return Suite(accept, reject, cases)


def execute(command: Sequence[str]) -> Run:
    try:
        result = subprocess.run(
            command,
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


def attempt(arguments: Arguments, suite: Suite, cases: Sequence[Case]) -> Run:
    """Run the command with the legal programs and `cases` in the source root."""
    destination = arguments.source_root / DESTINATION
    try:
        destination.mkdir()
    except FileExistsError as error:
        detail = f"{destination} exists. Remove it if an earlier probe left it."
        raise UnusableError(Outcome.DESTINATION_EXISTS, detail) from error
    try:
        for program in (*suite.accept.iterdir(), *(suite.reject / case.file for case in cases)):
            if program.is_file():
                _ = shutil.copyfile(program, destination / program.name)
        return execute(arguments.command)
    finally:
        shutil.rmtree(destination)


def messages(output: str, cases: Sequence[Case]) -> Mapping[str, str]:
    """Give each program the lines from its own name to the name of the next program."""
    names = re.compile("|".join(rf"(?<![\w-]){re.escape(case.file)}" for case in cases))
    found = {case.file: "" for case in cases}
    current: str | None = None
    for line in output.splitlines():
        named = names.search(line)
        current = named.group() if named else current
        if current is not None:
            found[current] += line + "\n"
    return found


def judge(case: Case, run: Run) -> Verdict:
    if run.passed:
        return Verdict.ACCEPTED
    return Verdict.REJECTED if case.reason.search(run.output) else Verdict.OTHER_REASON


def probe(arguments: Arguments, suite: Suite) -> tuple[Result, ...]:
    control = attempt(arguments, suite, ())
    if not control.passed:
        tail = "\n".join(control.output.splitlines()[-OUTPUT_LINES:])
        detail = f"the command must pass before a rejection proves anything:\n{tail}"
        raise UnusableError(Outcome.CONTROL_FAILED, detail)
    together = attempt(arguments, suite, suite.cases)
    found = messages(together.output, suite.cases)
    results: list[Result] = []
    for case in suite.cases:
        verdict = judge(case, Run(together.passed, found[case.file]))
        if verdict is not Verdict.REJECTED and not together.passed:
            # The control passed, so a failure of this run comes from this one program.
            verdict = judge(case, attempt(arguments, suite, (case,)))
        results.append(Result(case.rule, case.file, verdict, case.reason.pattern))
    return tuple(results)


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        raise UnusableError(Outcome.INVALID_ARGUMENTS, message)


class Namespace(argparse.Namespace):
    language: str = ""
    source_root: Path = Path()
    cases: Path = ASSETS
    command: list[str] = []  # noqa: RUF012 - argparse replaces this default


def parse(argv: Sequence[str] | None) -> Arguments:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(required=True)
    action = actions.add_parser("probe", help="run the programs through a check command")
    _ = action.add_argument("--language", required=True, help="a language that rules.json names")
    _ = action.add_argument(
        "--source-root", required=True, type=Path, help="a directory whose source the command reads"
    )
    _ = action.add_argument(
        "--cases", type=Path, default=ASSETS, help="a directory with rules.json and the programs"
    )
    _ = action.add_argument("command", nargs="+", help="the check command, after `--`")
    values = parser.parse_args(argv, namespace=Namespace())
    if not values.source_root.is_dir():
        raise UnusableError(Outcome.MISSING_SOURCE_ROOT, str(values.source_root))
    return Arguments(values.language, values.source_root, values.cases, tuple(values.command))


def emit(outcome: Outcome, **details: object) -> None:
    print(json.dumps({"outcome": outcome.value, **details}, indent=2))


def main(argv: Sequence[str] | None = None) -> int:
    try:
        arguments = parse(argv)
        results = probe(arguments, load(arguments.cases, arguments.language))
    except UnusableError as error:
        emit(error.outcome, detail=error.detail)
        return 2
    gaps = [result for result in results if result.verdict is not Verdict.REJECTED]
    proved = sorted({result.rule for result in results} - {gap.rule for gap in gaps})
    outcome = Outcome.GAPS if gaps else Outcome.PROVED
    emit(
        outcome,
        language=arguments.language,
        programs=len(results),
        proved=proved,
        gaps=[asdict(gap) for gap in gaps],
    )
    return 1 if gaps else 0


if __name__ == "__main__":
    raise SystemExit(main())
