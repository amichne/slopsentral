"""Outcomes of check_record.py.

The fixtures are native reports from pytest 8.4.2, Node.js 24.21.0 (`--test-reporter=junit`) and
Gradle 8.14.3 with JUnit 5.11.4. Host names, directories, and trailing spaces were removed.
"""

import fcntl
import importlib.util
import json
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import ModuleType
from typing import Final, cast

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "check_record.py"
FIXTURES = Path(__file__).parent / "fixtures"
SPEC: Final[ModuleSpec | None] = importlib.util.spec_from_file_location("check_record", SCRIPT)
assert SPEC is not None
assert SPEC.loader is not None
MODULE: Final[ModuleType] = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)
main: Final[Callable[[Sequence[str]], int]] = MODULE.main

RED: Final = "pytest-red.xml"
GREEN: Final = "pytest-green.xml"
MESSAGE = "page lost an identity"

# Stands in for a test runner: it publishes the prepared report and exits as told.
RUNNER = """
import datetime, pathlib, sys
plan = pathlib.Path("plan")
if (plan / "report.xml").exists():
    now = datetime.datetime.now(datetime.UTC).isoformat()
    text = (plan / "report.xml").read_text().replace("RUN_TIME", now)
    pathlib.Path("out/report.xml").write_text(text)
if (plan / "rewrite").exists():
    pathlib.Path("test_page.py").write_text("weaker")
sys.exit(int((plan / "status").read_text()))
"""

# Starts a child that keeps a lock for as long as it lives, then waits.
HANGING_RUNNER = """
import pathlib, subprocess, sys, time
child = "import fcntl, pathlib, time; lock = open('lock', 'w'); fcntl.flock(lock, fcntl.LOCK_EX);"
child += "pathlib.Path('ready').touch(); time.sleep(60)"
subprocess.Popen([sys.executable, "-S", "-c", child])
time.sleep(60)
"""


def report(name: str) -> str:
    """Read a fixture that the runner stamps with the time of its run."""
    return re.sub(r'timestamp="[^"]*"', 'timestamp="RUN_TIME"', (FIXTURES / name).read_text())


@dataclass
class Workspace:
    root: Path
    capture: pytest.CaptureFixture[str]
    fields: dict[str, object] = field(default_factory=dict)
    runs: int = 0

    def __post_init__(self) -> None:
        (self.root / "out").mkdir()
        (self.root / "plan").mkdir()
        _ = (self.root / "test_page.py").write_text("assert page() == [1, 2, 3, 4]")
        self.fields = {
            "schema_version": 1,
            "working_directory": ".",
            "argv": [sys.executable, "-I", "-S", "-c", RUNNER],
            "timeout_seconds": 30,
            "reports": "out/*.xml",
            "test": {"classname": "test_page", "name": "test_resumes_in_order"},
            "assertion_sources": ["test_page.py"],
            "expected_red": {"kind": "failure", "message": MESSAGE},
        }

    def arguments(self, expect: str, *extra: str | Path) -> list[str]:
        self.runs += 1
        spec = self.root / "check.json"
        _ = spec.write_text(json.dumps(self.fields))
        record = self.root / f"record-{self.runs}.json"
        options = ["--spec", spec, "--record", record, "--root", self.root, *extra]
        return ["run", "--expect", expect, *map(str, options)]

    def check(self, expect: str, *extra: str | Path) -> tuple[int, dict[str, object]]:
        status = main(self.arguments(expect, *extra))
        output = cast("dict[str, object]", json.loads(self.capture.readouterr().out))
        record = self.root / f"record-{self.runs}.json"
        if status != 2:
            assert json.loads(record.read_text()) == output
        return status, output

    def plan(self, content: str | None, status: int) -> None:
        path = self.root / "plan/report.xml"
        path.unlink(missing_ok=True)
        if content is not None:
            _ = path.write_text(content)
        _ = (self.root / "plan/status").write_text(str(status))

    def take_red(self) -> Path:
        self.plan(report(RED), 1)
        assert self.check("red")[0] == 0
        return self.root / f"record-{self.runs}.json"


