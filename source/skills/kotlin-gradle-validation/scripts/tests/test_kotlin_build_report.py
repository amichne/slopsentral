"""Fixtures: Gradle 8.14.3 with the Kotlin JVM plugin version that each file name states.

`first`: first build. `edit`: rebuild after an ABI edit in `:lib`. `unchanged`: identical rerun.
`disabled`: `kotlin.incremental=false`. `failed`: compile error after a source edit. Trimmed:
absolute paths replaced, and compiler arguments, file moves, size metrics, and GC metrics removed.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures/kotlin-build"
SCRIPT = "kotlin_build_report"
STAMP = "2026-12-22-00-03-16-0"

type Run = Callable[..., tuple[int | str | None, dict[str, object]]]


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def add_report(root: Path, content: str, name: str = f"sample-build-{STAMP}.txt") -> Path:
    path = root / "build/reports/kotlin-build" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(content, encoding="utf-8")
    return path


def results(output: dict[str, object]) -> set[tuple[str, str, str | None]]:
    compilations: Any = output["compilations"]
    return {(item["task"], item["result"], item["reason"]) for item in compilations}


LIB = ":lib:compileKotlin"
APP = ":app:compileKotlin"
APP_TEST = ":app:compileTestKotlin"
UNKNOWN = "UNKNOWN_CHANGES_IN_GRADLE_INPUTS"
DISABLED = "Incremental compilation is not enabled"
NOTHING: set[tuple[str, str, str | None]] = set()


def incremental(*tasks: str) -> set[tuple[str, str, str | None]]:
    return {(task, "INCREMENTAL", None) for task in tasks}


def non_incremental(reason: str | None, *tasks: str) -> set[tuple[str, str, str | None]]:
    return {(task, "NON_INCREMENTAL", reason) for task in tasks}


@pytest.mark.parametrize(
    ("name", "verdict", "expected"),
    [
        ("2.2.20-edit.txt", "INCREMENTAL", incremental(LIB, APP)),
        ("2.2.20-edit.json", "INCREMENTAL", incremental(LIB, APP)),
        ("1.9.25-edit.json", "INCREMENTAL", incremental(LIB)),
        ("2.2.20-first.txt", "NON_INCREMENTAL", non_incremental(UNKNOWN, LIB, APP, APP_TEST)),
        ("2.2.20-first.json", "NON_INCREMENTAL", non_incremental(UNKNOWN, LIB, APP, APP_TEST)),
        ("2.2.20-disabled.txt", "NON_INCREMENTAL", non_incremental(DISABLED, LIB, APP)),
        ("2.2.20-disabled.json", "NON_INCREMENTAL", non_incremental("IC_IS_NOT_ENABLED", LIB, APP)),
        ("2.5.0-disabled.txt", "NON_INCREMENTAL", non_incremental(None, LIB, APP)),
        ("2.5.0-disabled.json", "NON_INCREMENTAL", non_incremental(None, LIB, APP)),
        ("2.2.20-unchanged.txt", "NO_COMPILATION", NOTHING),
        ("2.2.20-unchanged.json", "NO_COMPILATION", NOTHING),
        # The compiler still logs "Incremental compilation completed" after a compile error.
        ("2.2.20-failed.txt", "BUILD_FAILED", incremental(LIB)),
        ("2.2.20-failed.json", "BUILD_FAILED", incremental(LIB)),
    ],
)
def test_real_reports(
    tmp_path: Path, run: Run, name: str, verdict: str, expected: set[tuple[str, str, str | None]]
) -> None:
    status, output = run(SCRIPT, tmp_path, "--report", FIXTURES / name)
    favorable = verdict == "INCREMENTAL"
    assert (status, output["ok"], output["verdict"]) == (int(not favorable), favorable, verdict)
    assert results(output) == expected


def test_retained_fields(tmp_path: Path, run: Run) -> None:
    _ = add_report(tmp_path, fixture("2.2.20-first.txt"))
    _, output = run(SCRIPT, tmp_path)
    assert output["reports_found"] == 1
    assert output["report"] == f"build/reports/kotlin-build/sample-build-{STAMP}.txt"
    assert output["non_incremental_modules"] == [":app", ":lib"]
    assert output["non_incremental_reasons"] == {UNKNOWN: 3}
    assert output["not_compiled"] == [":lib:compileTestKotlin"]
    compilations: Any = output["compilations"]
    assert compilations[0] == {
        "module": ":lib",
        "task": LIB,
        "result": "NON_INCREMENTAL",
        "reason": UNKNOWN,
        "duration_ms": 4390,
    }


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # The log lost its closing line, as in a truncated or future report.
        ("  Incremental compilation completed\n", ""),
        # The time table lists a task whose section is missing.
        ("Task ':app:compileKotlin' finished", "Task ':app:other' finished"),
        # Neither the time table nor Kotlin's own "No Kotlin task was run" is present.
        ("Total time for Kotlin tasks: ", "Elapsed: "),
    ],
)
def test_unrecognized_text(tmp_path: Path, run: Run, old: str, new: str) -> None:
    content = fixture("2.2.20-edit.txt")
    assert old in content
    _ = add_report(tmp_path, content.replace(old, new))
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"], output["ok"]) == (2, "UNRECOGNIZED", False)


def test_fallback_after_an_incremental_attempt(tmp_path: Path, run: Run) -> None:
    done = "  Incremental compilation completed\n"
    fallback = "  Non-incremental compilation will be performed: INCREMENTAL_COMPILATION_FAILED\n"
    _ = add_report(tmp_path, fixture("2.2.20-edit.txt").replace(done, fallback + done, 1))
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"]) == (1, "NON_INCREMENTAL")
    assert output["non_incremental_reasons"] == {"INCREMENTAL_COMPILATION_FAILED": 1}


@pytest.mark.parametrize(
    ("content", "verdict"),
    [
        ('{"failureMessages": []', "UNREADABLE_REPORT"),
        ("{}", "UNRECOGNIZED"),
        ("[]", "UNRECOGNIZED"),
        (
            json.dumps({"failureMessages": [], "buildOperationRecord": [{"path": LIB}]}),
            "UNRECOGNIZED",
        ),
    ],
)
def test_unusable_json(tmp_path: Path, run: Run, content: str, verdict: str) -> None:
    report = add_report(tmp_path, content, f"sample-build-{STAMP}.json")
    status, output = run(SCRIPT, tmp_path, "--report", report)
    assert (status, output["verdict"]) == (2, verdict)


def test_missing_evidence(tmp_path: Path, run: Run) -> None:
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"], output["reports_found"]) == (2, "NO_REPORTS", 0)
    status, output = run(SCRIPT, tmp_path, "--report", tmp_path / "absent.txt")
    assert (status, output["verdict"]) == (2, "UNREADABLE_REPORT")
    invalid: list[tuple[str | Path, ...]] = [(), (tmp_path / "absent",), (tmp_path, "--unknown")]
    for arguments in invalid:
        status, output = run(SCRIPT, *arguments)
        assert (status, output["verdict"]) == (2, "INVALID_ARGUMENTS")


def test_only_the_newest_build_is_judged(tmp_path: Path, run: Run) -> None:
    _ = add_report(tmp_path, fixture("2.2.20-edit.txt"), "a-build-2026-12-22-00-03-23-0.txt")
    _ = add_report(tmp_path, fixture("2.2.20-first.txt"), "b-build-2026-12-22-00-03-16-0.txt")
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"], output["reports_found"]) == (0, "INCREMENTAL", 2)
    _ = add_report(tmp_path, fixture("2.2.20-first.txt"), "b-build-2026-12-22-00-03-23-10.txt")
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"], output["reports_found"]) == (1, "NON_INCREMENTAL", 3)


def test_configured_json_directory_wins_for_the_same_build(tmp_path: Path, run: Run) -> None:
    _ = (tmp_path / "gradle.properties").write_text(
        "kotlin.build.report.output=file,json\nkotlin.build.report.json.directory = reports/json\n"
    )
    _ = add_report(tmp_path, fixture("2.2.20-edit.txt"))
    chosen = tmp_path / f"reports/json/sample-build-{STAMP}.json"
    chosen.parent.mkdir(parents=True)
    _ = chosen.write_text(fixture("2.2.20-edit.json"))
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["report"]) == (0, f"reports/json/{chosen.name}")


def test_cut_task_section(tmp_path: Path, run: Run) -> None:
    whole = fixture("2.2.20-first.txt").replace(
        "  Non-incremental compilation will be performed: " + UNKNOWN,
        "  Incremental compilation completed",
    )
    end = whole.rindex("Build attributes:\n")
    report = add_report(tmp_path, whole[:end])
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"]) == (2, "UNRECOGNIZED")
    # With the blank line that Kotlin writes after a section, the same section is complete.
    _ = report.write_text(whole[: whole.index("\n\n", end) + 2])
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"]) == (1, "NON_INCREMENTAL")


def test_repeated_evidence(tmp_path: Path, run: Run) -> None:
    text = fixture("2.2.20-edit.txt")
    record = json.loads(fixture("2.2.20-edit.json"))
    record["buildOperationRecord"] *= 2
    repeats = {
        "a.txt": text + text[text.index("Task ':lib:compileKotlin'") :],
        "key.json": '{"failureMessages": ["x"],' + fixture("2.2.20-edit.json").lstrip()[1:],
        "record.json": json.dumps(record),
    }
    for name, content in repeats.items():
        report = add_report(tmp_path, content, name)
        status, output = run(SCRIPT, tmp_path, "--report", report)
        assert (status, output["verdict"]) == (2, "UNRECOGNIZED")


@pytest.mark.parametrize("file", ["gradle.properties", "local.properties"])
@pytest.mark.parametrize(
    "line", ["{} = kr", "{}: kr", "{} kr", " {}=\\\n   kr", "{}=k\\u0072", "{}=old\n{}=kr"]
)
def test_property_syntax(tmp_path: Path, run: Run, file: str, line: str) -> None:
    key = "kotlin.build.report.file.output_dir"
    _ = (tmp_path / file).write_text("# " + key + "=other\n" + line.replace("{}", key) + "\n")
    _ = add_report(tmp_path, fixture("2.2.20-edit.txt"), "a-build-2026-12-21-00-00-00-0.txt")
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"]) == (2, "INCOMPLETE")
    assert output["errors"] == [{"kind": "missing-directory", "path": "kr"}]
    newest = tmp_path / "kr/a-build-2026-12-22-00-00-00-0.txt"
    newest.parent.mkdir()
    _ = newest.write_text(fixture("2.2.20-first.txt"))
    status, output = run(SCRIPT, tmp_path)
    assert (status, output["verdict"]) == (1, "NON_INCREMENTAL")


def test_linked_project(tmp_path: Path, run: Run) -> None:
    root, other = tmp_path / "root", tmp_path / "other"
    report = add_report(root, fixture("2.2.20-edit.txt"))
    other.mkdir()
    (root / "included").symlink_to(other)
    status, output = run(SCRIPT, root)
    assert (status, output["verdict"]) == (2, "INCOMPLETE")
    assert output["errors"] == [{"kind": "unsearched-link", "path": "included"}]
    status, output = run(SCRIPT, root, "--report", report)
    assert (status, output["verdict"]) == (0, "INCREMENTAL")


def test_published_command(tmp_path: Path, run_published: Run) -> None:
    root = tmp_path / "projet é; x"
    _ = add_report(root, fixture("2.2.20-edit.txt"))
    status, output = run_published(SCRIPT, root)
    assert (status, output["verdict"]) == (0, "INCREMENTAL")
