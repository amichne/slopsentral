"""The xchg checkout is whole for concurrent callers, and each report names what ran."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from .decoded import table
from .sources import is_array

if TYPE_CHECKING:
    from collections.abc import Callable

TOOLS = Path(__file__).resolve().parents[1]
IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.org")
CALLERS = 12
# Each caller reports that it is loaded, then waits, so that all of them start together.
PINNED = """
import sys
from xchg_project import Pin, pinned
print("ready", flush=True)
_ = sys.stdin.readline()
print(pinned(Pin(sys.argv[1], sys.argv[2])).home)
"""


@dataclass(frozen=True)
class Remote:
    """A local repository that stands in for the xchg repository."""

    root: Path
    commit: str

    @property
    def url(self) -> str:
        return self.root.as_uri()


@pytest.fixture(autouse=True)
def no_git_maintenance(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop the maintenance that `git commit` and `git fetch` start, which can outlive them.

    It changes files in `.git` while a test compares them. Every process that a test starts
    inherits this environment, and so does the Git that the product runs.
    """
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "maintenance.auto")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "false")


def _git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    root = tmp_path / "remote"
    root.mkdir()
    _ = _git(root, "init", "-q")
    _ = (root / "launch.py").write_text("print('xchg')\n")
    _ = _git(root, "add", "launch.py")
    _ = _git(root, *IDENTITY, "commit", "-qm", "source")
    return Remote(root, _git(root, "rev-parse", "HEAD"))


@pytest.fixture
def cache(tmp_path: Path) -> Path:
    return tmp_path / "cache"


def _caller(cache: Path, url: str, commit: str, **extra: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", PINNED, url, commit],
        env={**os.environ, "PYTHONPATH": str(TOOLS), "XDG_CACHE_HOME": str(cache), **extra},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )


def _start(*callers: subprocess.Popen[str]) -> None:
    """Release the callers together, once every one of them is loaded."""
    for caller in callers:
        assert caller.stdout
        assert caller.stdout.readline() == "ready\n"
    for caller in callers:
        assert caller.stdin
        _ = caller.stdin.write("\n")
        caller.stdin.flush()


def _finish(caller: subprocess.Popen[str]) -> tuple[int, str, str]:
    out, err = caller.communicate(timeout=60)
    return caller.returncode, out.strip(), err.strip()


def test_concurrent_callers_on_a_cold_cache_share_one_whole_checkout(
    remote: Remote, cache: Path
) -> None:
    callers = [_caller(cache, remote.url, remote.commit) for _ in range(CALLERS)]
    _start(*callers)
    home = cache / "slopsentral/xchg" / remote.commit
    assert [_finish(caller) for caller in callers] == [(0, str(home), "")] * CALLERS
    assert _git(home, "rev-parse", "HEAD") == remote.commit
    assert _git(home, "status", "--porcelain") == ""
    assert [entry.name for entry in home.parent.iterdir()] == [remote.commit]


@pytest.mark.parametrize("killed", [False, True], ids=["live", "killed"])
def test_a_caller_neither_waits_for_nor_deletes_the_stage_of_another(
    remote: Remote, cache: Path, *, killed: bool
) -> None:
    root = cache / "slopsentral/xchg"
    with socket.create_server(("127.0.0.1", 0)) as silent:
        silent.settimeout(60)
        # This server accepts the fetch and never answers, which holds the caller in its stage.
        port = int(silent.getsockname()[1])
        held = _caller(cache, f"git://127.0.0.1:{port}/xchg", remote.commit)
        _start(held)
        connection, _ = silent.accept()
        with connection:
            if killed:
                os.killpg(held.pid, signal.SIGKILL)
                _ = held.communicate(timeout=60)
            stage = {path.relative_to(root) for path in root.rglob("*")}
            assert stage
            other = _caller(cache, remote.url, remote.commit)
            _start(other)
            assert _finish(other) == (0, str(root / remote.commit), "")
            assert _git(root / remote.commit, "rev-parse", "HEAD") == remote.commit
            assert stage <= {path.relative_to(root) for path in root.rglob("*")}
    if not killed:
        # The closed connection fails the held fetch, and that caller removes its own stage.
        status, _, _ = _finish(held)
        assert status != 0
        assert [entry.name for entry in root.iterdir()] == [remote.commit]


def _pinned(cache: Path, remote: Remote, **extra: str) -> tuple[int, str, str]:
    caller = _caller(cache, remote.url, remote.commit, **extra)
    _start(caller)
    return _finish(caller)


def _move_head(home: Path) -> None:
    _ = _git(home, *IDENTITY, "commit", "--allow-empty", "-qm", "another commit")


def _edit_a_file(home: Path) -> None:
    _ = (home / "launch.py").write_text("print('an edited xchg')\n")


def _add_a_file(home: Path) -> None:
    _ = (home / "json.py").write_text("")


def _lose_the_repository(home: Path) -> None:
    shutil.rmtree(home / ".git")


