"""Fixtures: JUnit XML from Gradle 8.14.3 with the test-retry plugin 1.6.2 (`maxRetries = 2`).

`merged` files have `mergeReruns = true`; `separate` files have the default `false`. `CT` has
a constant failure and a disabled test; `Flaky` passes on its second run. Host names were
replaced and stack frames removed. `ctest` is from CTest 3.28.3. `tools/tests/junit-results.test.mjs` covers the parse contract.
"""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures/junit"
SCRIPT = "junit_results"

type Run = Callable[..., tuple[int | str | None, dict[str, object]]]

PASSED = '<testsuite name="A" tests="1" timestamp="2026-12-22T00:10:26.393Z"><testcase name="a"/></testsuite>'
SKIPPED = '<testsuite tests="1" skipped="1"><testcase name="a"><skipped/></testcase></testsuite>'
FAILED = '<testsuite tests="1" failures="1"><testcase name="a"><failure/></testcase></testsuite>'


def project(root: Path, *reports: str) -> Path:
    directory = root / "app/build/test-results/test"
    directory.mkdir(parents=True, exist_ok=True)
    for index, report in enumerate(reports):
        _ = (directory / f"TEST-{index}.xml").write_text(report, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("reports", "verdict", "parsed"),
    [
        ((PASSED,), "PASSED", True),
        ((PASSED, SKIPPED), "PASSED", True),
        ((PASSED, FAILED), "FAILED", True),
        ((SKIPPED,), "ALL_SKIPPED", True),
        (('<testsuite tests="0"/>',), "NO_TESTS", True),
        (("<testsuites/>",), "NO_TESTS", True),
        ((), "NO_REPORTS", False),
        ((PASSED, "<testsuite"), "INCOMPLETE", False),
    ],
)
def test_verdicts(
    tmp_path: Path, run: Run, *, reports: tuple[str, ...], verdict: str, parsed: bool
) -> None:
    root = project(tmp_path, *reports)
    status, output = run(SCRIPT, root)
    assert (status, output["ok"], output["verdict"]) == (int(not parsed), parsed, verdict)
    status, required = run(SCRIPT, root, "--require-pass")
    assert (status, required) == (int(verdict != "PASSED"), output)


@pytest.mark.parametrize(
    ("name", "counts", "messages"),
    [
        ("merged-CT", (7, 3), ["expected: <3> but was: <2>"]),
        ("separate-CT", (7, 3), ["expected: <3> but was: <2>"] * 3),
        ("merged-Flaky", (2, 1), ["first"]),
        ("separate-Flaky", (2, 1), ["first"]),
    ],
)
def test_real_retries_count_as_executions(
    tmp_path: Path, run: Run, name: str, counts: tuple[int, int], messages: list[str]
) -> None:
    report = (FIXTURES / f"{name}.xml").read_text(encoding="utf-8")
    status, output = run(SCRIPT, project(tmp_path, report), "--require-pass")
    assert (status, output["verdict"]) == (1, "FAILED")
    assert (output["total"], output["failed"]) == counts
    failures: Any = output["failures"]
    prefix = "org.opentest4j.AssertionFailedError: "
    assert [item["message"].removeprefix(prefix) for item in failures] == messages


@pytest.mark.parametrize(
    "report",
    [
        '<testsuite tests="2"><testcase name="a"/></testsuite>',
        '<testsuite tests="0"><testcase name="a"/></testsuite>',
        '<testsuite tests="1" failures="0"><testcase name="a"><failure/></testcase></testsuite>',
        '<testsuite tests="1" failures="1"><testcase name="a"/></testsuite>',
        '<testsuite tests="1" errors="1"><testcase name="a"><failure/></testcase></testsuite>',
        '<testsuite tests="1" skipped="1"><testcase name="a"/></testsuite>',
        f'<testsuites tests="1" failures="1">{PASSED}</testsuites>',
    ],
)
def test_contradictory_totals(tmp_path: Path, run: Run, report: str) -> None:
    status, output = run(SCRIPT, project(tmp_path, report))
    assert (status, output["verdict"]) == (1, "INCOMPLETE")
    path = "app/build/test-results/test/TEST-0.xml"
    assert output["errors"] == [{"kind": "invalid-data", "path": path}]


def test_failure_beside_a_nested_suite(tmp_path: Path, run: Run) -> None:
    nested = (
        f'<testsuite tests="2" failures="1">{PASSED}'
        '<testcase name="b"><failure/></testcase></testsuite>'
    )
    status, output = run(SCRIPT, project(tmp_path, nested))
    assert (status, output["verdict"], output["total"]) == (0, "FAILED", 2)


