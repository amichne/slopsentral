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
"""Run one declared check and classify its JUnit XML evidence as RED or GREEN.

RED: the declared test ran and failed with the declared kind and message.
GREEN: the same specification and assertion sources gave RED before, and the test now passes.

This does NOT establish that the check covers the requested behavior, or that the declared
assertion sources are complete. A command that restores an old report without a timestamp
looks like a new run; the Node.js reporter writes none. A record is evidence from an honest runner. It is not signed,
and anyone who can write the file can forge it.
"""

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import NoReturn, TypeGuard, assert_never, override

SCHEMA_VERSION = 1
STDERR = 2
LONGEST_TIMEOUT = 86_400
MESSAGE_LIMIT = 2_000
CASE_LIMIT = 20
REQUIRED_FIELDS = frozenset(
    {
        "schema_version",
        "working_directory",
        "argv",
        "timeout_seconds",
        "reports",
        "test",
        "assertion_sources",
        "expected_red",
    }
)


class Outcome(StrEnum):
    RED = "RED"
    GREEN = "GREEN"
    INVALID = "INVALID"
    EMPTY_SELECTION = "EMPTY_SELECTION"
    UNUSABLE_INPUT = "UNUSABLE_INPUT"


class Reason(StrEnum):
    """Why an observed run proves neither RED nor GREEN."""

    SPECIFICATION_CHANGED = "SPECIFICATION_CHANGED"
    ASSERTION_SOURCE_CHANGED = "ASSERTION_SOURCE_CHANGED"
    ASSERTION_SOURCE_CHANGED_DURING_RUN = "ASSERTION_SOURCE_CHANGED_DURING_RUN"
    NOT_STARTED = "NOT_STARTED"
    TIMEOUT = "TIMEOUT"
    NO_REPORT = "NO_REPORT"
    STALE_REPORT = "STALE_REPORT"
    MALFORMED_REPORT = "MALFORMED_REPORT"
    NOT_COLLECTED = "NOT_COLLECTED"
    AMBIGUOUS_TEST = "AMBIGUOUS_TEST"
    SKIPPED = "SKIPPED"
    EXIT_CONTRADICTS_REPORT = "EXIT_CONTRADICTS_REPORT"
    WRONG_FAILURE_KIND = "WRONG_FAILURE_KIND"
    WRONG_FAILURE_MESSAGE = "WRONG_FAILURE_MESSAGE"
    ANOTHER_TEST_FAILED = "ANOTHER_TEST_FAILED"
    PASSED_WITHOUT_RED = "PASSED_WITHOUT_RED"


class Subject(StrEnum):
    """Which input was unusable."""

    ARGUMENTS = "ARGUMENTS"
    PLATFORM = "PLATFORM"
    SPECIFICATION = "SPECIFICATION"
    ROOT = "ROOT"
    WORKING_DIRECTORY = "WORKING_DIRECTORY"
    ASSERTION_SOURCE = "ASSERTION_SOURCE"
    REPORTS = "REPORTS"
    RED_RECORD = "RED_RECORD"
    RECORD = "RECORD"


class Expect(StrEnum):
    RED = "red"
    GREEN = "green"


class Kind(StrEnum):
    FAILURE = "failure"
    ERROR = "error"


class UnusableError(Exception):
    """An input that prevents an observation."""

    def __init__(self, subject: Subject, detail: str) -> None:
        super().__init__(detail)
        self.subject: Subject = subject
        self.detail: str = detail


class ReportError(ValueError):
    """A report that is not complete JUnit XML."""


# Specification


@dataclass(frozen=True, slots=True)
class Test:
    classname: str
    name: str


@dataclass(frozen=True, slots=True)
class ExpectedRed:
    kind: Kind
    message: str