@pytest.fixture
def workspace(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> Workspace:
    root = tmp_path / "répo with space"
    root.mkdir()
    return Workspace(root, capfd)


def verdict(output: dict[str, object]) -> object:
    return output.get("reason", output["type"])


def test_red_then_green(workspace: Workspace) -> None:
    red = workspace.take_red()
    workspace.plan(report(GREEN), 0)
    status, output = workspace.check("green", "--red", red)
    assert (status, output["type"]) == (0, "GREEN")
    assert output["specification_digest"] == json.loads(red.read_text())["specification_digest"]


@pytest.mark.parametrize(("expect", "other"), [("red", GREEN), ("green", RED)])
def test_other_outcome_is_not_success(workspace: Workspace, expect: str, other: str) -> None:
    workspace.plan(report(other), int(other == RED))
    status, output = workspace.check(expect)
    assert (status, verdict(output)) == (1, "RED" if other == RED else "PASSED_WITHOUT_RED")


CASE = '<testcase classname="test_page" name="test_resumes_in_order" time="0.001">'
OTHER = '<testcase classname="test_page" name="test_keeps_size" time="0.000" />'
OTHER_FAILS: Final[str] = OTHER.replace("/>", '><failure message="x">x</failure></testcase>')


def edited(name: str, *changes: tuple[str, str]) -> str:
    text = report(name)
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    return text


@pytest.mark.parametrize(
    ("content", "status", "expected"),
    [
        pytest.param(edited(RED, (OTHER, OTHER_FAILS)), 1, "RED", id="red-lists-others"),
        # The text quotes the assertion that the test source holds. Only the message counts.
        pytest.param(
            edited(RED, (f'message="AssertionError: {MESSAGE}', 'message="ZeroDivisionError')),
            1,
            "WRONG_FAILURE_MESSAGE",
            id="message-only-in-source",
        ),
        pytest.param(
            edited(RED, ("<failure", "<error"), ("</failure", "</error")),
            1,
            "WRONG_FAILURE_KIND",
            id="kind",
        ),
        pytest.param(report(RED), 0, "EXIT_CONTRADICTS_REPORT", id="failed-exit-0"),
        pytest.param(report(GREEN), 1, "EXIT_CONTRADICTS_REPORT", id="passed-exit-1"),
        pytest.param(edited(GREEN, (OTHER, OTHER_FAILS)), 1, "ANOTHER_TEST_FAILED", id="other"),
        pytest.param(
            edited(GREEN, (OTHER, OTHER + '<error message="teardown" />')),
            1,
            "ANOTHER_TEST_FAILED",
            id="suite-level-error",
        ),
        pytest.param(
            edited(GREEN, ("</testsuites>", '<error message="crash" /></testsuites>')),
            0,
            "ANOTHER_TEST_FAILED",
            id="root-level-error",
        ),
        pytest.param(edited(RED, (CASE, CASE + "<skipped />")), 0, "SKIPPED", id="skipped"),
        *(
            pytest.param(
                edited(GREEN, (CASE[:-1], f'{CASE[:-1]} status="{status}"')),
                0,
                "SKIPPED",
                id=status,
            )
            for status in ("disabled", "notrun")
        ),
        pytest.param(
            edited(GREEN, (OTHER, OTHER.replace("test_keeps_size", "test_resumes_in_order"))),
            0,
            "AMBIGUOUS_TEST",
            id="ambiguous",
        ),
        pytest.param(report("pytest-empty.xml"), 5, "EMPTY_SELECTION", id="zero-tests"),
        pytest.param(
            edited(GREEN, ("test_resumes_in_order", "test_renamed")),
            0,
            "EMPTY_SELECTION",
            id="absent",
        ),
        pytest.param(report("pytest-collection-error.xml"), 2, "NOT_COLLECTED", id="collection"),
        pytest.param(None, 1, "NO_REPORT", id="no-report"),
        pytest.param(report(GREEN)[:-20], 0, "MALFORMED_REPORT", id="truncated-xml"),
        pytest.param("<html />", 0, "MALFORMED_REPORT", id="other-xml"),
        pytest.param(edited(GREEN, (OTHER, "")), 0, "MALFORMED_REPORT", id="missing-case"),
        pytest.param(
            edited(GREEN, ('failures="0"', 'failures="1"')),
            0,
            "MALFORMED_REPORT",
            id="unlisted-failure",
        ),
        pytest.param(
            (FIXTURES / GREEN).read_text(), 0, "STALE_REPORT", id="restored-from-build-cache"
        ),
    ],
)
def test_report_verdicts(
    workspace: Workspace, content: str | None, status: int, expected: str
) -> None:
    red = workspace.take_red()
    for path in (workspace.root / "out").iterdir():
        path.unlink()
    workspace.plan(content, status)
    code, output = workspace.check("green", "--red", red)
    assert (code, verdict(output)) == (1, expected)


@pytest.mark.parametrize(
    ("status", "expected"), [(0, "STALE_REPORT"), (1, "NO_REPORT")], ids=["cached", "compile"]
)
def test_untouched_report_is_not_evidence(workspace: Workspace, status: int, expected: str) -> None:
    red = workspace.take_red()
    _ = (workspace.root / "out/report.xml").write_text(report(GREEN))
    workspace.plan(None, status)
    code, output = workspace.check("green", "--red", red)
    assert (code, verdict(output)) == (1, expected)
    execution = cast("dict[str, object]", output["execution"])
    assert (execution["fresh_reports"], execution["stale_reports"]) == ([], ["out/report.xml"])


@pytest.mark.parametrize("zone", ["America/New_York", "Europe/Berlin", "UTC"])
@pytest.mark.parametrize("written_in", ["local", "utc"])
@pytest.mark.parametrize("case", [(timedelta(), "GREEN"), (timedelta(minutes=50), "STALE_REPORT")])
def test_a_timestamp_without_a_zone_must_match_this_run(
    workspace: Workspace,
    monkeypatch: pytest.MonkeyPatch,
    zone: str,
    written_in: str,
    case: tuple[timedelta, str],
) -> None:
    age, expected = case
    red = workspace.take_red()
    with monkeypatch.context() as patch:
        patch.setenv("TZ", zone)
        time.tzset()
        ran = datetime.now(UTC) - age
        naive = (ran.astimezone() if written_in == "local" else ran).replace(
            tzinfo=None, microsecond=0
        )
        # The prepared report is written before the run, so allow for the time in between.
        stamp = (naive + timedelta(seconds=int(not age))).isoformat()
        workspace.plan(report(GREEN).replace("RUN_TIME", stamp), 0)
        observed = verdict(workspace.check("green", "--red", red)[1])
    time.tzset()
    assert observed == expected


def test_only_a_stale_report_names_the_test(workspace: Workspace) -> None:
    red = workspace.take_red()
    _ = (workspace.root / "out/earlier.xml").write_text((FIXTURES / GREEN).read_text())
    workspace.plan(edited(GREEN, ("test_resumes_in_order", "test_renamed")), 0)
    assert verdict(workspace.check("green", "--red", red)[1]) == "STALE_REPORT"


def test_changed_specification_breaks_the_comparison(workspace: Workspace) -> None:
    red = workspace.take_red()
    workspace.plan(report(GREEN), 0)
    workspace.fields["environment"] = {"PAGE_SIZE": "4"}
    code, output = workspace.check("green", "--red", red)
    assert (code, verdict(output), output["execution"]) == (1, "SPECIFICATION_CHANGED", None)


def test_changed_assertion_breaks_the_comparison(workspace: Workspace) -> None:
    red = workspace.take_red()
    workspace.plan(report(GREEN), 0)
    _ = (workspace.root / "test_page.py").write_text("assert page()")
    code, output = workspace.check("green", "--red", red)
    assert (code, verdict(output)) == (1, "ASSERTION_SOURCE_CHANGED")
    assert output["detail"] == "test_page.py"


def test_run_that_rewrites_its_assertion(workspace: Workspace) -> None:
    red = workspace.take_red()
    workspace.plan(report(GREEN), 0)
    (workspace.root / "plan/rewrite").touch()
    code, output = workspace.check("green", "--red", red)
    assert (code, verdict(output)) == (1, "ASSERTION_SOURCE_CHANGED_DURING_RUN")


def test_command_that_cannot_start(workspace: Workspace) -> None:
    workspace.fields["argv"] = ["./absent runner"]
    code, output = workspace.check("red")
    assert (code, verdict(output)) == (1, "NOT_STARTED")


def test_command_that_a_signal_ends(workspace: Workspace) -> None:
    kill = "import os; os.kill(os.getpid(), 9)"
    workspace.fields["argv"] = [sys.executable, "-I", "-S", "-c", kill]
    code, output = workspace.check("red")
    assert (code, verdict(output)) == (1, "EXIT_CONTRADICTS_REPORT")


def becomes_free(path: Path) -> bool:
    """Whether the lock holder dies soon. A killed process can stay visible as a zombie."""
    deadline = time.monotonic() + 5
    with path.open("a") as lock:
        while time.monotonic() < deadline:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                time.sleep(0.02)
            else:
                return True
    return False


def test_timeout_stops_the_whole_group(workspace: Workspace) -> None:
    workspace.fields["argv"] = [sys.executable, "-I", "-S", "-c", HANGING_RUNNER]
    workspace.fields["timeout_seconds"] = 1
    code, output = workspace.check("red")
    assert (code, verdict(output)) == (1, "TIMEOUT")
    assert (workspace.root / "ready").exists()
    assert becomes_free(workspace.root / "lock")


def test_termination_stops_the_whole_group(workspace: Workspace) -> None:
    workspace.fields["argv"] = [sys.executable, "-I", "-S", "-c", HANGING_RUNNER]
    command = [sys.executable, str(SCRIPT), *workspace.arguments("red")]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        while not (workspace.root / "ready").exists() and process.poll() is None:
            time.sleep(0.02)
        process.terminate()
        output, _ = process.communicate(timeout=10)
    assert (process.returncode, output) == (128 + signal.SIGTERM, b"")
    assert becomes_free(workspace.root / "lock")


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("schema_version", 2),
        ("argv", "pytest -q"),
        ("argv", []),
        ("timeout_seconds", 0),
        ("working_directory", "../elsewhere"),
        ("reports", "/out/report.xml"),
        ("test", {"classname": "test_page", "name": ""}),
        ("expected_red", {"kind": "failure", "message": " "}),
        ("expected_red", {"kind": "crash", "message": MESSAGE}),
        ("assertion_sources", []),
        ("enviroment", {}),
    ],
)
def test_unusable_specification(workspace: Workspace, name: str, value: object) -> None:
    workspace.fields[name] = value
    code, output = workspace.check("red")
    assert (code, output["type"], output["subject"]) == (2, "UNUSABLE_INPUT", "SPECIFICATION")


