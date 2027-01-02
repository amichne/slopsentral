"""Break tests: the sweep must accept a sound program and reject each broken variant of it."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

import fault_sandbox
import fault_sweep
import pytest
from fault_sweep import CaseError, Profile, Rule

SCRIPTS = Path(fault_sweep.__file__).parent

# Copies a downloaded text and the name of the last commit into a file, in one step.
SOUND = """
import json, os, subprocess, sys, tempfile, urllib.request
from http.client import HTTPException
from pathlib import Path

def commit():
    places = ("GIT_DIR", "GIT_INDEX_FILE")
    env = {name: value for name, value in os.environ.items() if name not in places}
    command = ["git", "rev-parse", "HEAD"]
    return subprocess.run(command, env=env, check=True, capture_output=True, text=True).stdout

def body():
    with urllib.request.urlopen("https://example.com/text", timeout=9) as response:
        found = response.read()
    if not found.startswith(b"text"):
        raise ValueError("unexpected content")
    return found.decode()

def names():
    return sorted(path.name for path in Path("in").iterdir())

def store(text):
    with tempfile.TemporaryDirectory(dir=".", prefix=".stage-") as stage:
        staged = Path(stage, "out.txt")
        staged.write_text(text)
        staged.replace("out.txt")

def main():
    try:
        store(commit() + body() + " ".join(names()))
    except (OSError, ValueError, HTTPException, subprocess.CalledProcessError) as error:
        print(json.dumps({"type": "FAILED", "detail": str(error)}))
        return 2
    print(json.dumps({"type": "STORED"}))
    return 0

raise SystemExit(main())
"""
CASE: Mapping[str, object] = {
    "program": "store.py",
    "tools": ["git"],
    "output": "JSON",
    "failures": [2],
    "cases": [
        {
            "name": "stores",
            "files": {"in/a": "a", "in/b": "b", "out.txt": "old"},
            "setup": [
                ["git", "init", "-q"],
                ["git", "add", "-A"],
                ["git", "commit", "-qm", "first"],
            ],
            "answers": {"https://example.com/text": "text of the page"},
            "protect": ["out.txt"],
        }
    ],
}


def rules(tmp_path: Path, source: str, change: Mapping[str, object] | None = None) -> set[Rule]:
    _ = (tmp_path / "store.py").write_text(source)
    subject = fault_sweep.parse_subject({**CASE, **(change or {})})
    return {found.rule for found in fault_sweep.sweep(subject, tmp_path, 4).findings}


def broken(old: str, new: str) -> str:
    assert SOUND.count(old) == 1
    return SOUND.replace(old, new)


def test_a_sound_program_holds(tmp_path: Path) -> None:
    assert rules(tmp_path, SOUND) == set()


@pytest.mark.parametrize(
    ("old", "new", "rule"),
    [
        pytest.param(
            'staged = Path(stage, "out.txt")',
            'staged = Path("out.txt")',
            Rule.TORN,
            id="writes-in-place",
        ),
        pytest.param(
            "(OSError, ValueError, HTTPException,", "(ValueError,", Rule.CRASHED, id="narrow-catch"
        ),
        pytest.param("HTTPException, ", "", Rule.CRASHED, id="forgets-a-broken-answer"),
        pytest.param('Path("in").iterdir()', 'Path("in").rglob("*")', Rule.HIDDEN, id="rglob"),
        pytest.param(
            'Path("in").iterdir()',
            '{*Path("in").glob("*"), *Path("in").glob("*")}',
            Rule.HIDDEN,
            id="a-second-listing-hides-the-first",
        ),
        pytest.param("        return 2\n", "        return 0\n", Rule.HIDDEN, id="wrong-status"),
        pytest.param(
            "    return subprocess.run(command, env=env,",
            '    env = {"PATH": env["PATH"]}\n    return subprocess.run(command, env=env,',
            Rule.NOT_INJECTED,
            id="hides-the-rule-from-the-stand-in",
        ),
        pytest.param(
            "        store(commit()",
            '        Path("first.txt").write_text("")\n        store(commit()',
            Rule.PARTIAL,
            id="writes-before-it-lists",
        ),
        pytest.param(
            "def names():\n",
            """def names():
    try:
        Path.home().joinpath("state").write_text("x")
    except (OSError, RuntimeError):
        pass