@dataclass(frozen=True, slots=True)
class Specification:
    working_directory: str
    argv: tuple[str, ...]
    environment: dict[str, str]
    timeout_seconds: int
    reports: str
    test: Test
    assertion_sources: tuple[str, ...]
    expected_red: ExpectedRed

    def digest(self) -> str:
        return sha256(json.dumps(asdict(self), sort_keys=True).encode())


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def is_mapping(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def is_sequence(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def load_object(path: Path, subject: Subject) -> dict[str, object]:
    try:
        value: object = json.loads(path.read_bytes())
    except (OSError, ValueError) as error:
        raise UnusableError(subject, f"cannot read {path.name}: {error}") from error
    if not is_mapping(value):
        raise UnusableError(subject, f"{path.name} is not a JSON object")
    return value


@dataclass(frozen=True, slots=True)
class Fields:
    """Typed access to one JSON object with a closed set of fields."""

    subject: Subject
    values: dict[str, object]

    def fail(self, name: str, requirement: str) -> NoReturn:
        raise UnusableError(self.subject, f"{name} must be {requirement}")

    def closed(self, required: frozenset[str], optional: frozenset[str] = frozenset()) -> None:
        missing = sorted(required - self.values.keys())
        unknown = sorted(self.values.keys() - required - optional)
        if missing or unknown:
            raise UnusableError(self.subject, f"missing fields {missing}, unknown fields {unknown}")

    def text(self, name: str) -> str:
        value = self.values.get(name)
        if not isinstance(value, str) or "\0" in value:
            self.fail(name, "a string without NUL")
        return value

    def visible_text(self, name: str) -> str:
        value = self.text(name)
        if not value.strip():
            self.fail(name, "a string that is not blank")
        return value

    def texts(self, name: str) -> tuple[str, ...]:
        value = self.values.get(name)
        if not is_sequence(value) or not value:
            self.fail(name, "a list that is not empty")
        entries = Fields(self.subject, {f"{name}[{at}]": item for at, item in enumerate(value)})
        return tuple(entries.text(entry) for entry in entries.values)

    def text_map(self, name: str) -> dict[str, str]:
        entries = Fields(self.subject, self.nested(name))
        return {entry: entries.text(entry) for entry in sorted(entries.values)}

    def nested(self, name: str) -> dict[str, object]:
        value = self.values.get(name)
        if not is_mapping(value):
            self.fail(name, "an object")
        return value

    def inside(self, name: str, value: str) -> str:
        path = PurePosixPath(value)
        if not value or path.is_absolute() or ".." in path.parts:
            self.fail(name, "a relative path without '..'")
        return value

    def version(self) -> None:
        if self.values.get("schema_version") != SCHEMA_VERSION:
            self.fail("schema_version", str(SCHEMA_VERSION))


def parse_specification(path: Path) -> Specification:
    subject = Subject.SPECIFICATION
    fields = Fields(subject, load_object(path, subject))
    fields.closed(REQUIRED_FIELDS, frozenset({"environment"}))
    fields.version()
    test = Fields(subject, fields.nested("test"))
    test.closed(frozenset({"classname", "name"}))
    expected = Fields(subject, fields.nested("expected_red"))
    expected.closed(frozenset({"kind", "message"}))
    timeout = fields.values["timeout_seconds"]
    if type(timeout) is not int or not 1 <= timeout <= LONGEST_TIMEOUT:
        fields.fail("timeout_seconds", f"an integer from 1 to {LONGEST_TIMEOUT}")
    try:
        kind = Kind(expected.text("kind"))
    except ValueError:
        expected.fail("expected_red.kind", f"one of {[member.value for member in Kind]}")
    environment = fields.text_map("environment") if "environment" in fields.values else {}
    if any(not name or "=" in name or "\0" in name for name in environment):
        fields.fail("environment", "an object with valid variable names")
    return Specification(
        working_directory=fields.inside("working_directory", fields.text("working_directory")),
        argv=fields.texts("argv"),
        environment=environment,
        timeout_seconds=timeout,
        reports=fields.inside("reports", fields.text("reports")),
        test=Test(test.text("classname"), test.visible_text("name")),
        assertion_sources=tuple(
            fields.inside("assertion_sources", source)
            for source in sorted(set(fields.texts("assertion_sources")))
        ),
        expected_red=ExpectedRed(kind, expected.visible_text("message")),
    )


@dataclass(frozen=True, slots=True)
class RedRecord:
    sha256: str
    specification_digest: str
    assertion_sources: dict[str, str]


def parse_red_record(path: Path) -> RedRecord:
    subject = Subject.RED_RECORD
    fields = Fields(subject, load_object(path, subject))
    fields.version()
    if fields.values.get("type") != Outcome.RED:
        fields.fail("type", "RED")
    return RedRecord(
        sha256=sha256(path.read_bytes()),
        specification_digest=fields.text("specification_digest"),
        assertion_sources=fields.text_map("assertion_sources"),
    )


def digest_sources(root: Path, sources: Sequence[str]) -> dict[str, str]:
    try:
        return {source: sha256((root / source).read_bytes()) for source in sources}
    except OSError as error:
        raise UnusableError(Subject.ASSERTION_SOURCE, str(error)) from error


# Reports


@dataclass(frozen=True, slots=True)
class Problem:
    kind: Kind
    message: str


@dataclass(frozen=True, slots=True)
class Passed:
    pass


@dataclass(frozen=True, slots=True)
class Skipped:
    pass


@dataclass(frozen=True, slots=True)
class Broken:
    problems: tuple[Problem, ...]


@dataclass(frozen=True, slots=True)
class Case:
    test: Test
    result: Passed | Skipped | Broken


@dataclass(frozen=True, slots=True)
class Report:
    """The cases of one JUnit XML file, and when its suites say that they ran."""

    cases: tuple[Case, ...]
    ran_at: tuple[tuple[datetime, ...], ...]


@dataclass(frozen=True, slots=True)
class Reports:
    """Cases that this run reported, and cases that only an earlier run reported."""

    fresh: tuple[Case, ...]
    fresh_paths: tuple[str, ...]
    stale: tuple[Case, ...]
    stale_paths: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Stamp:
    modified_ns: int
    sha256: str


def problems(element: ET.Element) -> tuple[Problem, ...]:
    # Use the text only when the writer gives no message attribute: runners print test source in the text, so an
    # unrelated failure would match an expected message that the source quotes.
    return tuple(
        Problem(kind, child.get("message", "".join(child.itertext())))
        for kind in Kind
        for child in element.findall(kind)
    )


def parse_case(element: ET.Element) -> Case:
    name = element.get("name")
    if name is None:
        detail = "a testcase has no name"
        raise ReportError(detail)
    test = Test(element.get("classname", ""), name)
    # CTest marks a disabled test, and GoogleTest an unselected one, only with this attribute.
    if element.find("skipped") is not None or element.get("status") in {"disabled", "notrun"}:
        return Case(test, Skipped())
    found = problems(element)
    return Case(test, Broken(found) if found else Passed())


def check_counts(suite: ET.Element) -> None:
    """Reject a suite whose own counts name tests or problems that it does not list."""
    listed = sum(1 for _ in suite.iter("testcase"))
    if int(suite.get("tests", "0")) > listed:
        detail = f"a suite counts {suite.get('tests')} tests and lists {listed}"
        raise ReportError(detail)
    counted = any(int(suite.get(name, "0")) for name in ("failures", "errors"))
    if counted and all(suite.find(f".//{kind}") is None for kind in Kind):
        detail = "a suite counts problems and lists none"
        raise ReportError(detail)


def instants(text: str) -> tuple[datetime, ...]:
    """Read a suite timestamp. Without a zone it can be UTC or local time."""
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is not None:
        return (stamp,)
    return (stamp.replace(tzinfo=UTC), stamp.astimezone())


@dataclass(frozen=True, slots=True)
class Window:
    """The time of this run, widened to whole seconds because many writers round."""

    start: datetime
    end: datetime

    def holds(self, moments: tuple[datetime, ...]) -> bool:
        first, last = self.start.replace(microsecond=0), self.end + timedelta(seconds=1)
        return any(first <= moment <= last for moment in moments)


def parse_report(content: bytes) -> Report:
    try:
        root = ET.fromstring(content)  # noqa: S314 - written by the declared command
        if root.tag not in {"testsuites", "testsuite"}:
            detail = f"the root element is {root.tag}"
            raise ReportError(detail)
        suites = list(root.iter("testsuite"))
        for element in (root, *suites):
            check_counts(element)
        return Report(
            cases=(
                *(parse_case(element) for element in root.iter("testcase")),
                *(
                    Case(Test(suite.get("name", ""), ""), Broken(found))
                    for suite in dict.fromkeys((root, *suites))
                    if (found := problems(suite))
                ),
            ),
            ran_at=tuple(
                instants(text) for suite in suites if (text := suite.get("timestamp")) is not None
            ),
        )
    except (ET.ParseError, ValueError, OverflowError) as error:
        raise ReportError(str(error)) from error


def snapshot(directory: Path, pattern: str) -> dict[str, tuple[Stamp, bytes]]:
    return {
        path.relative_to(directory).as_posix(): (Stamp(path.stat().st_mtime_ns, sha256(data)), data)
        for path in sorted(directory.glob(pattern))
        if path.is_file()
        for data in (path.read_bytes(),)
    }


def collect(
    before: Mapping[str, Stamp], after: Mapping[str, tuple[Stamp, bytes]], window: Window
) -> Reports:
    """Separate this run's reports from earlier ones.

    An untouched file is stale. A rewritten file is stale too when a suite in it did not run in
    this window: Gradle restores such a report from its build cache with a new modification time.
    A rewritten report without a timestamp counts as fresh, because nothing in it shows its age.
    """
    fresh: dict[str, tuple[Case, ...]] = {}
    stale: dict[str, tuple[Case, ...]] = {}
    for path, (stamp, content) in after.items():
        untouched = before.get(path) == stamp
        try:
            report = parse_report(content)
        except ReportError as error:
            if untouched:
                stale[path] = ()
                continue
            detail = f"{path}: {error}"
            raise ReportError(detail) from error
        old = untouched or not all(map(window.holds, report.ran_at))
        (stale if old else fresh)[path] = report.cases
    return Reports(
        fresh=tuple(case for cases in fresh.values() for case in cases),
        fresh_paths=tuple(fresh),
        stale=tuple(case for cases in stale.values() for case in cases),
        stale_paths=tuple(stale),
    )


# Verdict


@dataclass(frozen=True, slots=True)
class Red:
    problems: tuple[Problem, ...]
    other_failures: tuple[Test, ...]


@dataclass(frozen=True, slots=True)
class Green:
    red_record_sha256: str


@dataclass(frozen=True, slots=True)
class Invalid:
    reason: Reason
    detail: str


@dataclass(frozen=True, slots=True)
class EmptySelection:
    reported_tests: tuple[Test, ...]


type Verdict = Red | Green | Invalid | EmptySelection


def named(tests: Sequence[Test]) -> str:
    return ", ".join(f"{test.classname}::{test.name}" for test in tests[:CASE_LIMIT])


def judge_absent(
    test: Test, status: int, reports: Reports, broken: tuple[Test, ...]
) -> Invalid | EmptySelection:
    if not reports.fresh_paths:
        if reports.stale_paths and status == 0:
            return Invalid(Reason.STALE_REPORT, "the command succeeded and ran no test again")
        return Invalid(Reason.NO_REPORT, f"exit status {status}, and no report from this run")
    if broken:
        return Invalid(Reason.NOT_COLLECTED, f"only other entries failed: {named(broken)}")
    if any(case.test == test for case in reports.stale):
        return Invalid(Reason.STALE_REPORT, "only a report from an earlier run names the test")
    return EmptySelection(tuple(case.test for case in reports.fresh[:CASE_LIMIT]))


def judge_broken(
    expected: ExpectedRed, status: int, result: Broken, broken: tuple[Test, ...]
) -> Red | Invalid:
    if status == 0:
        return Invalid(Reason.EXIT_CONTRADICTS_REPORT, "the test failed and the exit status is 0")
    observed = "; ".join(f"{item.kind}: {item.message[:MESSAGE_LIMIT]}" for item in result.problems)
    if any(item.kind is not expected.kind for item in result.problems):
        return Invalid(Reason.WRONG_FAILURE_KIND, observed)
    if not any(expected.message in item.message for item in result.problems):
        return Invalid(Reason.WRONG_FAILURE_MESSAGE, observed)
    return Red(result.problems, broken)


def judge_passed(status: int, broken: tuple[Test, ...], red: RedRecord | None) -> Green | Invalid:
    if broken:
        return Invalid(Reason.ANOTHER_TEST_FAILED, named(broken))
    if status != 0:
        return Invalid(
            Reason.EXIT_CONTRADICTS_REPORT, f"no test failed and the exit status is {status}"
        )
    if red is None:
        return Invalid(Reason.PASSED_WITHOUT_RED, "the test passes and no RED record was given")
    return Green(red.sha256)


def judge(
    specification: Specification, status: int, reports: Reports, red: RedRecord | None
) -> Verdict:
    if status < 0:
        return Invalid(Reason.EXIT_CONTRADICTS_REPORT, f"signal {-status} ended the command")
    selected = [case for case in reports.fresh if case.test == specification.test]
    broken = tuple(
        case.test
        for case in reports.fresh
        if case.test != specification.test and isinstance(case.result, Broken)
    )
    if not selected:
        return judge_absent(specification.test, status, reports, broken)
    if len(selected) > 1:
        return Invalid(Reason.AMBIGUOUS_TEST, f"{len(selected)} results have this identity")
    result = selected[0].result
    match result:
        case Skipped():
            return Invalid(Reason.SKIPPED, "the runner skipped the test")
        case Broken():
            return judge_broken(specification.expected_red, status, result, broken)
        case Passed():
            return judge_passed(status, broken, red)
        case _:
            assert_never(result)


def changed_since(
    red: RedRecord, specification: Specification, sources: Mapping[str, str]
) -> Invalid | None:
    if red.specification_digest != specification.digest():
        return Invalid(Reason.SPECIFICATION_CHANGED, "take RED again with this specification")
    if red.assertion_sources != sources:
        changed = sorted(
            path for path, digest in sources.items() if red.assertion_sources.get(path) != digest
        )
        return Invalid(Reason.ASSERTION_SOURCE_CHANGED, ", ".join(changed))
    return None


# Effects


@dataclass(frozen=True, slots=True)
class Finished:
    status: int


@dataclass(frozen=True, slots=True)
class TimedOut:
    pass


@dataclass(frozen=True, slots=True)
class NotStarted:
    detail: str


@dataclass(frozen=True, slots=True)
class Execution:
    started_at: str
    finished_at: str
    exit_status: int | None
    fresh_reports: tuple[str, ...]
    stale_reports: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Observation:
    verdict: Verdict
    execution: Execution | None


def kill_group(process: subprocess.Popen[bytes]) -> None:
    # The leader is not reaped yet, so its group ID still belongs to this run.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # macOS answers EPERM when only exited processes remain in the group.
        process.kill()
    _ = process.wait()


def execute(specification: Specification, directory: Path) -> Finished | TimedOut | NotStarted:
    """Run the command in its own process group, with its output on stderr."""
    try:
        process = subprocess.Popen(
            specification.argv,
            cwd=directory,
            env={**os.environ, **specification.environment},
            stdin=subprocess.DEVNULL,
            stdout=STDERR,
            stderr=STDERR,
            start_new_session=True,
        )
    except OSError as error:
        return NotStarted(str(error))
    try:
        return Finished(process.wait(timeout=specification.timeout_seconds))
    except subprocess.TimeoutExpired:
        return TimedOut()
    finally:
        if process.returncode is None:
            kill_group(process)


def observe(
    specification: Specification,
    root: Path,
    sources: Mapping[str, str],
    red: RedRecord | None,
) -> Observation:
    if red is not None and (change := changed_since(red, specification, sources)) is not None:
        return Observation(change, None)
    directory = root / specification.working_directory
    try:
        earlier = snapshot(directory, specification.reports)
    except (OSError, ValueError) as error:
        raise UnusableError(Subject.REPORTS, str(error)) from error
    before = {path: stamp for path, (stamp, _) in earlier.items()}
    started = datetime.now(UTC)
    process = execute(specification, directory)
    finished = datetime.now(UTC)
    window = Window(started, finished)

    def ended(verdict: Verdict, status: int | None, reports: Reports | None) -> Observation:
        return Observation(
            verdict,
            Execution(
                started_at=started.isoformat(),
                finished_at=finished.isoformat(),
                exit_status=status,
                fresh_reports=reports.fresh_paths if reports else (),
                stale_reports=reports.stale_paths if reports else (),
            ),
        )

    match process:
        case NotStarted(detail):
            return Observation(Invalid(Reason.NOT_STARTED, detail), None)
        case TimedOut():
            limit = f"stopped after {specification.timeout_seconds} seconds"
            return ended(Invalid(Reason.TIMEOUT, limit), None, None)
        case Finished(status):
            try:
                unchanged = digest_sources(root, specification.assertion_sources) == sources
            except UnusableError:
                unchanged = False
            if not unchanged:
                detail = "the command changed a declared assertion source"
                reason = Reason.ASSERTION_SOURCE_CHANGED_DURING_RUN
                return ended(Invalid(reason, detail), status, None)
            try:
                reports = collect(before, snapshot(directory, specification.reports), window)
            except (ReportError, OSError) as error:
                return ended(Invalid(Reason.MALFORMED_REPORT, str(error)), status, None)
            return ended(judge(specification, status, reports, red), status, reports)
        case _:
            assert_never(process)


@dataclass(frozen=True, slots=True)
class GitAnswer:
    text: str


@dataclass(frozen=True, slots=True)
class GitUnavailable:
    detail: str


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


def rev_parse(directory: Path, *arguments: str) -> GitAnswer | GitUnavailable:
    environment = {key: value for key, value in os.environ.items() if key not in LOCATION_VARIABLES}
    try:
        result = subprocess.run(
            ["git", "-C", directory, "rev-parse", *arguments],
            capture_output=True,
            text=True,
            check=False,
            env=environment,
        )
    except OSError as error:
        return GitUnavailable(str(error))
    if result.returncode != 0:
        return GitUnavailable(result.stderr.strip())
    return GitAnswer(result.stdout.removesuffix("\n"))


def describe_head(root: Path) -> dict[str, str]:
    head = rev_parse(root, "--verify", "HEAD")
    match head:
        case GitAnswer(text):
            return {"type": "HEAD", "commit": text}
        case GitUnavailable(detail):
            return {"type": "UNAVAILABLE", "detail": detail}
        case _:
            assert_never(head)


def find_root(specification: Path, declared: Path | None) -> Path:
    if declared is not None:
        if not declared.is_dir():
            raise UnusableError(Subject.ROOT, f"{declared} is not a directory")
        return declared.resolve()
    found = rev_parse(specification.resolve().parent, "--show-toplevel")
    match found:
        case GitAnswer(text):
            return Path(text)
        case GitUnavailable(detail):
            raise UnusableError(Subject.ROOT, f"pass --root: {detail}")
        case _:
            assert_never(found)


def describe(verdict: Verdict) -> dict[str, object]:
    match verdict:
        case Red():
            return {"type": Outcome.RED, **asdict(verdict)}
        case Green():
            return {"type": Outcome.GREEN, **asdict(verdict)}
        case Invalid():
            return {"type": Outcome.INVALID, **asdict(verdict)}
        case EmptySelection():
            return {"type": Outcome.EMPTY_SELECTION, **asdict(verdict)}
        case _:
            assert_never(verdict)


def meets(verdict: Verdict, expect: Expect) -> bool:
    match expect:
        case Expect.RED:
            return isinstance(verdict, Red)
        case Expect.GREEN:
            return isinstance(verdict, Green)
        case _:
            assert_never(expect)


@dataclass(frozen=True, slots=True)
class Request:
    specification: Path
    record: Path
    expect: Expect
    red: Path | None
    root: Path | None


class Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> NoReturn:
        raise UnusableError(Subject.ARGUMENTS, message)


def parse_request(argv: Sequence[str]) -> Request:
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the check once and write its record")
    _ = run.add_argument("--spec", type=Path, required=True, help="JSON check specification")
    _ = run.add_argument("--record", type=Path, required=True, help="new file for the record")
    _ = run.add_argument("--expect", type=Expect, choices=list(Expect), required=True)
    _ = run.add_argument("--red", type=Path, help="RED record that a GREEN completes")
    _ = run.add_argument("--root", type=Path, help="default: the Git root that holds --spec")
    args = parser.parse_args(argv)
    if args.expect is Expect.RED and args.red is not None:
        parser.error("--red applies only to --expect green")
    return Request(args.spec, args.record, args.expect, args.red, args.root)


def write_new(path: Path, text: str) -> None:
    """Create a file. A failed write leaves no part of it, because that part would block a retry."""
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        try:
            _ = stream.write(text)
            stream.flush()
        except OSError:
            path.unlink()
            raise


def run(request: Request) -> tuple[dict[str, object], int]:
    if os.name != "posix":
        raise UnusableError(Subject.PLATFORM, "POSIX process groups are required")
    specification = parse_specification(request.specification)
    root = find_root(request.specification, request.root)
    if not (root / specification.working_directory).is_dir():
        raise UnusableError(Subject.WORKING_DIRECTORY, "working_directory does not exist")
    sources = digest_sources(root, specification.assertion_sources)
    red = parse_red_record(request.red) if request.red is not None else None
    if request.record.exists() or not request.record.parent.is_dir():
        raise UnusableError(Subject.RECORD, "--record must be a new file in an existing directory")
    observation = observe(specification, root, sources, red)
    record = {
        "schema_version": SCHEMA_VERSION,
        **describe(observation.verdict),
        "execution": asdict(observation.execution) if observation.execution else None,
        "specification_digest": specification.digest(),
        "specification": asdict(specification),
        "assertion_sources": sources,
        "git": describe_head(root),
    }
    try:
        write_new(request.record, json.dumps(record, indent=2) + "\n")
    except OSError as error:
        raise UnusableError(Subject.RECORD, str(error)) from error
    return record, 0 if meets(observation.verdict, request.expect) else 1


def main(argv: Sequence[str]) -> int:
    try:
        record, status = run(parse_request(argv))
    except UnusableError as error:
        print(error.detail, file=sys.stderr)
        record, status = (
            {
                "schema_version": SCHEMA_VERSION,
                "type": Outcome.UNUSABLE_INPUT,
                "subject": error.subject,
                "detail": error.detail,
            },
            2,
        )
    print(json.dumps(record))
    return status


def stop(number: int, _frame: object) -> NoReturn:
    """Leave through `finally`, so that a stopped script also stops its command."""
    raise SystemExit(128 + number)


if __name__ == "__main__":
    _ = signal.signal(signal.SIGTERM, stop)
    raise SystemExit(main(sys.argv[1:]))
