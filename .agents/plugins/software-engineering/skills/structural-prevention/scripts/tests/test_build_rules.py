from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from types import ModuleType

SCRIPTS = Path(__file__).resolve().parents[1]


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


build_rules: ModuleType = load("build_rules")
closed_code: ModuleType = load("python_closed_code")

# A checker for the tests: it fails on the word BAD, and it reports the text after that word.
CHECKER = """
import pathlib, sys
failed = False
for path in sorted(pathlib.Path("src").rglob("*.txt")):
    for line in path.read_text().splitlines():
        if line.startswith("WARN "):
            print(f"{path}:1: {line.removeprefix('WARN ')}")
        if line.startswith("BAD "):
            failed = True
            print(f"{path}:1: {line.removeprefix('BAD ')}")
            if "--first" in sys.argv:
                raise SystemExit(1)
raise SystemExit(failed)
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for directory in ("src", "rules/text/accept", "rules/text/reject"):
        (tmp_path / directory).mkdir(parents=True)
    _ = (tmp_path / "check.py").write_text(CHECKER)
    _ = (tmp_path / "rules/text/accept/good.txt").write_text("legal\n")
    _ = (tmp_path / "rules/text/reject/one.txt").write_text("BAD first-reason\n")
    _ = (tmp_path / "rules/text/reject/two.txt").write_text("BAD second-reason\n")
    write_rules(tmp_path, one="first-reason", two="second-reason")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def write_rules(project: Path, **reasons: str) -> None:
    cases = [{"file": f"{name}.txt", "rule": name, "reason": why} for name, why in reasons.items()]
    rules = dict.fromkeys(reasons, "statement")
    document = {"schema_version": 1, "rules": rules, "languages": {"text": cases}}
    _ = (project / "rules/rules.json").write_text(json.dumps(document))


def probe(capsys: pytest.CaptureFixture[str], *command: str) -> tuple[int, dict[str, object]]:
    status = build_rules.main(
        ["probe", "--language", "text", "--source-root", "src", "--cases", "rules", "--", *command]
    )
    return status, json.loads(capsys.readouterr().out)


def check(*flags: str) -> tuple[str, ...]:
    return (sys.executable, "check.py", *flags)


@pytest.mark.usefixtures("project")
def test_each_program_with_its_reason_is_proved(capsys: pytest.CaptureFixture[str]) -> None:
    status, report = probe(capsys, *check())
    assert (status, report["outcome"], report["proved"]) == (0, "PROVED", ["one", "two"])
    assert not Path("src/buildrulesprobe").exists()


@pytest.mark.usefixtures("project")
def test_a_build_that_stops_at_its_first_failure_is_proved(
    capsys: pytest.CaptureFixture[str],
) -> None:
    status, report = probe(capsys, *check("--first"))
    assert (status, report["proved"]) == (0, ["one", "two"])


def test_an_accepted_program_is_a_gap(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _ = (project / "rules/text/reject/two.txt").write_text("the checker does not see this\n")
    status, report = probe(capsys, *check())
    assert (status, report["outcome"], report["proved"]) == (1, "GAPS", ["one"])
    assert report["gaps"] == [
        {"rule": "two", "file": "two.txt", "verdict": "ACCEPTED", "expected": "second-reason"}
    ]


def test_a_warning_beside_a_failure_is_a_gap(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = (project / "rules/text/reject/two.txt").write_text("WARN second-reason\n")
    status, report = probe(capsys, *check())
    assert (status, report["proved"]) == (1, ["one"])
    assert report["gaps"] == [
        {"rule": "two", "file": "two.txt", "verdict": "ACCEPTED", "expected": "second-reason"}
    ]


def test_a_rejection_for_another_reason_is_a_gap(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_rules(project, one="first-reason", two="first-reason")
    status, report = probe(capsys, *check())
    assert status == 1
    assert report["gaps"] == [
        {"rule": "two", "file": "two.txt", "verdict": "OTHER_REASON", "expected": "first-reason"}
    ]


def test_a_command_that_reads_nothing_proves_nothing(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = (project / "check.py").write_text("print('one.txt first-reason two.txt second-reason')")
    status, report = probe(capsys, *check())
    assert (status, report["proved"]) == (1, [])


def test_a_command_that_fails_on_legal_source_is_unusable(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = (project / "src/existing.txt").write_text("BAD existing violation\n")
    status, report = probe(capsys, *check())
    assert (status, report["outcome"]) == (2, "CONTROL_FAILED")
    assert "existing violation" in str(report["detail"])
    assert not Path("src/buildrulesprobe").exists()


def test_an_existing_directory_is_never_replaced(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    kept = project / "src/buildrulesprobe/kept.txt"
    kept.parent.mkdir()
    _ = kept.write_text("mine")
    status, report = probe(capsys, *check())
    assert (status, report["outcome"], kept.read_text()) == (2, "DESTINATION_EXISTS", "mine")


@pytest.mark.usefixtures("project")
def test_an_unavailable_command_leaves_no_programs(capsys: pytest.CaptureFixture[str]) -> None:
    status, report = probe(capsys, "./no-such-command")
    assert (status, report["outcome"]) == (2, "COMMAND_UNAVAILABLE")
    assert not Path("src/buildrulesprobe").exists()


def test_a_program_without_a_case_is_invalid(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = (project / "rules/text/reject/three.txt").write_text("BAD forgotten\n")
    status, report = probe(capsys, *check())
    assert (status, report["outcome"]) == (2, "INVALID_RULES")
    assert "three.txt" in str(report["detail"])


@pytest.mark.parametrize("language", ["kotlin", "typescript", "python"])
def test_every_language_covers_every_rule(language: str) -> None:
    suite = build_rules.load(build_rules.ASSETS, language)
    document = json.loads((build_rules.ASSETS / "rules.json").read_text())
    assert {case.rule for case in suite.cases} == set(document["rules"])


CLASS_MATCH = "match value:\n    case Accepted():\n        pass\n    case {last}\n"


@pytest.mark.parametrize(
    ("source", "rules"),
    [
        (CLASS_MATCH.format(last="_:\n        pass"), ["no-catch-all"]),
        (CLASS_MATCH.format(last="other:\n        pass"), ["no-catch-all"]),
        (CLASS_MATCH.format(last="_:\n        assert_never(value)"), []),
        (CLASS_MATCH.format(last="_ if ready:\n        pass"), []),
        (
            "match value:\n    case Color.RED:\n        pass\n    case _:\n        pass\n",
            ["no-catch-all"],
        ),
        ("match value:\n    case 'a':\n        pass\n    case _:\n        pass\n", []),
        ("match value:\n    case int():\n        pass\n    case _:\n        pass\n", []),
        ("match value:\n    case [first]:\n        pass\n    case _:\n        pass\n", []),
        ("from typing import Any\n", ["no-type-escape"]),
        ("from typing import *\n", ["no-type-escape"]),
        ("from typing import no_type_check\n", ["no-type-escape"]),
        ("import typing\n\n@typing.no_type_check\ndef f(): ...\n", ["no-type-escape"]),
        ("import typing as t\nvalue: t.Any\n", ["no-type-escape"]),
        ("from typing import Never\n", []),
        ("import ctypes\nctypes.cast\n", []),
        ("take(1)  # type: ignore\n", ["no-type-escape"]),
        ("take(1)  # pyrefly: ignore[bad]\n", ["no-type-escape"]),
        ("# pyright: reportArgumentType=false\n", ["no-type-escape"]),
        ("# pyright: strict, reportArgumentType=false\n", ["no-type-escape"]),
        ("# pyright: standard\n", ["no-type-escape"]),
        ("# mypy: ignore-errors\n", ["no-type-escape"]),
        ("# pyright: strict\n", []),
        ("text = '# type: ignore'\n", []),
    ],
)
def test_python_findings(
    source: str, rules: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "subject.py"
    _ = path.write_text(source)
    status = closed_code.main([str(path)])
    report = json.loads(capsys.readouterr().out)
    assert [finding["rule"] for finding in report["findings"]] == rules
    assert status == (1 if rules else 0)


@pytest.mark.parametrize("source", ["def broken(:\n", None])
def test_python_that_was_not_read_never_passes(
    source: str | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if source is not None:
        _ = (tmp_path / "broken.py").write_text(source)
    assert closed_code.main([str(tmp_path)]) == 2
    assert json.loads(capsys.readouterr().out)["findings"] == []