def test_unusable_companions(workspace: Workspace) -> None:
    red = workspace.take_red()
    workspace.plan(report(GREEN), 0)
    assert workspace.check("red", "--red", red)[1]["subject"] == "ARGUMENTS"
    assert workspace.check("green", "--red", workspace.root / "check.json")[1]["subject"] == (
        "RED_RECORD"
    )
    assert workspace.check("green", "--record", red)[1]["subject"] == "RECORD"
    workspace.fields["assertion_sources"] = ["absent.py"]
    assert workspace.check("red")[1]["subject"] == "ASSERTION_SOURCE"
    workspace.fields["working_directory"] = "absent"
    assert workspace.check("red")[1]["subject"] == "WORKING_DIRECTORY"
    assert workspace.check("red", "--root", workspace.root / "absent")[1]["subject"] == "ROOT"


@pytest.mark.parametrize(
    ("fixture", "classname", "name"),
    [
        ("node-red.xml", "page", "resumes in order"),
        ("gradle-red.xml", "demo.PageTest", "resumesInOrder()"),
    ],
)
def test_other_native_reports(
    workspace: Workspace, fixture: str, classname: str, name: str
) -> None:
    workspace.fields["test"] = {"classname": classname, "name": name}
    workspace.plan(report(fixture), 1)
    code, output = workspace.check("red")
    # Node.js also reports a failure for its `todo` test, which does not count.
    assert (code, output["type"], output["other_failures"]) == (0, "RED", [])