""",
            Rule.HIDDEN,
            id="hides-a-failure-in-the-home-directory",
        ),
        pytest.param("env=env, ", "", Rule.CHANGED, id="trusts-the-hook-environment"),
        pytest.param(
            'with tempfile.TemporaryDirectory(dir=".", prefix=".stage-") as stage:',
            'os.mkdir(stage := ".stage")\n    if stage:',
            Rule.LEFT_BEHIND,
            id="no-cleanup",
        ),
        pytest.param(
            'if not found.startswith(b"text")', "if not found", Rule.HIDDEN, id="trusts-the-body"
        ),
        pytest.param(
            "raise SystemExit(main())",
            'def other():\n    Path("x").unlink()\n\nraise SystemExit(main())',
            Rule.UNREACHED,
            id="an-effect-that-no-case-reaches",
        ),
        pytest.param(
            "        return 2\n", "        return 3\n", Rule.UNDECLARED_EXIT, id="new-status"
        ),
        pytest.param('"STORED"}))', '"STORED"}), os.getpid())', Rule.BAD_OUTPUT, id="not-json"),
        pytest.param(
            "    return sorted(",
            '    Path("/etc/x").write_text("")\n    return sorted(',
            Rule.BAD_CONTROL,
            id="writes-outside",
        ),
    ],
)
def test_a_broken_variant_is_rejected(tmp_path: Path, old: str, new: str, rule: Rule) -> None:
    change = {"volatile": [r"\d+$"]} if rule is Rule.BAD_OUTPUT else None
    assert rule in rules(tmp_path, broken(old, new), change)


@pytest.mark.parametrize(
    "change",
    [
        {"degrades": {"absent": "no function has this name"}},
        {"unreached": {"store": "each effect is reached"}},
    ],
)
def test_a_reason_that_excuses_nothing_is_a_finding(
    tmp_path: Path, change: Mapping[str, object]
) -> None:
    assert rules(tmp_path, SOUND, change) == {Rule.STALE_REASON}


def test_a_file_system_can_refuse_a_profile(tmp_path: Path) -> None:
    _ = (tmp_path / "store.py").write_text(SOUND)
    subject = fault_sweep.parse_subject({**CASE, "degrades": {"RAW_NAMES": "no such name"}})
    possible = frozenset(Profile) - {Profile.RAW_NAMES}
    report = fault_sweep.sweep(subject, tmp_path, 4, possible)
    assert (report.skipped, report.findings) == ((Profile.RAW_NAMES,), ())


def test_a_verdict_on_the_error_stream_is_compared(tmp_path: Path) -> None:
    source = """
import sys
from pathlib import Path
sys.exit(f"{sum(1 for path in Path('in').rglob('*'))} files are wrong")
"""
    case = {"name": "judges", "files": {"in/a": "", "in/b/c": ""}, "exit": 1}
    assert rules(tmp_path, source, {"cases": [case], "output": "TEXT"}) == {Rule.HIDDEN}


@pytest.mark.parametrize(
    "change",
    [
        "Path('in/a').rename({outside!r})",
        "Path('../../../outside').write_text('')",
        "Path('link').symlink_to({outside!r}); Path('link').write_text('')",
        "Path('link').symlink_to({outside!r}); Path('link').chmod(0o600)",
        "os.link('in/a', {outside!r})",
        "os.truncate({outside!r}, 0)",
        "Path('/dev/..' + {outside!r}).write_text('')",
        "os.chmod('/dev/..' + {outside!r}, 0o600)",
        "os.setxattr({outside!r}, 'user.a', b'1')",
        "os.fchmod(os.open({outside!r}, os.O_RDONLY), 0o600)",
        "os.chmod('outside', 0o600, dir_fd=os.open(Path({outside!r}).parent, os.O_RDONLY))",
        "os.unlink('../../../outside', dir_fd=os.open('.', os.O_RDONLY))",
        "ThreadPoolExecutor().submit(os.remove, {outside!r}).result()",
        "os.link({outside!r}, 'name'); Path('name').write_text('')",
        "subprocess.run([sys.executable, '-c', 'open(' + repr({outside!r}) + ', \"w\")'], capture_output=True)",
    ],
)
def test_no_change_reaches_a_real_file(tmp_path: Path, change: str) -> None:
    real = tmp_path / "outside"
    _ = real.write_text("real")
    mode = real.stat().st_mode
    source = f"""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