@pytest.mark.parametrize("change", [_move_head, _edit_a_file, _add_a_file, _lose_the_repository])
def test_a_cached_directory_that_is_not_the_pin_is_refused_and_kept(
    remote: Remote, cache: Path, change: Callable[[Path], None]
) -> None:
    home = cache / "slopsentral/xchg" / remote.commit
    assert _pinned(cache, remote) == (0, str(home), "")
    assert _pinned(cache, remote) == (0, str(home), "")
    change(home)
    before = {path: path.stat().st_mtime_ns for path in home.rglob("*")}
    status, out, err = _pinned(cache, remote)
    assert (status, out) == (1, "")
    assert f"XchgError: CACHE_NOT_PINNED: {home}" in err
    assert {path: path.stat().st_mtime_ns for path in home.rglob("*")} == before


def _commands(trace: Path) -> list[list[str]]:
    """The arguments of each Git process in the trace, and of each child that one of them starts."""
    commands: list[list[str]] = []
    for line in trace.read_text().splitlines():
        event = table(json.loads(line))
        if "argv" in event:
            argv = event["argv"]
            assert is_array(argv), f"argv is not an array: {line}"
            command = [word for word in argv if isinstance(word, str)]
            assert command == argv, f"argv holds a value that is not a string: {line}"
            commands.append(command)
    return commands


def test_no_git_command_starts_maintenance_that_can_outlive_it(
    remote: Remote, cache: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trace = tmp_path / "trace.jsonl"
    monkeypatch.setenv("GIT_TRACE2_EVENT", str(trace))
    status, home, _ = _pinned(cache, remote)
    assert status == 0
    _move_head(Path(home))
    commands = _commands(trace)
    # The trace holds the fetch of the product and the commit of this module.
    assert any("fetch" in command for command in commands)
    assert any("commit" in command for command in commands)
    assert [command for command in commands if {"maintenance", "gc"} & set(command)] == []


def test_a_repository_in_the_environment_does_not_stand_in_for_the_checkout(
    remote: Remote, cache: Path
) -> None:
    home = cache / "slopsentral/xchg" / remote.commit
    foreign = {"GIT_DIR": str(remote.root / ".git"), "GIT_WORK_TREE": str(remote.root)}
    assert _pinned(cache, remote, **foreign) == (0, str(home), "")
    _move_head(home)
    status, _, err = _pinned(cache, remote, **foreign)
    assert status == 1
    assert "CACHE_NOT_PINNED" in err


def _command(
    script: str, home: Path, *arguments: str
) -> tuple[subprocess.CompletedProcess[str], dict[str, object]]:
    """Run one xchg command with `XCHG_HOME`, and return its JSON report."""
    result = subprocess.run(
        [sys.executable, str(TOOLS / script), *arguments],
        env={**os.environ, "XCHG_HOME": str(home)},
        capture_output=True,
        text=True,
        check=False,
    )
    report: dict[str, object] = json.loads(result.stdout or result.stderr)
    return result, report


def _project(home: Path, out: Path) -> tuple[int, dict[str, object]]:
    options = ("--source", str(TOOLS.parent), "--harness", "claude", "--out", str(out))
    result, report = _command("xchg_project.py", home, *options)
    return result.returncode, report


def test_the_project_report_names_the_override_and_its_head(remote: Remote, tmp_path: Path) -> None:
    override = {"type": "OVERRIDE", "directory": str(remote.root), "head": remote.commit}
    _ = (remote.root / "launch.py").write_text("""print('{"findings": []}')\n""")
    status, report = _project(remote.root, tmp_path / "out")
    assert (status, report["type"], report["xchg"]) == (0, "XCHG_PROJECTED", override)
    _ = (remote.root / "launch.py").write_text("raise SystemExit('no')\n")
    status, report = _project(remote.root, tmp_path / "out")
    assert (status, report["type"], report["xchg"]) == (1, "XCHG_FAILED", override)


def test_an_override_without_its_own_repository_names_no_commit(
    remote: Remote, tmp_path: Path
) -> None:
    """The directory is inside another repository, whose commit says nothing about it."""
    home = remote.root / "copy"
    home.mkdir()
    _ = (home / "launch.py").write_text("""print('{"findings": []}')\n""")
    status, report = _project(home, tmp_path / "out")
    assert status == 0
    assert report["xchg"] == {"type": "OVERRIDE_WITHOUT_COMMIT", "directory": str(home)}
    (home / ".git").mkdir()
    status, report = _project(home, tmp_path / "out")
    assert (status, report["type"]) == (1, "XCHG_FAILED")
    assert "not a git repository" in str(report["message"])


def test_the_check_report_names_the_override(remote: Remote) -> None:
    """The stand-in cannot project, so the run fails after it knows its xchg."""
    result, report = _command("xchg_check.py", remote.root)
    assert (result.returncode, report["type"]) == (1, "CHECK_FAILED")
    assert report["xchg"] == {
        "type": "OVERRIDE",
        "directory": str(remote.root),
        "head": remote.commit,
    }
