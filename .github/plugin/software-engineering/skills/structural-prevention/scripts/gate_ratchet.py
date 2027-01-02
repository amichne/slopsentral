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
"""Fail when a build catches a known mistake later than the target branch did, or misses it.

`gates.json` records the stage that catches each prohibited program. `check` runs the programs
through the commands of the current checkout and compares the stages with the target branch. Each
program of that branch must stay as it is, so that a change cannot remove the evidence of a weaker
check. `adopt` measures the stages and writes the first record of a gate.

The commands run in the current directory, which must be the repository root. `build_rules.py`, in
the same directory as this script, runs the programs. The record trusts the name of each stage: a
test command with the name TYPES passes. Review each change to `gates.json`.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, replace
from enum import IntEnum, StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Never, override

import build_rules
from build_rules import Case, Suite, UnusableError, Verdict, is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

RECORD = "gates.json"


class Stage(IntEnum):
    """Where a build catches a mistake, from left to right."""

    TYPES = 1
    STATIC = 2
    BUILD_GRAPH = 3
    TEST = 4
    NEVER = 5


class Outcome(StrEnum):
    HELD = "HELD"
    ADOPTED = "ADOPTED"
    MOVED_BACK = "MOVED_BACK"
    INVALID_RECORD = "INVALID_RECORD"
    GIT_FAILED = "GIT_FAILED"
    IO_FAILED = "IO_FAILED"


class Kind(StrEnum):
    MOVED_RIGHT = "MOVED_RIGHT"
    PROGRAM_CHANGED = "PROGRAM_CHANGED"
    GATE_REMOVED = "GATE_REMOVED"
    ROOT_CHANGED = "ROOT_CHANGED"
    NOT_READ = "NOT_READ"
    UNREAD_GROWTH = "UNREAD_GROWTH"
    STALE_UNREAD = "STALE_UNREAD"
    WRONG_RECORD = "WRONG_RECORD"
    NO_EVIDENCE = "NO_EVIDENCE"


class RecordError(Exception):
    """The record or its history cannot support a verdict."""

    def __init__(self, outcome: Outcome, detail: str) -> None:
        super().__init__(detail)
        self.outcome: Outcome = outcome
        self.detail: str = detail


@dataclass(frozen=True, slots=True)
class Step:
    stage: Stage
    command: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Gate:
    """One source root, the commands that read it, and the stage that catches each program.

    `same_build` holds Git globs of other files that the same configuration checks. Nothing here
    proves that claim; it lets one probe stand for many modules.
    """

    name: str
    language: str
    source_root: str
    steps: tuple[Step, ...]
    caught: Mapping[str, Stage]
    withdrawn: Mapping[str, str]
    same_build: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Record:
    directory: Path
    gates: Mapping[str, Gate]
    not_source: tuple[str, ...]
    unread: frozenset[str]


@dataclass(frozen=True, slots=True)
class Problem:
    kind: Kind
    subject: str
    detail: str


def invalid(detail: str) -> Never:
    raise RecordError(Outcome.INVALID_RECORD, detail)


def text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        invalid(f"{name} must be a string with content")
    return value


def items(value: object, name: str) -> list[object]:
    if not is_list(value):
        invalid(f"{name} must be a list")
    return value


def entries(value: object, name: str) -> dict[str, str]:
    if not is_object(value):
        invalid(f"{name} must be an object")
    return {text(key, name): text(entry, name) for key, entry in value.items()}


def globs(value: object, name: str) -> tuple[str, ...]:
    return tuple(text(pattern, name) for pattern in items(value, name))


def parse_stage(name: str) -> Stage:
    if name not in Stage.__members__:
        invalid(f"{name} is not one of {list(Stage.__members__)}")
    return Stage[name]


def parse_step(value: object, name: str) -> Step:
    if not is_object(value):
        invalid(f"{name}: a stage must be an object")
    stage = parse_stage(text(value.get("stage"), f"{name}: stage"))
    command = tuple(text(part, f"{name}: command") for part in items(value.get("command"), name))
    if stage is Stage.NEVER or not command:
        invalid(f"{name}: each stage needs a command, and NEVER is not a stage that runs")
    return Step(stage, command)


def parse_gate(name: str, value: object) -> Gate:
    if not is_object(value):
        invalid(f"{name}: a gate must be an object")
    steps = tuple(parse_step(step, name) for step in items(value.get("stages"), name))
    if not steps or [step.stage for step in steps] != sorted({step.stage for step in steps}):
        invalid(f"{name}: give each stage once, from left to right")
    caught = entries(value.get("caught", {}), f"{name}: caught")
    return Gate(
        name=name,
        language=text(value.get("language"), f"{name}: language"),
        source_root=text(value.get("source_root"), f"{name}: source_root").rstrip("/"),
        steps=steps,
        caught={program: parse_stage(stage) for program, stage in caught.items()},
        withdrawn=entries(value.get("withdrawn", {}), f"{name}: withdrawn"),
        same_build=globs(value.get("same_build", []), f"{name}: same_build"),
    )


def parse(directory: Path) -> Record:
    try:
        document: object = json.loads((directory / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        invalid(f"{RECORD}: {error}")
    if not is_object(document) or document.get("schema_version") != 1:
        invalid(f"{RECORD} needs `schema_version` 1")
    found = document.get("gates")
    if not is_object(found) or not found:
        invalid(f"{RECORD} needs an object `gates` with one or more gates")
    gates = {text(name, "gate"): parse_gate(str(name), value) for name, value in found.items()}
    unread = items(document.get("unread", []), "unread")
    not_source = globs(document.get("not_source", []), "not_source")
    return Record(directory, gates, not_source, frozenset(text(path, "unread") for path in unread))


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


def git(*arguments: str) -> bytes:
    environment = {key: value for key, value in os.environ.items() if key not in LOCATION_VARIABLES}
    try:
        result = subprocess.run(
            ["git", *arguments], capture_output=True, check=False, env=environment
        )
    except OSError as error:
        raise RecordError(Outcome.GIT_FAILED, f"cannot start git: {error}") from error
    if result.returncode:
        detail = f"git {arguments[0]}: {result.stderr.decode(errors='replace').strip()}"
        raise RecordError(Outcome.GIT_FAILED, detail)
    return result.stdout


def earlier_directory(directory: Path, base: str) -> Path | None:
    """The directory of the record in the base. A record that is gone from its old path moved."""
    names = git("ls-tree", "-r", "-z", "--full-tree", "--name-only", base).decode(
        "utf-8", errors="surrogateescape"
    )
    records = {Path(name).parent for name in names.split("\0") if Path(name).name == RECORD}
    if directory in records:
        return directory
    moved = sorted(path for path in records if not (path / RECORD).is_file())
    if len(moved) > 1:
        invalid(f"{directory} has no earlier record, and more than one is gone: {moved}")
    return moved[0] if moved else None


def earlier(directory: Path, since: str, destination: Path) -> Record | None:
    """Extract the record and programs of the target branch. None means the first adoption."""
    commit = git("rev-parse", "--verify", "--end-of-options", f"{since}^{{commit}}").decode()
    base = git("merge-base", commit.strip(), "HEAD").decode().strip()
    before = earlier_directory(directory, base)
    if before is None:
        return None
    archive = git("archive", "--format=tar", base, "--", before.as_posix())
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(destination, filter="data")
    return parse(destination / before)


def run_of(gate: Gate, step: Step, suite: Suite) -> build_rules.Arguments:
    root = Path(gate.source_root)
    return build_rules.Arguments(gate.language, root, suite.accept, step.command)


def rejected(gate: Gate, step: Step, suite: Suite, cases: Sequence[Case]) -> set[str]:
    """The programs that one command rejects for their own reasons."""
    if not cases:
        return set()
    results = build_rules.judge_cases(run_of(gate, step, suite), replace(suite, cases=tuple(cases)))
    return {result.file for result in results if result.verdict is Verdict.REJECTED}


def measure(gate: Gate, suite: Suite, expected: Mapping[str, Stage]) -> dict[str, Stage]:
    """Find the first stage that catches each program.

    The expected stage runs first, and then each earlier stage. A check that starts to catch a
    program earlier is a gain that the record must hold. Each stage must accept the legal programs,
    also when no prohibited program is left for it.
    """
    measured: dict[str, Stage] = {}
    for step in gate.steps:
        build_rules.require_control(run_of(gate, step, suite), suite)
        likely = [case for case in suite.cases if expected.get(case.file) == step.stage]
        measured |= dict.fromkeys(rejected(gate, step, suite, likely), step.stage)
    for step in gate.steps:
        later = [c for c in suite.cases if measured.get(c.file, Stage.NEVER) > step.stage]
        measured |= dict.fromkeys(rejected(gate, step, suite, later), step.stage)
    return {case.file: measured.get(case.file, Stage.NEVER) for case in suite.cases}


def same_program(case: Case, suite: Suite, other: Suite) -> bool:
    path = other.reject / case.file
    known = any(entry.file == case.file for entry in other.cases)
    return known and path.read_bytes() == (suite.reject / case.file).read_bytes()


def withdrawal(gate: Gate, program: str, suite: Suite, old: Suite) -> Problem | None:
    """A withdrawn rule needs a legal program that the target branch did not accept already."""
    name = gate.withdrawn[program]
    legal = {path.name: path for path in suite.accept.iterdir() if path.is_file()}
    accepted = {path.read_bytes() for path in old.accept.iterdir() if path.is_file()}
    if name in legal and legal[name].read_bytes() not in accepted:
        return None
    detail = f"{name} must be a new legal program that the rule rejected"
    return Problem(Kind.NO_EVIDENCE, f"{gate.name}/{program}", detail)


def compare_gate(
    before: Gate, old: Suite, gate: Gate, suite: Suite, now: Mapping[str, Stage]
) -> list[Problem]:
    problems: list[Problem] = []
    if gate.source_root != before.source_root and Path(before.source_root).is_dir():
        detail = f"{before.source_root} still exists, but the gate reads {gate.source_root}"
        problems.append(Problem(Kind.ROOT_CHANGED, gate.name, detail))
    kept = [case for case in old.cases if case.file not in gate.withdrawn]
    for case in kept:
        if not same_program(case, old, suite):
            # The next comparison would not have this program, so no later change could fail on it.
            detail = "restore this program; put a new form in a new file"
            problems.append(Problem(Kind.PROGRAM_CHANGED, f"{gate.name}/{case.file}", detail))
            continue
        # A program without a row was not caught as far as the target branch knew.
        was, found = before.caught.get(case.file, Stage.NEVER), now[case.file]
        if found > was:
            detail = f"{was.name} -> {found.name}"
            problems.append(Problem(Kind.MOVED_RIGHT, f"{gate.name}/{case.file}", detail))
    withdrawn = [case.file for case in old.cases if case.file in gate.withdrawn]
    proofs = [withdrawal(gate, program, suite, old) for program in withdrawn]
    return [*problems, *(proof for proof in proofs if proof is not None)]


def compare(
    before: Record,
    record: Record,
    suites: Mapping[str, Suite],
    now: Mapping[str, Mapping[str, Stage]],
) -> list[Problem]:
    problems: list[Problem] = []
    for name, old in before.gates.items():
        gate = record.gates.get(name)
        if gate is None:
            problems.append(Problem(Kind.GATE_REMOVED, name, f"it read {old.source_root}"))
        else:
            programs = build_rules.load(before.directory, old.language)
            problems += compare_gate(old, programs, gate, suites[name], now[name])
    return problems


def check_record(gate: Gate, now: Mapping[str, Stage]) -> list[Problem]:
    """The record must equal the measurement, so that a gain cannot be lost later."""
    problems: list[Problem] = []
    for program in sorted(gate.caught.keys() | now.keys()):
        recorded, found = gate.caught.get(program), now.get(program)
        if recorded != found:
            was = "absent" if recorded is None else recorded.name
            detail = "no such program" if found is None else f"record {found.name}, not {was}"
            problems.append(Problem(Kind.WRONG_RECORD, f"{gate.name}/{program}", detail))
    return problems


def tracked(suffixes: set[str], patterns: Sequence[str]) -> set[str]:
    """The tracked files with one of these suffixes that match one of these Git globs."""
    if not patterns:
        return set()
    output = git("ls-files", "-z", "--", *(f":(top,glob){pattern}" for pattern in patterns))
    names = output.decode("utf-8", errors="surrogateescape").split("\0")
    return {name for name in names if PurePosixPath(name).suffix in suffixes}


def unread_files(record: Record, suites: Mapping[str, Suite]) -> set[str]:
    """Tracked files of a gated language that no gate reads and no glob names."""
    suffixes = {
        gate.name: {path.suffix for path in suites[gate.name].reject.iterdir()} - {""}
        for gate in record.gates.values()
    }
    known = set[str]().union(*suffixes.values())
    outside = tracked(known, ["**"]) - tracked(known, record.not_source)
    programs = {
        PurePosixPath(directory.as_posix())
        for suite in suites.values()
        for directory in (suite.accept, suite.reject)
    }
    for gate in record.gates.values():
        outside -= tracked(suffixes[gate.name], gate.same_build)
        root, own_suffixes = gate.source_root, suffixes[gate.name]
        outside -= {
            name
            for name in outside
            if PurePosixPath(name).suffix in own_suffixes
            and PurePosixPath(name).is_relative_to(root)
        }
    return {name for name in outside if PurePosixPath(name).parent not in programs}


def check_unread(record: Record, before: Record | None, outside: set[str]) -> list[Problem]:
    problems = [
        Problem(Kind.NOT_READ, name, "no gate reads this file; add its root to a gate")
        for name in sorted(outside - record.unread)
    ]
    problems += [
        Problem(Kind.STALE_UNREAD, name, "remove this entry")
        for name in sorted(record.unread - outside)
    ]
    if before is not None:
        problems += [
            Problem(Kind.UNREAD_GROWTH, name, "`unread` can only become shorter")
            for name in sorted(record.unread - before.unread)
        ]
    return problems


def check(directory: Path, since: str) -> tuple[Outcome, dict[str, object]]:
    record = parse(directory)
    suites = {name: build_rules.load(directory, g.language) for name, g in record.gates.items()}
    with tempfile.TemporaryDirectory() as temporary:
        before = earlier(directory, since, Path(temporary))
        now = {name: measure(g, suites[name], g.caught) for name, g in record.gates.items()}
        problems = check_unread(record, before, unread_files(record, suites))
        for name, gate in record.gates.items():
            problems += check_record(gate, now[name])
        if before is not None:
            problems += compare(before, record, suites, now)
    details: dict[str, object] = {
        "compared": before is not None,
        "programs": sum(len(stages) for stages in now.values()),
        "never_caught": sorted(
            f"{name}/{program}"
            for name, stages in now.items()
            for program, stage in stages.items()
            if stage is Stage.NEVER
        ),
        "problems": [
            {"type": problem.kind.value, "subject": problem.subject, "detail": problem.detail}
            for problem in problems
        ],
    }
    return (Outcome.MOVED_BACK if problems else Outcome.HELD), details


def adopt(directory: Path) -> tuple[Outcome, dict[str, object]]:
    record = parse(directory)
    waiting = [gate for gate in record.gates.values() if not gate.caught]
    if not waiting:
        invalid("each gate already has a record; `check` names each row to change")
    measured = {
        gate.name: measure(gate, build_rules.load(directory, gate.language), {}) for gate in waiting
    }
    suites = {name: build_rules.load(directory, g.language) for name, g in record.gates.items()}
    path = directory / RECORD
    document = json.loads(path.read_text(encoding="utf-8"))
    for name, stages in measured.items():
        document["gates"][name]["caught"] = {program: s.name for program, s in stages.items()}
    if "unread" not in document:
        document["unread"] = sorted(unread_files(record, suites))
    replace_text(path, json.dumps(document, indent=2) + "\n")
    never = [f"{n}/{p}" for n, s in measured.items() for p, at in s.items() if at is Stage.NEVER]
    return Outcome.ADOPTED, {"gates": sorted(measured), "never_caught": sorted(never)}


class Namespace(argparse.Namespace):
    action: str = ""
    directory: Path = Path()
    since: str = ""


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        invalid(message)


def arguments(argv: Sequence[str] | None) -> Namespace:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(required=True, dest="action")
    for name, purpose in (("check", "compare with a branch"), ("adopt", "write a first record")):
        action = actions.add_parser(name, help=purpose)
        _ = action.add_argument(
            "--directory",
            required=True,
            type=Path,
            help=f"the directory with {RECORD}, rules.json and the programs, from the root",
        )
        if name == "check":
            _ = action.add_argument("--since", required=True, help="the target branch")
    values = parser.parse_args(argv, namespace=Namespace())
    if values.directory.is_absolute() or ".." in values.directory.parts:
        invalid("give --directory relative to the repository root")
    return values


def replace_text(path: Path, text: str) -> None:
    """Replace the record in one step, so that a failure leaves the old one."""
    target = path.resolve()
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".gate-ratchet-") as stage:
        staged = Path(stage, target.name)
        _ = staged.write_text(text, encoding="utf-8")
        staged.chmod(target.stat().st_mode)
        _ = staged.replace(target)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        values = arguments(argv)
        checking = values.action == "check"
        outcome, details = (
            check(values.directory, values.since) if checking else adopt(values.directory)
        )
    except (RecordError, UnusableError) as error:
        print(json.dumps({"outcome": error.outcome.value, "detail": error.detail}, indent=2))
        return 2
    except (OSError, tarfile.TarError) as error:
        # Exit 1 is a verdict, so a file that cannot be read must not end with it.
        print(json.dumps({"outcome": Outcome.IO_FAILED.value, "detail": str(error)}, indent=2))
        return 2
    print(json.dumps({"outcome": outcome.value, **details}, indent=2))
    return 1 if outcome is Outcome.MOVED_BACK else 0


if __name__ == "__main__":
    raise SystemExit(main())
