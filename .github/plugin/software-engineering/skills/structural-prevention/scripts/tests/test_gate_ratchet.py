from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import gate_ratchet
import pytest

# A checker for the tests: it fails on each word that its configuration file names.
CHECKER = """
import pathlib, sys
words = pathlib.Path(sys.argv[1]).read_text().split()
failed = False
for path in sorted(pathlib.Path("src").rglob("*.txt")):
    for word in words:
        if word in path.read_text().split():
            failed = True
            print(f"{path}: {word}")
raise SystemExit(failed)
"""
RULES = "config/rules"
GATES = Path(RULES, "gates.json")


def commit(message: str) -> None:
    identity = ("-c", "user.name=test", "-c", "user.email=test@example.com")
    for command in (("add", "-A"), (*identity, "commit", "-q", "--no-verify", "-m", message)):
        _ = subprocess.run(["git", *command], check=True, capture_output=True)


def write_cases(*names: str) -> None:
    cases = [{"file": f"{name}.txt", "rule": name, "reason": name} for name in names]
    document = {
        "schema_version": 1,
        "rules": dict.fromkeys(names, "statement"),
        "languages": {"text": cases},
    }
    _ = Path(RULES, "rules.json").write_text(json.dumps(document))


def run(
    capsys: pytest.CaptureFixture[str], *arguments: str
) -> tuple[int, str, list[tuple[str, str]]]:
    status = gate_ratchet.main([*arguments, "--directory", RULES])
    report = json.loads(capsys.readouterr().out)
    problems = [(problem["type"], problem["subject"]) for problem in report.get("problems", [])]
    return status, report["outcome"], problems


def check(capsys: pytest.CaptureFixture[str]) -> tuple[int, str, list[tuple[str, str]]]:
    return run(capsys, "check", "--since", "main")


def edit(old: str, new: str) -> None:
    text = GATES.read_text()
    assert old in text
    _ = GATES.write_text(text.replace(old, new))


@pytest.fixture
def project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Path:
    """A repository whose `main` has a record: `cast` at TYPES, `jump` at STATIC, `gap` never."""
    monkeypatch.chdir(tmp_path)
    for directory in ("src", "other", f"{RULES}/text/accept", f"{RULES}/text/reject"):
        Path(directory).mkdir(parents=True)
    _ = Path("check.py").write_text(CHECKER)
    _ = Path("types.cfg").write_text("cast")
    _ = Path("static.cfg").write_text("jump")
    _ = Path("test.cfg").write_text("cast jump")
    _ = Path("src/product.txt").write_text("legal")
    _ = Path("other/old.txt").write_text("legal")
    _ = Path(RULES, "text/accept/good.txt").write_text("legal")
    for name in ("cast", "jump", "gap"):
        _ = Path(RULES, f"text/reject/{name}.txt").write_text(name)
    write_cases("cast", "jump", "gap")
    stages = [
        {"stage": stage, "command": [sys.executable, "check.py", f"{file}.cfg"]}
        for stage, file in (("TYPES", "types"), ("STATIC", "static"), ("TEST", "test"))
    ]
    gate = {"language": "text", "source_root": "src", "stages": stages}
    _ = GATES.write_text(json.dumps({"schema_version": 1, "gates": {"src": gate}}))
    _ = subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
    commit("source")
    assert run(capsys, "adopt")[:2] == (0, "ADOPTED")
    commit("record")
    _ = subprocess.run(["git", "checkout", "-q", "-b", "change"], check=True)
    return tmp_path


@pytest.mark.usefixtures("project")
def test_adoption_records_the_first_stage_and_the_unread_files() -> None:
    document = json.loads(GATES.read_text())
    assert document["gates"]["src"]["caught"] == {
        "cast.txt": "TYPES",
        "jump.txt": "STATIC",
        "gap.txt": "NEVER",
    }
    assert document["unread"] == ["other/old.txt"]


@pytest.mark.usefixtures("project")
def test_a_product_change_holds(capsys: pytest.CaptureFixture[str]) -> None:
    _ = Path("src/new.txt").write_text("legal")
    commit("product")
    assert check(capsys) == (0, "HELD", [])


