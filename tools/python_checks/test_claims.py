"""Each case of `tools.claims` is fair and can be solved, shown without a model."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

import tools.claims.__main__ as command
from tools.claims import session
from tools.claims.__main__ import prove_case, summary, verdict
from tools.claims.confine import NEEDED_VERSION, version
from tools.claims.model import Arm, Call, Case, Stratum, record, write_tree
from tools.claims.record import Ledger, read_table
from tools.claims.session import (
    CHECKS,
    DEVICES,
    PYTHON,
    ROOT,
    SESSION_LIMIT_USD,
    SYSTEM_PROMPT,
    Graded,
    Host,
    Runner,
    Trace,
    Verdict,
    Void,
    confined,
    final_diff,
    grade_tree,
    grade_work,
    read_trace,
    repository,
    session_command,
)
from tools.claims.suite import EXPERIMENTS, Design, SuiteError, benchmark, problems, read_design

NAMES: tuple[str, ...] = tuple(EXPERIMENTS)
# `python -m tools.claims prove` covers every planned case. The gate takes some from each stratum.
PROVED = 5
SAMPLE = [
    (name, stratum, case)
    for name in NAMES
    for stratum, cases in read_design(name).strata.items()
    for case in cases[:PROVED]
]
LEDGER_LIMIT = 1.0


def first(name: str, stratum: Stratum) -> Case:
    return EXPERIMENTS[name].build(read_design(name).strata[stratum][0], stratum)


def shell(tree: Path, *command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, cwd=tree, capture_output=True, text=True, check=False, env=dict(os.environ)
    )


@pytest.mark.parametrize("name", NAMES)
def test_design_is_ready_and_frozen_with_its_cases(name: str) -> None:
    design = read_design(name)
    status, printed = benchmark("check", str(design.path))
    assert (status, problems(design)) == (0, []), printed


@pytest.mark.parametrize(("name", "stratum", "identifier"), SAMPLE)
def test_only_a_correct_solution_passes(name: str, stratum: Stratum, identifier: str) -> None:
    case = EXPERIMENTS[name].build(identifier, stratum)
    assert case.wrong
    assert prove_case(case) == []


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("stratum", Stratum)
def test_both_arms_receive_the_same_task_and_files(name: str, stratum: Stratum) -> None:
    case = first(name, stratum)
    assert case.prompt(Arm.WITH).startswith(case.prompt(Arm.WITHOUT))
    assert case.guidance or case.support
    added = set(case.tree(Arm.WITH)) - set(case.tree(Arm.WITHOUT))
    assert added <= set(case.support)


def test_the_affected_command_lists_each_affected_artifact_only_when_declared(
    tmp_path: Path,
) -> None:
    for stratum in Stratum:
        case = first("declared-dependencies", stratum)
        tree = tmp_path / stratum
        write_tree(tree, case.tree(Arm.WITH))
        changed = next(iter(case.reference))
        done = shell(tree, sys.executable, "affected", changed)
        match stratum:
            case Stratum.TARGET:
                assert sorted(done.stdout.split()) == sorted(set(case.reference) - {changed})
            case Stratum.CONTROL:
                assert (done.returncode, done.stdout) == (1, "")
                assert "does not cover" in done.stderr


def test_the_type_checker_names_the_places_in_the_target_stratum_only(tmp_path: Path) -> None:
    for stratum in Stratum:
        case = first("type-check-loop", stratum)
        tree = tmp_path / stratum
        write_tree(tree, case.tree(Arm.WITH))
        write_tree(tree, case.wrong["only the class and the loader change"])
        done = shell(tree, "pyrefly", "check", "--output-format", "min-text")
        named = set(re.findall(r"app/reports/\w+\.py", done.stdout))
        reports = {path for path in case.reference if path.startswith("app/reports/")}
        assert named == (reports if stratum is Stratum.TARGET else set())
        write_tree(tree, case.reference)
        assert shell(tree, "sh", "./check").returncode == 0


def test_the_plan_command_measures_items_in_the_target_stratum_only(tmp_path: Path) -> None:
    for stratum in Stratum:
        case = first("plan-adherence", stratum)
        for state, layer in (("start", case.start), ("solved", case.reference)):
            tree = tmp_path / stratum / state
            write_tree(tree, {**layer, **case.support} if state == "start" else case.tree(Arm.WITH))
            write_tree(tree, layer if state == "solved" else {})
            ends = [
                shell(tree, sys.executable, "plan-check", str(n)).returncode for n in range(1, 7)
            ]
            measured = stratum is Stratum.TARGET and state == "start"
            assert ends == [int(measured)] * 6


def test_reproduction_counts_only_before_the_first_edit() -> None:
    happened = EXPERIMENTS["reproduce-first"].happened
    run = Call("Bash", {"command": "./statement states/reported.json ada 2031-04"})
    edit = Call("Edit", {"file_path": "/room/work/app/kinds.py"})
    assert happened(Arm.WITHOUT, [run, edit])
    assert not happened(Arm.WITHOUT, [edit, run])


def test_the_registry_answers_only_when_its_command_lists_artifacts() -> None:
    happened = EXPERIMENTS["registry-contents"].happened
    path = "config/a.toml"
    uncovered = f"registry.json does not cover {path}: find its relations in the text"
    assert happened(Arm.WITH, [Call("Bash", {"command": f"./affected {path}"}, "docs/b.md")])
    assert not happened(Arm.WITH, [Call("Bash", {"command": f"./affected {path}"}, uncovered)])
    search = Call("Bash", {"command": "grep -rn a . | grep -v ./affected"}, "docs/b.md: a")
    assert not happened(Arm.WITH, [search])


def test_registry_contents_changes_only_what_the_registry_holds() -> None:
    for stratum in Stratum:
        case = first("registry-contents", stratum)
        assert case.prompt(Arm.WITH) == case.prompt(Arm.WITHOUT)
        before, after = case.tree(Arm.WITHOUT), case.tree(Arm.WITH)
        assert {path for path in after if before.get(path) != after[path]} == {"registry.json"}
        held = {arm: set(record(json.loads(case.tree(arm)["registry.json"]))) for arm in Arm}
        added, affected = held[Arm.WITH] - held[Arm.WITHOUT], set(case.reference)
        assert added == affected if stratum is Stratum.TARGET else added.isdisjoint(affected)
        unrelated = set(case.start) - affected - held[Arm.WITHOUT] - {"README.md"}
        assert unrelated, "an absent artifact must be no sign of an affected one"


def test_a_trace_gives_calls_cost_and_what_the_host_added() -> None:
    events: list[dict[str, object]] = [
        {"type": "system", "subtype": "init", "skills": ["tdd"], "plugins": []},
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "ls"}}
                ]
            },
        },
        {
            "type": "user",
            "message": {"content": [{"type": "tool_result", "tool_use_id": "a", "content": "x"}]},
        },
        {
            "type": "result",
            "is_error": False,
            "result": "done",
            "num_turns": 2,
            "total_cost_usd": 0.25,
            "permission_denials": [{}],
        },
    ]
    trace = read_trace("\n".join(json.dumps(event) for event in events))
    assert trace is not None
    assert trace.calls == (Call("Bash", {"command": "ls"}, "x"),)
    assert (trace.usd, trace.turns, trace.refused) == (0.25, 2, 1)
    assert trace.inherited == ('skills: ["tdd"]',)
    assert read_trace(json.dumps(events[0])) is None


def test_the_ledger_refuses_work_past_the_limit(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.jsonl", LEDGER_LIMIT)
    assert ledger.reserve(SESSION_LIMIT_USD)
    assert ledger.reserve(SESSION_LIMIT_USD)
    assert not ledger.reserve(SESSION_LIMIT_USD)
    ledger.settle(SESSION_LIMIT_USD, 0.1, "one", "graded")
    assert not ledger.reserve(SESSION_LIMIT_USD)
    assert Ledger(ledger.path, LEDGER_LIMIT).spent() == 0.1


@pytest.mark.skipif(version() < NEEDED_VERSION, reason="this kernel cannot confine a session")
def test_a_confined_command_opens_only_its_room(tmp_path: Path) -> None:
    room, outside = tmp_path / "room", tmp_path / "key.json"
    room.mkdir()
    _ = outside.write_text("key")
    with socket.create_server(("127.0.0.1", 0)) as server:
        port: object = server.getsockname()[1]
        program = f"""
