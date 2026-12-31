"""The xchg checkout is whole and correct when many processes ask for it at once."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
CALLERS = 12
# Each caller reports that it is loaded, then waits, so that all of them start together.
PINNED = """
import sys
from xchg_project import Pin, pinned
print("ready", flush=True)
_ = sys.stdin.readline()
print(pinned(Pin(sys.argv[1], sys.argv[2])))
"""


@dataclass(frozen=True)
class Remote:
    """A local repository that stands in for the xchg repository."""

    root: Path
    commit: str

    @property
    def url(self) -> str:
        return self.root.as_uri()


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
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.org")
    _ = _git(root, *identity, "commit", "-qm", "source")
    return Remote(root, _git(root, "rev-parse", "HEAD"))


@pytest.fixture
def cache(tmp_path: Path) -> Path:
    return tmp_path / "cache"


def _caller(cache: Path, url: str, commit: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", PINNED, url, commit],
        env={**os.environ, "PYTHONPATH": str(TOOLS), "XDG_CACHE_HOME": str(cache)},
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