@pytest.mark.usefixtures("project")
def test_a_weaker_check_moves_the_mistake_to_the_test(capsys: pytest.CaptureFixture[str]) -> None:
    _ = Path("types.cfg").write_text("")
    status, outcome, problems = check(capsys)
    assert (status, outcome) == (1, "MOVED_BACK")
    assert ("MOVED_RIGHT", "src/cast.txt") in problems


@pytest.mark.usefixtures("project")
def test_a_changed_record_does_not_hide_a_weaker_check(capsys: pytest.CaptureFixture[str]) -> None:
    _ = Path("types.cfg").write_text("")
    edit('"cast.txt": "TYPES"', '"cast.txt": "TEST"')
    assert check(capsys)[2] == [("MOVED_RIGHT", "src/cast.txt")]


@pytest.mark.usefixtures("project")
def test_a_program_cannot_be_deleted_while_its_check_still_works(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # After such a change, the next comparison would no longer have the program.
    Path(RULES, "text/reject/cast.txt").unlink()
    write_cases("jump", "gap")
    edit('"cast.txt": "TYPES",', "")
    assert check(capsys)[2] == [("PROGRAM_CHANGED", "src/cast.txt")]


@pytest.mark.usefixtures("project")
def test_a_program_cannot_be_rewritten_while_its_check_still_works(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = Path("types.cfg").write_text("cast easy")
    _ = Path(RULES, "text/reject/cast.txt").write_text("easy")
    cases = Path(RULES, "rules.json")
    _ = cases.write_text(cases.read_text().replace('"reason": "cast"', '"reason": "easy"'))
    assert check(capsys)[2] == [("PROGRAM_CHANGED", "src/cast.txt")]


@pytest.mark.usefixtures("project")
def test_a_check_that_starts_to_catch_a_gap_must_be_recorded(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = Path("static.cfg").write_text("jump gap")
    assert check(capsys)[2] == [("WRONG_RECORD", "src/gap.txt")]
    edit('"gap.txt": "NEVER"', '"gap.txt": "STATIC"')
    assert check(capsys) == (0, "HELD", [])


@pytest.mark.usefixtures("project")
def test_an_earlier_stage_must_be_recorded_while_the_later_stage_still_works(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = Path("types.cfg").write_text("cast jump")
    assert check(capsys)[2] == [("WRONG_RECORD", "src/jump.txt")]
    edit('"jump.txt": "STATIC"', '"jump.txt": "TYPES"')
    assert check(capsys) == (0, "HELD", [])


@pytest.mark.usefixtures("project")
def test_unread_files_cannot_increase(capsys: pytest.CaptureFixture[str]) -> None:
    _ = Path("other/new.txt").write_text("legal")
    commit("unread")
    assert check(capsys)[2] == [("NOT_READ", "other/new.txt")]
    edit('"other/old.txt"', '"other/old.txt", "other/new.txt"')
    assert check(capsys)[2] == [("UNREAD_GROWTH", "other/new.txt")]


@pytest.mark.usefixtures("project")
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"language"', '"same_build": ["**/more/*.txt"], "language"'),
        ('"schema_version": 1', '"schema_version": 1, "not_source": ["other/more/**"]'),
    ],
)
def test_a_glob_accepts_a_new_file_until_it_becomes_narrower(
    old: str, new: str, capsys: pytest.CaptureFixture[str]
) -> None:
    Path("other/more").mkdir()
    _ = Path("other/more/new.txt").write_text("legal")
    commit("module")
    assert check(capsys)[2] == [("NOT_READ", "other/more/new.txt")]
    edit(old, new)
    assert check(capsys) == (0, "HELD", [])
    edit("more/", "less/")
    assert check(capsys)[2] == [("NOT_READ", "other/more/new.txt")]


@pytest.mark.usefixtures("project")
def test_a_removed_or_narrowed_gate_is_reported(capsys: pytest.CaptureFixture[str]) -> None:
    edit('"src": {', '"renamed": {')
    assert check(capsys)[2] == [("GATE_REMOVED", "src")]
    edit('"renamed": {', '"src": {')
    Path("src/part").mkdir()
    edit('"source_root": "src"', '"source_root": "src/part"')
    assert ("ROOT_CHANGED", "src") in check(capsys)[2]


@pytest.mark.usefixtures("project")
def test_a_withdrawal_needs_a_new_legal_program(capsys: pytest.CaptureFixture[str]) -> None:
    _ = Path("static.cfg").write_text("")
    _ = Path("test.cfg").write_text("cast")
    Path(RULES, "text/reject/jump.txt").unlink()
    write_cases("cast", "gap")
    edit('"jump.txt": "STATIC",', "")
    edit('"language"', '"withdrawn": {"jump.txt": "good.txt"}, "language"')
    assert check(capsys)[2] == [("NO_EVIDENCE", "src/jump.txt")]
    _ = Path(RULES, "text/accept/legal-jump.txt").write_text("a legal use of jump")
    edit('"good.txt"', '"legal-jump.txt"')
    assert check(capsys) == (0, "HELD", [])


@pytest.mark.usefixtures("project")
def test_a_withdrawal_must_name_a_legal_program(capsys: pytest.CaptureFixture[str]) -> None:
    _ = Path("static.cfg").write_text("")
    Path(RULES, "text/reject/jump.txt").unlink()
    write_cases("cast", "gap")
    edit('"jump.txt": "STATIC",', "")
    edit('"language"', '"withdrawn": {"jump.txt": "../reject/cast.txt"}, "language"')
    assert check(capsys)[2] == [("NO_EVIDENCE", "src/jump.txt")]


@pytest.mark.usefixtures("project")
def test_each_stage_must_accept_the_program_of_a_withdrawal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # No prohibited program is left for STATIC, which still rejects the legal program.
    _ = Path("types.cfg").write_text("cast gap")
    for name in ("jump", "gap"):
        Path(RULES, f"text/reject/{name}.txt").unlink()
    write_cases("cast")
    _ = Path(RULES, "text/accept/legal-jump.txt").write_text("a legal use of jump")
    edit('"jump.txt": "STATIC",', "")
    edit('"language"', '"withdrawn": {"jump.txt": "legal-jump.txt"}, "language"')
    assert check(capsys)[:2] == (2, "CONTROL_FAILED")


def test_a_moved_record_does_not_hide_a_weaker_check(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = (project / RULES).rename(project / "moved")
    _ = Path("types.cfg").write_text("")
    commit("move")
    assert gate_ratchet.main(["check", "--directory", "moved", "--since", "main"]) == 1
    problems = json.loads(capsys.readouterr().out)["problems"]
    assert ("MOVED_RIGHT", "src/cast.txt") in [(p["type"], p["subject"]) for p in problems]


def test_a_record_at_the_root_still_reports_unread_files(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("gates.json", "rules.json", "text"):
        _ = Path(RULES, name).rename(project / name)
    commit("move")
    status = gate_ratchet.main(["check", "--directory", ".", "--since", "change"])
    assert (status, json.loads(capsys.readouterr().out)["outcome"]) == (0, "HELD")
    _ = Path("other/new.txt").write_text("legal")
    commit("unread")
    assert gate_ratchet.main(["check", "--directory", ".", "--since", "change"]) == 1
    problems = json.loads(capsys.readouterr().out)["problems"]
    assert [problem["subject"] for problem in problems] == ["other/new.txt"]


@pytest.mark.usefixtures("project")
def test_a_build_that_fails_on_legal_source_is_not_a_verdict(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _ = Path("src/product.txt").write_text("cast")
    assert check(capsys)[:2] == (2, "CONTROL_FAILED")


@pytest.mark.usefixtures("project")
def test_an_unknown_branch_is_not_a_pass(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(capsys, "check", "--since", "no-such-branch")[:2] == (2, "GIT_FAILED")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"schema_version": 1', '"schema_version": 2'),
        ('"stage": "TYPES"', '"stage": "NEVER"'),
        ('"stage": "TYPES"', '"stage": "TEST"'),
        ('"cast.txt": "TYPES"', '"cast.txt": "SOON"'),
    ],
)
@pytest.mark.usefixtures("project")
def test_an_invalid_record_is_not_a_pass(
    old: str, new: str, capsys: pytest.CaptureFixture[str]
) -> None:
    edit(old, new)
    assert check(capsys)[:2] == (2, "INVALID_RECORD")


def test_a_linked_record_keeps_its_link(tmp_path: Path) -> None:
    record, link = tmp_path / "shared.json", tmp_path / "gates.json"
    _ = record.write_text("old")
    link.symlink_to(record)
    gate_ratchet.replace_text(link, "new")
    assert link.is_symlink()
    assert record.read_text() == "new"
