"""Decisions run in process with real files and the installed Git; one test starts the CLI."""

import importlib.util
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "finding_baseline.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("finding_baseline", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script: ModuleType = load_script()

type Evidence = dict[str, object]
type Capture = pytest.CaptureFixture[str]


def run(capsys: Capture, *arguments: str | Path) -> tuple[int, Evidence]:
    code = script.main([str(argument) for argument in arguments])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    evidence = cast("Evidence", json.loads(lines[0]))
    assert evidence["schema_version"] == 1
    return code, evidence


def report(directory: Path, findings: Sequence[object], **changes: object) -> Path:
    path = directory / "report.json"
    document: Evidence = {
        "schema_version": 1,
        "files": 3,
        "unparsed": [],
        "findings": findings,
        **changes,
    }
    _ = path.write_text(json.dumps(document), encoding="utf-8")
    return path


def finding(path: str, line: int, rule: str = "raw-json") -> dict[str, object]:
    return {"path": path, "line": line, "rule": rule}


def baseline(directory: Path, *rows: str) -> Path:
    path = directory / "baseline.tsv"
    _ = path.write_text("".join(f"{row}\n" for row in ("# note", "", *rows)), encoding="utf-8")
    return path


def git(repository: Path, *arguments: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid")
    _ = subprocess.run(
        ["git", *identity, "-c", "commit.gpgsign=false", *arguments],
        cwd=repository,
        check=True,
        capture_output=True,
    )


def commit(repository: Path) -> None:
    git(repository, "add", "--all")
    git(repository, "commit", "--quiet", "--no-verify", "--allow-empty", "--message", "change")


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "répo with space"
    (root / "config").mkdir(parents=True)
    git(root, "init", "--quiet", "--initial-branch=main")
    commit(root)
    return root


def test_exact_counts_hold(tmp_path: Path, capsys: Capture) -> None:
    rows = baseline(tmp_path, "src/a.ts\traw-json\t2", "src/b.ts\tcast\t1")
    found = [finding("src/a.ts", 9), finding("src/b.ts", 1, "cast"), finding("src/a.ts", 4)]
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", report(tmp_path, found))
    assert (code, evidence["type"]) == (0, "HELD")
    assert evidence["totals"] == {"cast": 1, "raw-json": 2}
    assert evidence["base"] is None


def test_no_findings_and_no_rows_hold(tmp_path: Path, capsys: Capture) -> None:
    arguments = ("--baseline", baseline(tmp_path), "--report", report(tmp_path, []))
    assert run(capsys, "check", *arguments)[0] == 0


def test_more_findings_name_every_line(tmp_path: Path, capsys: Capture) -> None:
    rows = baseline(tmp_path, "a.ts\traw-json\t1")
    found = [finding("a.ts", 7), finding("a.ts", 3), finding("new.ts", 1)]
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", report(tmp_path, found))
    assert (code, evidence["type"]) == (1, "VIOLATIONS")
    assert evidence["added"] == [
        {"path": "a.ts", "rule": "raw-json", "allowed": 1, "lines": [3, 7]},
        {"path": "new.ts", "rule": "raw-json", "allowed": 0, "lines": [1]},
    ]


def test_fewer_findings_give_the_replacement_row(tmp_path: Path, capsys: Capture) -> None:
    rows = baseline(tmp_path, "a.ts\traw-json\t2", "gone.ts\traw-json\t1")
    path = report(tmp_path, [finding("a.ts", 3)])
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", path)
    assert (code, evidence["added"]) == (1, [])
    stale = cast("list[dict[str, object]]", evidence["stale"])
    assert [item["row"] for item in stale] == ["a.ts\traw-json\t1", ""]


def test_a_repair_does_not_pay_for_another_file(tmp_path: Path, capsys: Capture) -> None:
    rows = baseline(tmp_path, "a.ts\traw-json\t1")
    path = report(tmp_path, [finding("b.ts", 1)])
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", path)
    assert code == 1
    assert evidence["added"]
    assert evidence["stale"]


@pytest.mark.parametrize(
    "changes",
    [
        {"files": 0},
        {"files": None},
        {"files": True},
        {"unparsed": [{"path": "a.ts", "line": 1}]},
        {"unparsed": None},
        {"base": "0123abc"},
    ],
)
def test_an_incomplete_scan_is_never_held(
    changes: dict[str, object], tmp_path: Path, capsys: Capture
) -> None:
    path = report(tmp_path, [], **changes)
    rows = baseline(tmp_path)
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", path)
    assert (code, evidence["type"]) == (2, "INCOMPLETE_REPORT")


@pytest.mark.parametrize(
    "entry",
    [
        "a.ts",
        finding("/home/a.ts", 1),
        finding("../a.ts", 1),
        finding("./a.ts", 1),
        finding("src\\a.ts", 1),
        finding("a\tb.ts", 1),
        finding("a.ts", 0),
        {"path": "a.ts", "line": 1, "rule": None},
        finding("a.ts", 1) | {"kind": "SUPPRESSION_UNUSED"},
    ],
)
def test_an_unusable_finding_is_refused(entry: object, tmp_path: Path, capsys: Capture) -> None:
    path = report(tmp_path, [entry])
    code, evidence = run(capsys, "adopt", "--baseline", tmp_path / "new.tsv", "--report", path)
    assert (code, evidence["type"]) == (2, "INVALID_REPORT")
    assert not (tmp_path / "new.tsv").exists()


@pytest.mark.parametrize("text", ["", "[]", '{"schema_version": 2}', "{"])
def test_a_report_of_another_shape_is_refused(text: str, tmp_path: Path, capsys: Capture) -> None:
    path = tmp_path / "report.json"
    _ = path.write_text(text, encoding="utf-8")
    code, evidence = run(capsys, "check", "--baseline", baseline(tmp_path), "--report", path)
    assert (code, evidence["type"]) == (2, "INVALID_REPORT")


@pytest.mark.parametrize(
    "row",
    ["a.ts raw 1", "a.ts\traw\t0", "a.ts\traw\t01", "a.ts\traw\t-1", "/a.ts\traw\t1", "a.ts\t\t1"],
)
def test_a_malformed_row_is_refused(row: str, tmp_path: Path, capsys: Capture) -> None:
    rows = baseline(tmp_path, row)
    code, evidence = run(
        capsys, "check", "--baseline", rows, "--report", report(tmp_path, [finding("a.ts", 1)])
    )
    assert (code, evidence["type"]) == (2, "INVALID_BASELINE")
    assert "baseline.tsv:3:" in str(evidence["detail"])


def test_a_repeated_row_is_refused(tmp_path: Path, capsys: Capture) -> None:
    rows = baseline(tmp_path, "a.ts\traw\t1", "a.ts\traw\t2")
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", report(tmp_path, []))
    assert (code, evidence["type"]) == (2, "INVALID_BASELINE")


@pytest.mark.parametrize(
    "rows",
    [("raw\t1",), ("raw\t00",), ("\t0",), ("raw\t0", "raw\t0"), ("raw\t0", "a.ts\traw\t1")],
)
def test_a_malformed_zero_row_is_refused(
    rows: tuple[str, ...], tmp_path: Path, capsys: Capture
) -> None:
    path = report(tmp_path, [])
    code, evidence = run(capsys, "check", "--baseline", baseline(tmp_path, *rows), "--report", path)
    assert (code, evidence["type"]) == (2, "INVALID_BASELINE")


def test_adoption_round_trips_and_never_replaces(tmp_path: Path, capsys: Capture) -> None:
    path = report(tmp_path, [finding("b.ts", 1), finding("a.ts", 2), finding("a.ts", 5)])
    arguments = ("--baseline", tmp_path / "new.tsv", "--report", path)
    assert run(capsys, "adopt", *arguments)[0] == 0
    text = (tmp_path / "new.tsv").read_text(encoding="utf-8")
    assert text == "# path\trule\tcount\na.ts\traw-json\t2\nb.ts\traw-json\t1\n"
    assert run(capsys, "check", *arguments)[1]["type"] == "HELD"
    assert run(capsys, "adopt", *arguments)[1]["type"] == "BASELINE_EXISTS"


@pytest.mark.parametrize("name", ["#legacy.kt", "# a b.kt", "#/a.kt", "a#.kt"])
def test_a_path_with_a_hash_round_trips(name: str, tmp_path: Path, capsys: Capture) -> None:
    path = report(tmp_path, [finding(name, 1)])
    arguments = ("--baseline", tmp_path / "new.tsv", "--report", path)
    assert run(capsys, "adopt", *arguments)[0] == 0
    code, evidence = run(capsys, "check", *arguments)
    assert (code, evidence["totals"]) == (0, {"raw-json": 1})


def test_a_raised_row_fails_although_the_report_matches(repository: Path, capsys: Capture) -> None:
    rows = baseline(repository / "config", "a.ts\traw-json\t1")
    commit(repository)
    git(repository, "switch", "--quiet", "--create", "change")
    rows = baseline(repository / "config", "a.ts\traw-json\t1", "b.ts\traw-json\t1")
    path = report(repository, [finding("a.ts", 1), finding("b.ts", 1)])
    arguments = ("check", "--baseline", rows, "--report", path)
    assert run(capsys, *arguments)[0] == 0
    code, evidence = run(capsys, *arguments, "--since", "main")
    assert code == 1
    assert evidence["raised"] == [{"rule": "raw-json", "before": 1, "after": 2}]


def test_a_rule_at_zero_cannot_be_adopted_again(repository: Path, capsys: Capture) -> None:
    _ = baseline(repository / "config", "raw-json\t0")
    commit(repository)
    rows = baseline(repository / "config", "a.ts\traw-json\t1")
    path = report(repository, [finding("a.ts", 1)])
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", path, "--since", "main")
    assert (code, evidence["adopted_rules"]) == (1, [])
    assert evidence["raised"] == [{"rule": "raw-json", "before": 0, "after": 1}]


@pytest.mark.parametrize("row", ["a.ts\traw-json\t1", "raw-json\t0"])
def test_a_rule_cannot_leave_the_baseline(row: str, repository: Path, capsys: Capture) -> None:
    _ = baseline(repository / "config", row)
    commit(repository)
    path = report(repository, [])
    arguments = ("check", "--baseline", repository / "config/baseline.tsv", "--report", path)
    _ = baseline(repository / "config")
    code, evidence = run(capsys, *arguments, "--since", "main")
    assert (code, evidence["dropped"]) == (1, [{"rule": "raw-json", "row": "raw-json\t0"}])
    _ = baseline(repository / "config", "raw-json\t0")
    assert run(capsys, *arguments, "--since", "main")[0] == 0


def test_the_last_repair_keeps_the_rule_at_zero(tmp_path: Path, capsys: Capture) -> None:
    rows = baseline(tmp_path, "a.ts\traw-json\t2", "b.ts\traw-json\t1", "b.ts\tcast\t1")
    path = report(tmp_path, [finding("c.ts", 1, "cast")])
    evidence = run(capsys, "check", "--baseline", rows, "--report", path)[1]
    stale = cast("list[dict[str, object]]", evidence["stale"])
    assert [item["row"] for item in stale] == ["raw-json\t0", "", ""]
    rows = baseline(tmp_path, "raw-json\t0", "c.ts\tcast\t1")
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", path)
    assert (code, evidence["totals"]) == (0, {"cast": 1, "raw-json": 0})


def test_a_moved_file_keeps_its_rows(repository: Path, capsys: Capture) -> None:
    _ = baseline(repository / "config", "a.ts\traw-json\t2")
    commit(repository)
    rows = baseline(repository / "config", "x/a.ts\traw-json\t1", "x/b.ts\traw-json\t1")
    path = report(repository, [finding("x/a.ts", 1), finding("x/b.ts", 1)])
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", path, "--since", "main")
    assert (code, evidence["adopted_rules"]) == (0, [])


def test_a_first_baseline_reports_the_adopted_rules(repository: Path, capsys: Capture) -> None:
    rows = baseline(repository / "config", "a.ts\traw-json\t1")
    path = report(repository, [finding("a.ts", 1)])
    code, evidence = run(capsys, "check", "--baseline", rows, "--report", path, "--since", "HEAD")
    assert (code, evidence["adopted_rules"]) == (0, ["raw-json"])
    assert evidence["base"]


def test_missing_history_is_not_held(repository: Path, capsys: Capture) -> None:
    rows = baseline(repository / "config")
    arguments = ("--baseline", rows, "--report", report(repository, []), "--since", "absent")
    code, evidence = run(capsys, "check", *arguments)
    assert (code, evidence["type"]) == (2, "GIT_FAILED")


def test_named_failures_for_inputs(tmp_path: Path, capsys: Capture) -> None:
    path = report(tmp_path, [])
    absent = run(capsys, "check", "--baseline", tmp_path / "absent", "--report", path)
    assert (absent[0], absent[1]["type"]) == (2, "UNREADABLE_INPUT")
    closed = run(capsys, "adopt", "--baseline", tmp_path / "absent/b.tsv", "--report", path)
    assert (closed[0], closed[1]["type"]) == (2, "UNWRITABLE_BASELINE")
    assert run(capsys, "check")[1]["type"] == "INVALID_ARGUMENTS"


def test_command_runs_from_another_directory(tmp_path: Path) -> None:
    path = report(tmp_path, [finding("a $(b) ü.ts", 1)])
    rows = baseline(tmp_path, "a $(b) ü.ts\traw-json\t1")
    command = ["uv", "run", "--quiet", "--locked", "--script", str(SCRIPT), "check"]
    result = subprocess.run(
        [*command, "--baseline", rows.name, "--report", path.name],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode, json.loads(result.stdout)["type"]) == (0, "HELD")
