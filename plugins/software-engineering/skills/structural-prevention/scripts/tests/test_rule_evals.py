from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

import pytest

if TYPE_CHECKING:
    from types import ModuleType

SCRIPTS = Path(__file__).resolve().parents[1]
PROJECTS = SCRIPTS.parent / "assets/rule-evals"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


build_rules: ModuleType = load("build_rules")
rule_evals: ModuleType = load("rule_evals")

# A check for the tests: it needs one source file, and it fails on the word BAD.
CHECKER = """
import pathlib
sources = sorted(pathlib.Path("src").rglob("*.txt"))
if not sources:
    raise SystemExit("NO_INPUT")
bad = [f"{path}: {line}" for path in sources for line in path.read_text().splitlines() if "BAD" in line]
print(f"read {len(sources)}", *bad, sep="\\n")
raise SystemExit(1 if bad else 0)
"""
EMPTY = {
    "name": "empty",
    "rule": "check-can-fail",
    "reason": "NO_INPUT",
    "edits": [{"delete": "src/**/*.txt"}],
}
CLOCK = {
    "name": "clock",
    "rule": "effects-at-edges",
    "reason": "BAD clock",
    "edits": [{"write": "src/clock.txt", "from": "plant/clock.txt"}],
}
RENAME = {
    "name": "rename",
    "rule": "one-author",
    "reason": "BAD name",
    "edits": [{"replace": "src/good.txt", "old": "legal", "new": "BAD name"}],
}
COVERED = {"check-can-fail", "declared-inputs", "effects-at-edges", "one-author"}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for directory in ("src", "evals/plant"):
        (tmp_path / directory).mkdir(parents=True)
    _ = (tmp_path / "check.py").write_text(CHECKER)
    _ = (tmp_path / "src/good.txt").write_text("legal\n")
    _ = (tmp_path / "evals/plant/clock.txt").write_text("BAD clock\n")
    return tmp_path


class Gap(TypedDict):
    rule: str
    case: str
    shortfall: str
    detail: str


class Report(TypedDict, total=False):
    outcome: str
    detail: str
    proved: dict[str, list[str]]
    gaps: list[Gap]


def waived(*covered: str) -> dict[str, str]:
    return {
        rule.value: "not in this test"
        for rule in rule_evals.Rule
        if rule not in COVERED | set(covered)
    }


def run(project: Path, capsys: pytest.CaptureFixture[str], **changes: object) -> tuple[int, Report]:
    document: dict[str, object] = {
        "schema_version": 1,
        "inputs": ["src", "check.py"],
        "command": [sys.executable, "check.py"],
        "cases": [EMPTY, CLOCK, RENAME],
        "not_applicable": waived(),
        **changes,
    }
    _ = (project / "evals/evals.json").write_text(json.dumps(document))
    status = rule_evals.main(["run", "--root", str(project), "--evals", str(project / "evals")])
    report: Report = json.loads(capsys.readouterr().out)
    return status, report


def replaced(project: Path, old: str, new: str) -> None:
    source = (project / "check.py").read_text()
    assert old in source
    _ = (project / "check.py").write_text(source.replace(old, new))


