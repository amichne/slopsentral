"""Fixtures: JaCoCo XML from Gradle 8.14.3 with its default JaCoCo version.

`core` covers 2 of 11 lines, `app` covers 2 of 2, `nodebug` was compiled with `-g:none`, and
`empty` has no classes. `kotlin` is from Kotlin 2.2.20 and has two coroutine classes that Kotlin
copied from inline Flow operators; its methods and source files were removed. Session identifiers
were replaced.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures/jacoco"
SCRIPT = "jacoco_report"

type Run = Callable[..., tuple[int | str | None, dict[str, object]]]


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.xml").read_text(encoding="utf-8")


def add_report(root: Path, module: str, content: str, task: str = "test") -> Path:
    path = root / module / "build/reports/jacoco" / task / "jacocoTestReport.xml"
    path.parent.mkdir(parents=True)
    _ = path.write_text(content, encoding="utf-8")
    return path


def project(root: Path, *modules: str) -> Path:
    for module in modules:
        _ = add_report(root, module, fixture(module))
    return root


def test_aggregate_without_a_threshold(tmp_path: Path, run: Run) -> None:
    status, output = run(SCRIPT, project(tmp_path, "core", "app", "empty"))
    assert (status, output["ok"], output["verdict"]) == (0, True, "COVERAGE_REPORTED")
    assert output["aggregate"] == {
        "line_percent": 30.8,
        "branch_percent": 14.3,
        "class_percent": 100.0,
        "method_percent": 60.0,
        "covered_lines": 4,
        "missed_lines": 9,
        "total_lines": 13,
    }
    assert output["lowest_coverage_classes"] == [
        {
            "class": "sample.Sign",
            "module": ":core",
            "line_percent": 18.2,
            "lines_missed": 9,
            "lines_total": 11,
        }
    ]
    assert "meets_threshold" not in output


@pytest.mark.parametrize(
    ("threshold", "code", "verdict"),
    [
        ("18.18", 0, "THRESHOLD_MET"),
        # 2 of 11 lines is 18.18 percent, which the output rounds up to 18.2.
        ("18.2", 1, "BELOW_THRESHOLD"),
        ("100", 1, "BELOW_THRESHOLD"),
        ("0", 0, "THRESHOLD_MET"),
    ],
)
def test_threshold(tmp_path: Path, run: Run, threshold: str, code: int, verdict: str) -> None:
    status, output = run(SCRIPT, project(tmp_path, "core"), "--threshold", threshold)
    assert (status, output["ok"], output["verdict"]) == (code, code == 0, verdict)
    assert output["meets_threshold"] is (code == 0)
    assert output["threshold"] == float(threshold)


@pytest.mark.parametrize("threshold", ["90%", "nan", "-1", "100.1", "high"])
def test_invalid_threshold(tmp_path: Path, run: Run, threshold: str) -> None:
    status, output = run(SCRIPT, project(tmp_path, "app"), f"--threshold={threshold}")
    assert (status, output["ok"], output["verdict"]) == (2, False, "INVALID_ARGUMENTS")


def test_other_invalid_arguments(tmp_path: Path, run: Run) -> None:
    invalid: list[tuple[str | Path, ...]] = [(), (tmp_path / "absent",), (tmp_path, "--unknown")]
    for arguments in invalid:
        status, output = run(SCRIPT, *arguments)
        assert (status, output["verdict"]) == (2, "INVALID_ARGUMENTS")


def test_missing_reports(tmp_path: Path, run: Run) -> None:
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["ok"], output["verdict"]) == (2, False, "NO_REPORTS")
    status, output = run(SCRIPT, project(tmp_path, "app"), "--module", ":core")
    assert (status, output["verdict"]) == (2, "NO_REPORTS")


def test_no_lines_to_judge(tmp_path: Path, run: Run) -> None:
    status, output = run(SCRIPT, project(tmp_path, "empty"), "--threshold", "0")
    assert (status, output["verdict"]) == (2, "NO_LINE_DATA")


@pytest.mark.parametrize(
    ("content", "kind"),
    [
        (fixture("core")[:900], "malformed-xml"),
        ("<other/>", "unsupported-root"),
        (fixture("core").replace('missed="9"', 'missed="many"'), "invalid-data"),
        # The report total no longer equals the sum of its packages.
        (
            '<counter type="LINE" missed="0" covered="2"/>'.join(
                fixture("core").rsplit('<counter type="LINE" missed="9" covered="2"/>', 1)
            ),
            "invalid-data",
        ),
    ],
)
def test_one_unusable_module(tmp_path: Path, run: Run, content: str, kind: str) -> None:
    _ = add_report(project(tmp_path, "app"), "core", content)
    status, output = run(SCRIPT, tmp_path, "--threshold", "80")
    assert (status, output["ok"], output["verdict"]) == (2, False, "INCOMPLETE")
    path = "core/build/reports/jacoco/test/jacocoTestReport.xml"
    assert output["errors"] == [{"kind": kind, "path": path}]
    assert "aggregate" not in output
    status, output = run(SCRIPT, tmp_path, "--threshold", "80", "--module", ":app")
    assert (status, output["verdict"]) == (0, "THRESHOLD_MET")


def test_overlapping_reports(tmp_path: Path, run: Run) -> None:
    unit = add_report(tmp_path, "core", fixture("core"))
    _ = add_report(tmp_path, "core", fixture("core"), "integrationTest")
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"]) == (2, "OVERLAPPING_REPORTS")
    assert output["overlapping_classes"] == ["sample.Sign"]
    status, output = run(SCRIPT, tmp_path, "--report", unit)
    assert (status, output["verdict"]) == (0, "COVERAGE_REPORTED")


def test_namesakes_do_not_overlap(tmp_path: Path, run: Run) -> None:
    namesake = fixture("app").replace("sample/App", "sample/Sign")
    _ = add_report(project(tmp_path, "core"), "app", namesake)
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"]) == (0, "COVERAGE_REPORTED")


def test_two_generations_of_one_class(tmp_path: Path, run: Run) -> None:
    older = fixture("app").replace("sample/App", "sample/Sign")
    _ = add_report(tmp_path, "core", fixture("core"))
    _ = add_report(tmp_path, "core", older, "old")
    status, output = run(SCRIPT, tmp_path, "--threshold", "10")
    assert (status, output["verdict"]) == (2, "OVERLAPPING_REPORTS")


def test_real_kotlin_classes_without_lines(tmp_path: Path, run: Run) -> None:
    status, output = run(SCRIPT, project(tmp_path, "kotlin"))
    assert (status, output["verdict"]) == (0, "COVERAGE_REPORTED")
    copies = [f"k.Facade__KKt$su$$inlined${name}$1$2$1" for name in ("filter", "map")]
    assert output["classes_without_lines"] == copies


def test_module_without_debug_information(tmp_path: Path, run: Run) -> None:
    status, output = run(SCRIPT, project(tmp_path, "app", "nodebug"), "--threshold", "80")
    assert (status, output["verdict"]) == (2, "INCOMPLETE")
    path = "nodebug/build/reports/jacoco/test/jacocoTestReport.xml"
    assert output["errors"] == [
        {"kind": "missing-line-counter", "path": path, "classes": ["sample.Nodebug"]}
    ]


def test_one_class_without_lines(tmp_path: Path, run: Run) -> None:
    content = fixture("kotlin").replace("$$inlined$map$1$2$1", "$Hidden")
    _ = add_report(tmp_path, "kotlin", content)
    status, output = run(SCRIPT, tmp_path)
    path = "kotlin/build/reports/jacoco/test/jacocoTestReport.xml"
    assert (status, output["verdict"]) == (2, "INCOMPLETE")
    assert output["errors"] == [
        {"kind": "missing-line-counter", "path": path, "classes": ["k.Facade__KKt$su$Hidden"]}
    ]


def test_repeated_counter(tmp_path: Path, run: Run) -> None:
    line = '<counter type="LINE" missed="9" covered="2"/>'
    content = fixture("core").replace(line, '<counter type="LINE" missed="0" covered="9"/>' + line)
    _ = add_report(tmp_path, "core", content)
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"]) == (2, "INCOMPLETE")


def test_linked_module(tmp_path: Path, run: Run) -> None:
    root = project(tmp_path / "root", "app")
    _ = project(tmp_path / "elsewhere", "core")
    (root / "core").symlink_to(tmp_path / "elsewhere/core")
    selections: list[tuple[str, ...]] = [(), ("--module", ":core")]
    for module in selections:
        status, output = run(SCRIPT, root, *module)
        path = "core/build" if module else "core"
        assert (status, output["verdict"]) == (2, "INCOMPLETE")
        assert output["errors"] == [{"kind": "unsearched-link", "path": path}]
    status, output = run(SCRIPT, root, "--module", ":app")
    assert (status, output["verdict"]) == (0, "COVERAGE_REPORTED")


def test_published_command(tmp_path: Path, run_published: Run) -> None:
    root = project(tmp_path / "projet é; x", "core")
    status, output = run_published(SCRIPT, root, "--threshold", "80")
    assert (status, output["verdict"]) == (1, "BELOW_THRESHOLD")