try:
    {change.format(outside=str(real))}
except OSError:
    pass
"""
    case = {"name": "changes", "files": {"in/a": ""}}
    found = rules(tmp_path, source, {"cases": [case], "output": "TEXT"})
    assert Rule.FOREIGN_WRITE in found
    assert (real.read_text(), real.stat().st_mode) == ("real", mode)


@pytest.mark.skipif(not fault_sandbox.kernel_limits(), reason="needs Landlock in the kernel")
def test_the_kernel_holds_a_child_that_is_not_python(tmp_path: Path) -> None:
    real = tmp_path / "outside"
    _ = real.write_text("real")
    source = f"""
import subprocess
for change in ("echo x >$0", "ln $0 name && echo x >name", "mv $0 name", "rm -f $0"):
    subprocess.run(["sh", "-c", change, {str(real)!r}], capture_output=True)
subprocess.run(["sh", "-c", "mkdir a b && echo x >a/x && mv a/x b/x && echo x >/dev/null"], check=True)
"""
    case = {"name": "changes", "files": {"in/a": ""}}
    change = {"cases": [case], "output": "TEXT", "failures": [1]}
    _ = (tmp_path / "store.py").write_text(source)
    subject = fault_sweep.parse_subject({**CASE, **change})
    control = fault_sweep.observe(subject, subject.cases[0], fault_sweep.Plan(), tmp_path)
    assert (control.status, control.stderr, "b/x" in control.after) == (0, "", True)
    assert real.read_text() == "real"


@pytest.mark.skipif(not fault_sandbox.lists_children(), reason="needs a list of child processes")
@pytest.mark.parametrize("ends", ["", "time.sleep(60)", "os.kill(os.getpid(), 9)"])
def test_no_process_of_a_program_outlives_its_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ends: str
) -> None:
    monkeypatch.setattr(fault_sweep, "TIME_LIMIT", 2)
    _ = (tmp_path / "store.py").write_text(f"""
import os, subprocess, sys, time
child = subprocess.Popen(["sleep", "50"], start_new_session=True)
print(child.pid, flush=True)
{ends}
""")
    case = {"name": "leaves a child", "files": {"in/a": ""}}
    subject = fault_sweep.parse_subject({**CASE, "cases": [case], "output": "TEXT"})
    run = fault_sweep.observe(subject, subject.cases[0], fault_sweep.Plan(), tmp_path)
    assert (run.hung, run.status) == (ends == "time.sleep(60)", -9 if "kill" in ends else 0)
    with pytest.raises(ProcessLookupError):
        os.kill(int(run.stdout), 0)


def test_a_system_without_a_list_of_children_still_runs_a_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fault_sandbox, "lists_children", lambda: False)
    monkeypatch.setattr(fault_sandbox, "kernel_limits", lambda: False)
    child = os.fork()
    if child == 0:
        os._exit(fault_sandbox.main([str(tmp_path), "/bin/sh", "-c", "sleep 50 & exit 3"]))
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 3


def test_a_process_that_stays_does_not_stop_the_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A program that kills its supervisor leaves a child with the output."""
    monkeypatch.setattr(fault_sweep, "TIME_LIMIT", 2)
    monkeypatch.setattr(fault_sweep, "STOP_LIMIT", 1)
    _ = (tmp_path / "store.py").write_text("""
import os, subprocess
subprocess.Popen(["sleep", "20"], start_new_session=True)
os.mkfifo("pipe")
os.kill(os.getppid(), 9)
""")
    case = {"name": "leaves a child", "files": {"in/a": ""}}
    subject = fault_sweep.parse_subject({**CASE, "cases": [case], "output": "TEXT"})
    started = time.monotonic()
    run = fault_sweep.observe(subject, subject.cases[0], fault_sweep.Plan(), tmp_path)
    assert (run.hung, run.after["pipe"]) == (True, "special file 10000")
    assert time.monotonic() - started < 15