def test_pytest_from_red_to_green(workspace: Workspace) -> None:
    source = "from page import page\n\ndef test_resumes_in_order():\n"
    source += f'    assert page() == [1, 2, 3, 4], "{MESSAGE}"\n'
    _ = (workspace.root / "test_page.py").write_text(source)
    runner = ["-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-c", "/dev/null"]
    options = ["--rootdir=.", "--junitxml=out/report.xml", "test_page.py"]
    workspace.fields["argv"] = [sys.executable, *runner, *options]
    _ = (workspace.root / "page.py").write_text("def page(): return [1, 2, 3]\n")
    assert workspace.check("red")[0] == 0
    red = workspace.root / f"record-{workspace.runs}.json"
    _ = (workspace.root / "page.py").write_text("def page(): return [1, 2, 3, 4]\n")
    assert workspace.check("green", "--red", red)[0] == 0


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not on PATH")
def test_node_from_red_to_green(workspace: Workspace) -> None:
    source = 'import assert from "node:assert/strict";\nimport { test } from "node:test";\n'
    source += 'import { page } from "./page.mjs";\n'
    source += f'test("resumes", () => assert.equal(page(), 4, "{MESSAGE}"));\n'
    _ = (workspace.root / "page.test.mjs").write_text(source)
    options = ["--test-reporter=junit", "--test-reporter-destination=out/report.xml"]
    workspace.fields["argv"] = ["node", "--test", *options, "page.test.mjs"]
    workspace.fields["test"] = {"classname": "test", "name": "resumes"}
    workspace.fields["assertion_sources"] = ["page.test.mjs"]
    assert verdict(workspace.check("red")[1]) == "NOT_COLLECTED"
    _ = (workspace.root / "page.mjs").write_text("export const page = () => 3;\n")
    assert workspace.check("red")[0] == 0
    red = workspace.root / f"record-{workspace.runs}.json"
    _ = (workspace.root / "page.mjs").write_text("export const page = () => 4;\n")
    assert workspace.check("green", "--red", red)[0] == 0


def test_command_line_finds_the_git_root(workspace: Workspace) -> None:
    _ = subprocess.run(["git", "init", "-q", workspace.root], check=True)
    workspace.plan(report(RED), 1)
    arguments = workspace.arguments("red")
    at = arguments.index("--root")
    del arguments[at : at + 2]
    result = subprocess.run(
        ["uv", "run", "--locked", "--script", SCRIPT, *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    output = cast("dict[str, object]", json.loads(result.stdout))
    assert (result.returncode, output["type"]) == (0, "RED")
    assert cast("dict[str, str]", output["git"])["type"] == "UNAVAILABLE"