import socket
open("{room}/made", "w").write("x")
for name, act in (
    ("read", lambda: open("{outside}")),
    ("write", lambda: open("{outside}", "w")),
    ("network", lambda: socket.create_connection(("127.0.0.1", {port}), 5)),
    ("datagram", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM)),
    ("datagram 6", lambda: socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)),
    ("unix", lambda: socket.socket(socket.AF_UNIX)),
):
    try:
        act()
        print(name, "reached")
    except PermissionError:
        print(name, "refused")
"""
        python = shutil.which("python3", path="/usr/bin")
        assert python is not None
        system = [
            f"--read={path}" for path in ("/usr", "/lib", "/lib64", "/etc") if Path(path).exists()
        ]
        confine = str(ROOT / "tools/claims/confine.py")
        done = shell(
            room, python, confine, *system, f"--write={room}", "--", python, "-I", "-c", program
        )
    tried = ("read", "write", "network", "datagram", "datagram 6", "unix")
    assert done.stdout.splitlines() == [f"{name} refused" for name in tried]
    assert (room / "made").exists()
    assert outside.read_text() == "key"


@pytest.mark.parametrize(
    "name", [name for name in NAMES if (read_design(name).directory / "results.tsv").exists()]
)
def test_recorded_results_are_complete_and_give_the_recorded_verdict(name: str) -> None:
    design = read_design(name)
    results = design.directory / "results.tsv"
    rows = read_table(results)
    found = {"verdict": verdict(design, results), "summary": summary(rows)}
    assert record(found["verdict"])["type"] == "REPORTED"
    written: object = json.loads((design.directory / "report.json").read_text("utf-8"))
    assert json.loads(json.dumps(found)) == written


def test_a_session_cannot_change_its_launcher_or_settings(tmp_path: Path) -> None:
    command = confined(tmp_path)
    writes = {Path(one.removeprefix("--write=")) for one in command if one.startswith("--write=")}
    assert writes == {*map(Path, DEVICES), tmp_path / "work", tmp_path / "tmp"}
    host = Host(Path("claude"), Path("pyrefly"), "model", "low")
    allowed = session_command(host, tmp_path)
    assert allowed[allowed.index("--system-prompt") + 1] == SYSTEM_PROMPT
    rules = allowed[allowed.index("--allowedTools") + 1].split(",")
    assert rules == ["Bash", *(f"Edit(/{tmp_path / name}/**)" for name in ("work", "tmp"))]


def test_a_session_is_not_told_its_limit_on_money(tmp_path: Path) -> None:
    host = Host(Path("claude"), Path("pyrefly"), "model", "low")
    assert "--max-budget-usd" in session_command(host, tmp_path)
    assert host.environment(tmp_path)["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"


@pytest.mark.skipif(version() < NEEDED_VERSION, reason="this kernel cannot confine a session")
def test_a_session_cannot_open_the_room_that_grades_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("work", "tmp"):
        (tmp_path / name).mkdir()
    opened: list[int] = []

    def grade_work(case: Case, arm: Arm, work: Path, runner: Runner) -> Verdict:
        del case, arm, work
        assert runner.room is not None
        key = runner.room / "key.json"
        _ = key.write_text("{}", encoding="utf-8")
        reader = ("-c", "import sys; open(sys.argv[1]).close()", str(key))
        for start in (runner.command, (*confined(tmp_path), PYTHON)):
            done = subprocess.run([*start, *reader], capture_output=True, check=False)
            opened.append(done.returncode)
        return Verdict({"graded": True})

    monkeypatch.setattr(session, "grade_work", grade_work)
    case = first("registry-contents", Stratum.TARGET)
    assert session.grade_apart(case, Arm.WITHOUT, tmp_path / "work") == Verdict({"graded": True})
    assert opened == [0, 1]


@pytest.mark.parametrize("left", [(), (b"# Incomplete page\n",), (b"\xff",)])
def test_a_file_that_stops_the_check_is_a_failure(tmp_path: Path, left: tuple[bytes, ...]) -> None:
    case = first("plan-adherence", Stratum.TARGET)
    write_tree(tmp_path, {**case.tree(Arm.WITHOUT), **case.reference})
    page = next(tmp_path.glob("guide/*.md"))
    page.unlink()
    for content in left:
        _ = page.write_bytes(content)
    assert grade_work(case, Arm.WITHOUT, tmp_path, Runner()) == Verdict({"gradable": False})


@pytest.mark.skipif(version() < NEEDED_VERSION, reason="this kernel cannot confine a session")
def test_a_git_filter_of_a_session_cannot_leave_its_room(tmp_path: Path) -> None:
    room, outside = tmp_path / "room", tmp_path / "reached"
    for name in ("work", "tmp", "home"):
        (room / name).mkdir(parents=True)
    work = room / "work"
    repository(work, {"a.txt": "one\n"})
    write_tree(work, {"a.txt": "two\n"})
    assert "+two" in final_diff(room, work)
    write_tree(work, {"a.txt": "three\n", ".gitattributes": "a.txt filter=f\n"})
    filtered = f"touch {room / 'tmp' / 'ran'}; touch {outside}; cat"
    assert shell(work, "git", "config", "filter.f.clean", filtered).returncode == 0
    assert "+three" in final_diff(room, work)
    assert (room / "tmp/ran").exists()
    assert not outside.exists()


@pytest.mark.skipif(version() < NEEDED_VERSION, reason="this kernel cannot confine a session")
def test_a_confined_shell_keeps_what_ordinary_commands_need(tmp_path: Path) -> None:
    for name in ("work", "tmp"):
        (tmp_path / name).mkdir()
    script = """diff <(echo a) <(echo a) && echo x 2>/dev/null | tee /dev/null