def test_each_rejected_change_is_proved(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = {path: path.read_bytes() for path in project.rglob("*") if path.is_file()}
    status, report = run(project, capsys)
    assert (status, report["outcome"], report["gaps"]) == (0, "PROVED", [])
    assert report["proved"] == {
        "check-can-fail": ["empty"],
        "declared-inputs": ["the same report from two directories"],
        "effects-at-edges": ["clock"],
        "one-author": ["rename"],
    }
    assert {path: path.read_bytes() for path in before} == before


def test_a_check_that_passes_without_input_is_a_gap(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    replaced(project, 'raise SystemExit("NO_INPUT")', "raise SystemExit(0)")
    status, report = run(project, capsys)
    assert status == 1
    assert report["gaps"] == [
        {"rule": "check-can-fail", "case": "empty", "shortfall": "ACCEPTED", "detail": "NO_INPUT"}
    ]


def test_a_failure_for_another_reason_is_a_gap(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    replaced(project, "*bad, ", "")
    status, report = run(project, capsys, cases=[EMPTY, CLOCK, RENAME])
    assert status == 1
    assert [gap["shortfall"] for gap in report["gaps"]] == ["OTHER_REASON", "OTHER_REASON"]


@pytest.mark.parametrize(
    "leak",
    ["pathlib.Path.cwd()", "__import__('os').environ.get('TZ')", "__import__('time').time_ns()"],
)
def test_a_report_that_depends_on_its_place_or_time_is_a_gap(
    leak: str, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    replaced(project, "print(", f"print({leak}, ")
    status, report = run(project, capsys)
    assert status == 1
    assert [(gap["rule"], gap["shortfall"]) for gap in report["gaps"]] == [
        ("declared-inputs", "REPORT_DIFFERS")
    ]


def test_the_report_file_replaces_the_output(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    replaced(
        project,
        "print(",
        "pathlib.Path('report.txt').write_text('same'); print(pathlib.Path.cwd(), ",
    )
    assert run(project, capsys, report="report.txt")[0] == 0


def test_an_undeclared_input_fails_the_control(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = (project / "settings.txt").write_text("strict")
    replaced(
        project, "import pathlib\n", "import pathlib\npathlib.Path('settings.txt').read_text()\n"
    )
    status, report = run(project, capsys)
    assert (status, report["outcome"]) == (2, "CONTROL_FAILED")
    assert "settings.txt" in report["detail"]


def test_a_rule_without_evidence_is_a_gap(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, report = run(project, capsys, cases=[EMPTY, CLOCK])
    assert status == 1
    assert [(gap["rule"], gap["shortfall"]) for gap in report["gaps"]] == [
        ("one-author", "UNCOVERED")
    ]


def write_programs(
    project: Path, legal: str = "legal\n", wrong: str = "BAD case\n"
) -> list[object]:
    for directory in ("accept", "reject"):
        (project / "evals/rules/text" / directory).mkdir(parents=True)
    _ = (project / "evals/rules/text/accept/good.txt").write_text(legal)
    _ = (project / "evals/rules/text/reject/one.txt").write_text(wrong)
    case = {"file": "one.txt", "rule": "no-catch-all", "reason": "BAD case"}
    document = {
        "schema_version": 1,
        "rules": {"no-catch-all": "statement"},
        "languages": {"text": [case]},
    }
    _ = (project / "evals/rules/rules.json").write_text(json.dumps(document))
    return [{"language": "text", "source_root": "src", "cases": "rules"}]


def test_a_program_proves_the_rule_that_owns_it(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, report = run(
        project, capsys, not_applicable=waived("every-case"), programs=write_programs(project)
    )
    assert status == 0
    assert report["proved"]["every-case"] == ["one.txt"]


def test_a_waiver_cannot_hide_a_program(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, report = run(project, capsys, programs=write_programs(project))
    assert (status, report["outcome"]) == (2, "INVALID_EVALS")
    assert "every-case" in report["detail"]


def test_an_accepted_program_is_a_gap(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, report = run(
        project,
        capsys,
        not_applicable=waived("every-case"),
        programs=write_programs(project, wrong="legal\n"),
    )
    assert status == 1
    assert [(gap["rule"], gap["shortfall"]) for gap in report["gaps"]] == [
        ("every-case", "ACCEPTED")
    ]


def test_a_rejected_legal_program_fails_the_control(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, report = run(
        project,
        capsys,
        not_applicable=waived("every-case"),
        programs=write_programs(project, legal="BAD rule\n"),
    )
    assert (status, report["outcome"]) == (2, "CONTROL_FAILED")


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"inputs": ["absent", "check.py"]}, "absent matches no file"),
        ({"inputs": ["../outside"]}, "must stay in the project"),
        ({"inputs": []}, "need content"),
        ({"tools": ["node_modules"]}, "install it first"),
        ({"cases": [{**CLOCK, "edits": []}]}, "is the control"),
        ({"cases": [{**CLOCK, "edits": [{"delete": "src/*.md"}]}]}, "matches no input"),
        ({"cases": [{**CLOCK, "rule": "no-such-rule"}]}, "no-such-rule"),
        ({"cases": [{**CLOCK, "reason": "("}]}, "clock"),
        ({"cases": [CLOCK, CLOCK]}, "same name"),
        (
            {"cases": [{**RENAME, "edits": [{"replace": "src/good.txt", "old": "x", "new": ""}]}]},
            "occurs 0 times",
        ),
        ({"not_applicable": {"effects-at-edges": "no effects"}}, "have a case"),
        ({"case": []}, "unknown keys"),
    ],
)
def test_an_eval_that_proves_nothing_is_invalid(
    changes: dict[str, object], detail: str, project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, report = run(project, capsys, **changes)
    assert (status, report["outcome"]) == (2, "INVALID_EVALS")
    assert detail in report["detail"]


@pytest.mark.parametrize(
    "edit",
    [
        {"write": "tools/lib.txt", "from": "plant/clock.txt"},
        {"write": "tools/new.txt", "from": "plant/clock.txt"},
        {"replace": "tools/lib.txt", "old": "shared", "new": ""},
        {"delete": "tools/*.txt"},
    ],
)
def test_an_edit_cannot_reach_a_linked_tool(
    edit: dict[str, str], project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "tools").mkdir()
    _ = (project / "tools/lib.txt").write_text("shared")
    status, report = run(project, capsys, tools=["tools"], cases=[{**CLOCK, "edits": [edit]}])
    assert (status, report["outcome"]) == (2, "INVALID_EVALS")
    assert "every copy shares" in report["detail"]
    assert [file.read_text() for file in (project / "tools").iterdir()] == ["shared"]


def test_the_reference_projects_cover_every_rule() -> None:
    applied: set[object] = set()
    for language in ("kotlin", "python", "typescript"):
        record = json.loads((PROJECTS / language / "evals/evals.json").read_text())
        waived = set(record.get("not_applicable", {}))
        applied |= set(rule_evals.Rule) - waived
        assert waived <= {"one-author"}
    assert applied == set(rule_evals.Rule)