def test_since(tmp_path: Path, run: Run) -> None:
    root = project(tmp_path, PASSED)
    # Older Gradle versions write no fraction, so the same second counts as fresh.
    for since in ("2026-12-22T00:10:26.900Z", "2026-12-22T02:10:26+02:00"):
        status, output = run(SCRIPT, root, "--require-pass", "--since", since)
        assert (status, output["verdict"], output["staleReports"]) == (0, "PASSED", [])
    status, output = run(SCRIPT, root, "--since", "2026-12-22T00:10:27Z")
    path = "app/build/test-results/test/TEST-0.xml"
    assert (status, output["verdict"], output["status"]) == (1, "STALE_REPORTS", "incomplete")
    assert output["errors"] == [{"kind": "stale-report", "path": path}]


def test_since_excludes_undated_and_older_reports(tmp_path: Path, run: Run) -> None:
    status, output = run(
        SCRIPT, project(tmp_path, PASSED, FAILED), "--since", "2026-12-22T00:00:00Z"
    )
    assert (status, output["verdict"], output["total"]) == (0, "PASSED", 1)
    assert output["staleReports"] == ["app/build/test-results/test/TEST-1.xml"]


def test_failure_outside_every_suite(tmp_path: Path, run: Run) -> None:
    loose = f'<testsuites>{PASSED}<testcase name="b"><failure/></testcase></testsuites>'
    status, output = run(SCRIPT, project(tmp_path, loose), "--require-pass")
    assert (status, output["verdict"], output["failed"]) == (1, "FAILED", 1)


@pytest.mark.parametrize(
    "report",
    [
        f'<testsuites>{PASSED}<group><testcase name="b"><failure/></testcase></group></testsuites>',
        f'<testsuites>{PASSED}<testsuite name="B"><error message="setup"/></testsuite></testsuites>',
    ],
)
def test_evidence_that_no_summary_covers(tmp_path: Path, run: Run, report: str) -> None:
    status, output = run(SCRIPT, project(tmp_path, report))
    assert (status, output["verdict"]) == (1, "INCOMPLETE")


@pytest.mark.parametrize(
    ("case", "verdict"),
    [
        ('<testcase name="a" status="run"/>', "PASSED"),
        ('<testcase name="a" status="disabled"/>', "ALL_SKIPPED"),
        ('<testcase name="a" status="notrun" result="suppressed"/>', "ALL_SKIPPED"),
        ('<testcase name="a" status="fail"/>', "FAILED"),
    ],
)
def test_status_attribute(tmp_path: Path, run: Run, case: str, verdict: str) -> None:
    _, output = run(SCRIPT, project(tmp_path, f'<testsuite tests="1">{case}</testsuite>'))
    assert output["verdict"] == verdict


def test_real_ctest_report(tmp_path: Path, run: Run) -> None:
    report = (FIXTURES / "ctest.xml").read_text(encoding="utf-8")
    _, output = run(SCRIPT, project(tmp_path, report))
    assert (output["verdict"], output["passed"], output["failed"], output["skipped"]) == (
        "FAILED",
        1,
        1,
        3,
    )


def test_unsearched_directories(tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    root = project(tmp_path / "root", PASSED)
    hidden = root / "core/build/test-results"
    hidden.mkdir(parents=True)
    scan = os.scandir

    def guarded(path: Path) -> Any:  # noqa: ANN401 -- os.scandir has no public iterator type
        if Path(path) == hidden:
            raise PermissionError
        return scan(path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", guarded)
        status, output = run(SCRIPT, root, "--require-pass")
        assert (status, output["verdict"]) == (1, "INCOMPLETE")
        assert output["errors"] == [
            {"kind": "unreadable-directory", "path": "core/build/test-results"}
        ]
        status, output = run(SCRIPT, root, "--require-pass", "--module", ":app")
        assert (status, output["verdict"]) == (0, "PASSED")
    (tmp_path / "elsewhere").mkdir()
    (root / "linked").symlink_to(tmp_path / "elsewhere")
    status, output = run(SCRIPT, root, "--require-pass")
    assert (status, output["verdict"]) == (1, "INCOMPLETE")
    assert output["errors"] == [{"kind": "unsearched-link", "path": "linked"}]


def test_published_command(tmp_path: Path, run_published: Run) -> None:
    root = project(tmp_path / "projet é; x", FAILED)
    status, output = run_published(SCRIPT, root, "--require-pass")
    assert (status, output["verdict"]) == (1, "FAILED")