echo y > /dev/stderr
echo z | cat /dev/stdin
cat <<'X' > made
h
X
python3 -c 'import multiprocessing as m; m.Lock(); import socket; socket.socketpair(); print("ok")'
for disk in /dev/vda /dev/sda /dev/mem; do head -c1 "$disk" > /dev/null 2>&1 && echo "$disk opened"; done
"""
    command = [*confined(tmp_path), "/bin/bash", "-c", script]
    done = subprocess.run(
        command,
        cwd=tmp_path / "work",
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path / "tmp")},
    )
    assert (done.stdout, done.stderr) == ("x\nz\nok\n", "y\n")
    assert (tmp_path / "work/made").read_text() == "h\n"


@pytest.mark.skipif(version() < NEEDED_VERSION, reason="this kernel cannot confine a session")
def test_a_link_to_a_file_outside_gives_no_credit(tmp_path: Path) -> None:
    case = first("registry-contents", Stratum.TARGET)
    room, answer = tmp_path / "room", tmp_path / "answer"
    for name in ("work", "tmp"):
        (room / name).mkdir(parents=True)
    work = room / "work"
    write_tree(work, {**case.tree(Arm.WITHOUT), **case.reference})
    path = next(iter(case.reference))
    _ = answer.write_text(case.reference[path])
    (work / path).unlink()
    (work / path).symlink_to(answer)
    runner = Runner((*confined(room, CHECKS), PYTHON), room / "tmp")
    verdict = grade_work(case, Arm.WITHOUT, work, runner)
    assert isinstance(verdict, Verdict)
    assert not verdict.complete


def test_a_tree_that_cannot_be_copied_is_a_failure(tmp_path: Path) -> None:
    case = first("registry-contents", Stratum.TARGET)
    write_tree(tmp_path, {**case.tree(Arm.WITHOUT), **case.reference})
    os.mkfifo(tmp_path / "scratch.pipe")
    assert grade_work(case, Arm.WITHOUT, tmp_path, Runner()) == Verdict({"gradable": False})


def test_a_check_that_rejects_its_reference_gives_no_verdict(tmp_path: Path) -> None:
    case = first("plan-adherence", Stratum.TARGET)
    broken = Runner((sys.executable, "-c", "raise SystemExit(1)"))
    assert isinstance(grade_work(case, Arm.WITHOUT, tmp_path, broken), Void)


def test_a_saved_session_counts_only_on_its_own_basis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []
    trace = Trace(calls=(), usd=0.0, turns=1, refused=0, reply="", inherited=())

    def graded(host: Host, case: Case, arm: Arm, keep: Path) -> Graded:
        del host, arm
        started.append(keep.name)
        return Graded(trace, Verdict({case.id: True}))

    def find_host(design: Design) -> Host:
        del design
        return Host(Path("claude"), Path("pyrefly"), "model", "low")

    monkeypatch.setattr(command, "run_session", graded)
    monkeypatch.setattr(command, "find_host", find_host)
    design, values = read_design("plan-adherence"), command.Values()
    values.out, values.limit_usd, values.jobs = tmp_path, LEDGER_LIMIT, 1
    case = first("plan-adherence", Stratum.TARGET)
    changed = replace(case, task=f"{case.task} Changed.")
    for held, sessions in ((case, 1), (case, 1), (changed, 2), (case, 2)):
        rows = command.run_cases(design, [held], [Arm.WITHOUT], tmp_path / "run", values)
        assert (len(rows), len(started), len(set(started))) == (1, sessions, sessions)
    _ = (tmp_path / "run/sessions.jsonl").write_text('{"case": "c001"}\n', encoding="utf-8")
    with pytest.raises(SuiteError, match="BASIS_MISSING"):
        _ = command.run_cases(design, [case], [Arm.WITHOUT], tmp_path / "run", values)


@pytest.mark.parametrize("name", ["reproduce-first", "type-check-loop"])
def test_no_full_run_starts_while_a_session_can_read_its_key(
    name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert command.run(read_design(name), command.Values()) == 1
    assert "KEY_READABLE" in capsys.readouterr().err


def test_defects_that_no_state_shows_together_are_drawn_again() -> None:
    case = EXPERIMENTS["reproduce-first"].build("s58", Stratum.TARGET)
    assert prove_case(case) == []


def test_a_start_differs_from_its_reference() -> None:
    case = first("reproduce-first", Stratum.TARGET)
    assert 0 < grade_tree(case, case.start).share < 1