def test_a_busy_thread_does_not_open_the_world(tmp_path: Path) -> None:
    real = tmp_path / "outside"
    _ = real.write_text("real")
    mode = real.stat().st_mode
    _ = (tmp_path / "store.py").write_text(f"""
import os, threading
from pathlib import Path
done = threading.Event()
def read():
    while not done.is_set():
        Path("in/a").read_text()
readers = [threading.Thread(target=read) for _ in range(3)]
for reader in readers:
    reader.start()
for _ in range(300):
    try:
        os.chmod({str(real)!r}, 0o600)
    except PermissionError:
        pass
done.set()
""")
    case = {"name": "changes", "files": {"in/a": ""}}
    subject = fault_sweep.parse_subject({**CASE, "cases": [case], "output": "TEXT"})
    run = fault_sweep.observe(subject, subject.cases[0], fault_sweep.Plan(), tmp_path)
    refused = [effect for effect in run.effects if effect["detail"] == "OUTSIDE"]
    assert (run.status, len(refused), real.stat().st_mode) == (0, 300, mode)


@pytest.mark.skipif(sys.platform != "linux", reason="uses a file in memory")
def test_a_change_without_a_file_is_permitted(tmp_path: Path) -> None:
    source = """
import errno, os, pty
reader, writer = os.pipe()
with open(f"/dev/fd/{writer}", "w") as stream:
    stream.write("x")
terminal = os.ttyname(pty.openpty()[1])
with open(terminal, "w") as stream:
    stream.write("x")
os.fchmod(os.memfd_create("m"), 0o600)
for change in (lambda: os.fchmod(99, 0o600), lambda: os.unlink("a", dir_fd=99)):
    try:
        change()
    except OSError as error:
        assert error.errno == errno.EBADF
"""
    _ = (tmp_path / "store.py").write_text(source)
    case = {"name": "changes", "files": {"in/a": ""}}
    subject = fault_sweep.parse_subject({**CASE, "cases": [case], "output": "TEXT"})
    run = fault_sweep.observe(subject, subject.cases[0], fault_sweep.Plan(), tmp_path)
    assert (run.status, run.stderr) == (0, "")
    assert "OUTSIDE" not in {effect["detail"] for effect in run.effects}


def test_a_full_disk_fails_only_the_writes_of_the_program(tmp_path: Path) -> None:
    files = {"cases": [{"name": "reads", "files": {"in/a": "text"}}], "output": "TEXT"}
    source = """
import sys
from pathlib import Path
try:
    print(Path("in/a").read_text())
except OSError as error:
    sys.exit(f"{error}")
"""
    assert rules(tmp_path, source, {**files, "failures": [1]}) == set()
    _ = (tmp_path / "store.py").write_text("""
import sys
from pathlib import Path
try:
    Path("out.txt").write_text("text")
except OSError as error:
    sys.exit(f"{error}")
""")
    subject = fault_sweep.parse_subject({**CASE, **files, "failures": [1]})
    found = fault_sweep.sweep(subject, tmp_path, 4).findings
    assert [(at.rule, at.run) for at in found] == [(Rule.PARTIAL, "profile FULL_DISK")]


@pytest.mark.parametrize(
    ("output", "expected"), [("JSON", {Rule.BAD_OUTPUT}), ("JSON_OR_EMPTY", set())]
)
def test_an_empty_output_must_be_declared(tmp_path: Path, output: str, expected: set[Rule]) -> None:
    change = {"cases": [{"name": "is silent"}], "output": output}
    assert rules(tmp_path, "pass\n", change) == expected


def test_a_program_that_recovers_removes_its_staged_file(tmp_path: Path) -> None:
    source = """
import os
from pathlib import Path
stage = Path(os.environ["TMPDIR"], "stage")
try:
    stage.write_text("")
    Path("in/a").read_text()
    stage.unlink()
except OSError:
    pass
print("done")
"""
    change = {"cases": [{"name": "recovers", "files": {"in/a": ""}}], "output": "TEXT"}
    assert rules(tmp_path, source, change) == {Rule.LEFT_BEHIND}


def test_a_warning_does_not_excuse_a_wrong_verdict(tmp_path: Path) -> None:
    source = """
import sys
from pathlib import Path
found = [path for folder in ("in", "on") for path in Path(folder).rglob("*")]
print(len(found))
if len(found) < 2:
    print("a directory was not read", file=sys.stderr)
sys.exit(1)
"""
    case = {"name": "judges", "files": {"in/a": "", "on/b": ""}, "exit": 1}
    change = {"cases": [case], "output": "TEXT", "failures": [1]}
    assert rules(tmp_path, source, change) == {Rule.HIDDEN}


@pytest.mark.parametrize(
    "source",
    [
        "from subprocess import run as start\nstart(['x'])",
        "from shutil import rmtree\nrmtree('x')",
        "import subprocess as sp\nsp.check_call(['x'])",
        "from pathlib import Path\nPath('x').touch()",
        "from pathlib import Path\nfor entry in Path('x').walk(): pass",
        "from pathlib import Path\nlist(Path('x').glob('*'))",
        "import tempfile\ntempfile.mkdtemp()",
        "from tempfile import NamedTemporaryFile\nNamedTemporaryFile()",
        "import os\nos.execvp('x', ['x'])",
        "import os\nos.truncate('x', 0)",
        "import os.path, os\nos.unlink('x')",
        "from urllib import request\nrequest.urlopen('x')",
        "import urllib.request\nurllib.request.urlopen('x')",
        "import io\nio.open('x')",
        "from gzip import open as unpack\nunpack('x')",
        "import os\ndef drop(path, os=os): os.remove(path)",
        "import site\nfor site in paths: site.read_text()",
        "class Name(Path):\n    def drop(self): self.unlink()",
    ],
)
def test_each_form_of_an_effect_is_found(tmp_path: Path, source: str) -> None:
    path = tmp_path / "program.py"
    _ = path.write_text(source)
    assert [effect.lines.start for effect in fault_sweep.written_effects(path, "program.py")] == [2]


def test_a_call_without_an_effect_is_not_found(tmp_path: Path) -> None:
    path = tmp_path / "program.py"
    _ = path.write_text("""
import ast, webbrowser
ast.walk(x)
webbrowser.open(x)
'a'.replace(x, y)
class Parser:
    def open(self): ...
    def line(self): self.open()
""")
    assert list(fault_sweep.written_effects(path, "program.py")) == []


def test_a_reason_excuses_only_its_own_failure(tmp_path: Path) -> None:
    source = broken("        return 2\n", "        return 0\n")
    found = rules(tmp_path, source, {"degrades": {"names:GONE": "the directory is optional"}})
    assert Rule.HIDDEN in found
    assert Rule.STALE_REASON not in found


@pytest.mark.parametrize(
    "change",
    [
        {"cases": []},
        {"cases": [{"name": 1}]},
        {"output": "YAML"},
        {"failures": [True]},
        {"tools": "git"},
        {"unknown": 1},
    ],
)
def test_a_malformed_case_file_is_refused(change: Mapping[str, object]) -> None:
    with pytest.raises(CaseError):
        _ = fault_sweep.parse_subject({**CASE, **change})


def test_the_command_reports_json_and_its_status(tmp_path: Path) -> None:
    _ = (tmp_path / "store.py").write_text("print(1)\n")
    case = tmp_path / "case.json"
    command = [sys.executable, str(SCRIPTS / "fault_sweep.py"), "--root", str(tmp_path), str(case)]

    def run(document: object) -> tuple[int, str]:
        _ = case.write_text(json.dumps(document))
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        return result.returncode, str(json.loads(result.stdout)["type"])

    good = {"program": "store.py", "cases": [{"name": "prints"}]}
    assert run(good) == (0, "HELD")
    assert run({"program": "store.py", "cases": [{"name": "x", "exit": 4}]}) == (1, "FINDINGS")
    assert run({"program": "store.py"}) == (2, "UNUSABLE_CASE")
